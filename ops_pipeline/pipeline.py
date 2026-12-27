"""Parse source records, enforce domain rules, and write an auditable report."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Iterable

FIELDS = ("order_id", "order_date", "channel", "country", "currency", "status", "amount")
ALLOWED_CHANNELS = {"web", "mobile", "store"}
ALLOWED_CURRENCIES = {"EUR", "USD", "KZT", "GBP"}
ALLOWED_STATUS = {"paid", "pending", "cancelled", "refunded"}
ORDER_ID = re.compile(r"[A-Z0-9][A-Z0-9_-]{0,39}")
COUNTRY = re.compile(r"[A-Z]{2}")
MONEY = re.compile(r"[0-9]{1,12}(?:\.[0-9]{1,2})?")


@dataclass(frozen=True)
class Order:
    order_id: str
    order_date: str
    channel: str
    country: str
    currency: str
    status: str
    amount: str


@dataclass(frozen=True)
class Rejection:
    source_line: int
    order_id: str
    reason: str


class InputError(ValueError):
    """A fatal input/schema error; no output should be published."""


def clean_order(row: dict[str, str | None]) -> Order:
    """Return a canonical record, or raise a deterministic validation error."""
    if None in row or any(row.get(field) is None for field in FIELDS):
        raise ValueError("wrong_column_count")

    v = {field: (row[field] or "").strip() for field in FIELDS}
    if any(not value for value in v.values()):
        raise ValueError("missing_value")
    key = v["order_id"].upper()
    if not ORDER_ID.fullmatch(key):
        raise ValueError("invalid_order_id")
    # date.fromisoformat also accepts basic dates; require extended ISO explicitly.
    try:
        parsed_date = date.fromisoformat(v["order_date"])
    except ValueError as exc:
        raise ValueError("invalid_date") from exc
    if parsed_date.isoformat() != v["order_date"]:
        raise ValueError("invalid_date")
    channel, country = v["channel"].lower(), v["country"].upper()
    currency, status = v["currency"].upper(), v["status"].lower()
    if channel not in ALLOWED_CHANNELS:
        raise ValueError("invalid_channel")
    if not COUNTRY.fullmatch(country):
        raise ValueError("invalid_country_code")
    if currency not in ALLOWED_CURRENCIES:
        raise ValueError("unsupported_currency")
    if status not in ALLOWED_STATUS:
        raise ValueError("invalid_status")
    if not MONEY.fullmatch(v["amount"]):
        raise ValueError("invalid_amount")
    try:
        amount = Decimal(v["amount"])
    except InvalidOperation as exc:
        raise ValueError("invalid_amount") from exc
    if amount <= 0:
        raise ValueError("nonpositive_amount")
    return Order(key, parsed_date.isoformat(), channel, country, currency, status, f"{amount:.2f}")


def parse_csv(raw: bytes) -> tuple[list[Order], list[Rejection]]:
    """Reject all occurrences of conflicting IDs; retain the first exact duplicate."""
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InputError("CSV must be UTF-8 encoded") from exc
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    groups: dict[str, list[tuple[int, Order]]] = defaultdict(list)
    rejects: list[Rejection] = []
    try:
        if reader.fieldnames is None:
            raise InputError("CSV is empty or missing a header")
        if len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise InputError("CSV contains duplicate headers")
        if set(reader.fieldnames) != set(FIELDS):
            missing = sorted(set(FIELDS) - set(reader.fieldnames))
            extra = sorted(set(reader.fieldnames) - set(FIELDS))
            raise InputError(f"schema mismatch: missing={missing}, unexpected={extra}")
        for row in reader:
            source_line = reader.line_num
            try:
                order = clean_order(row)
            except ValueError as exc:
                # Do not copy arbitrary source PII or formula text into reports.
                key = (row.get("order_id") or "").strip().upper()
                rejects.append(Rejection(source_line, key if ORDER_ID.fullmatch(key) else "", str(exc)))
                continue
            groups[order.order_id].append((source_line, order))
    except csv.Error as exc:
        raise InputError(f"malformed CSV near line {reader.line_num}: {exc}") from exc

    orders: list[Order] = []
    for key, group in groups.items():
        if len({order for _, order in group}) > 1:
            rejects.extend(Rejection(line, key, "conflicting_duplicate") for line, _ in group)
            continue
        orders.append(group[0][1])
        rejects.extend(Rejection(line, key, "exact_duplicate") for line, _ in group[1:])
    return sorted(orders, key=lambda item: item.order_id), sorted(rejects, key=lambda item: item.source_line)


def build_report(orders: Iterable[Order], rejects: Iterable[Rejection], source_hash: str) -> dict:
    orders, rejects = list(orders), list(rejects)
    # Financial totals are never combined across currencies.
    amounts: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    counts: Counter[str] = Counter()
    for order in orders:
        amounts[order.currency][order.status] += Decimal(order.amount)
        counts[order.status] += 1
    totals = {
        currency: {
            "paid": f"{status['paid']:.2f}",
            "refunded": f"{status['refunded']:.2f}",
            "net_paid_less_refunded": f"{status['paid'] - status['refunded']:.2f}",
            "pending": f"{status['pending']:.2f}",
            "cancelled": f"{status['cancelled']:.2f}",
        }
        for currency, status in sorted(amounts.items())
    }
    return {
        "schema_version": 1,
        "source_sha256": source_hash,
        "input_records": len(orders) + len(rejects),
        "accepted_records": len(orders),
        "rejected_records": len(rejects),
        "rejection_reasons": dict(sorted(Counter(r.reason for r in rejects).items())),
        "status_counts": dict(sorted(counts.items())),
        "by_currency": totals,
    }


def _write_csv(path: Path, headers: tuple[str, ...], rows: Iterable[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=headers, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def run_pipeline(source: Path, output: Path) -> dict:
    """Write a new output directory only after complete validation and generation."""
    if output.exists() or output.is_symlink():
        raise InputError("output already exists; choose a new directory")
    raw = source.read_bytes()
    orders, rejects = parse_csv(raw)
    report = build_report(orders, rejects, hashlib.sha256(raw).hexdigest())
    output.parent.mkdir(parents=True, exist_ok=True)
    # Build next to destination so rename stays on the same filesystem.
    with TemporaryDirectory(prefix=".ops-pipeline-", dir=output.parent) as tmp:
        staging = Path(tmp) / "results"
        staging.mkdir()
        _write_csv(staging / "orders.csv", FIELDS, (asdict(o) for o in orders))
        _write_csv(staging / "rejections.csv", ("source_line", "order_id", "reason"), (asdict(r) for r in rejects))
        (staging / "report.json").write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        if output.exists() or output.is_symlink():
            raise InputError("output already exists; choose a new directory")
        staging.rename(output)
    return report
