"""Optional LLM summary adapter: aggregate-only data, never raw source rows."""
from __future__ import annotations

import json
import os
from typing import Any
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class _NoRedirect(HTTPRedirectHandler):
    """An API key must not be forwarded to a redirected endpoint."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class SummaryError(RuntimeError):
    """An optional summary failed; the deterministic report remains valid."""


def _safe_aggregate(report: dict[str, Any]) -> dict[str, Any]:
    """Allow-list aggregate fields; reject unexpected types and strings."""
    count_fields = ("input_records", "accepted_records", "rejected_records")
    result: dict[str, Any] = {}
    for field in count_fields:
        value = report.get(field)
        if type(value) is not int or value < 0:
            raise SummaryError(f"invalid aggregate field: {field}")
        result[field] = value
    # Only numeric counts are included in the optional AI summary.
    return result


def summarize(report: dict[str, Any], endpoint: str, model: str, timeout: float = 15) -> str:
    """Send three aggregate counts to an explicitly chosen compatible endpoint."""
    parsed = urlsplit(endpoint)
    localhost = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if parsed.scheme != "https" and not (parsed.scheme == "http" and localhost):
        raise SummaryError("endpoint must use HTTPS (HTTP is allowed for localhost only)")
    if not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
        raise SummaryError("invalid endpoint")
    aggregate = _safe_aggregate(report)
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "Write a concise data-quality summary using only the supplied aggregate counts. Do not infer cause, forecast, or change any numbers."},
            {"role": "user", "content": json.dumps(aggregate, sort_keys=True)},
        ],
        "temperature": 0,
    }
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if key := os.environ.get("OPS_AI_API_KEY"):
        headers["Authorization"] = f"Bearer {key}"
    req = Request(endpoint, data=json.dumps(payload).encode(), headers=headers, method="POST")
    try:
        # Keep the adapter dependency-free. Never log HTTP response/request bodies.
        with build_opener(_NoRedirect()).open(req, timeout=timeout) as response:
            parsed_response = json.loads(response.read(1_000_000))
        content = parsed_response["choices"][0]["message"]["content"]
        if not isinstance(content, str) or not content.strip() or len(content) > 5000:
            raise SummaryError("provider returned an empty or oversized summary")
        return content.strip()
    except (URLError, TimeoutError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise SummaryError("summary provider request or response failed") from exc
