# Ops Data Pipeline

> A portfolio learning project created with AI assistance. It is a runnable demonstration using synthetic data, not a commercial deployment or an independently authored production system.

Small, dependency-free Python workflow for turning inconsistent order exports into reliable records, a quarantine file and a machine-readable data quality report. It illustrates a practical data engineering concern: the reporting pipeline should not silently double-count bad source data.

## What it does

- Validates CSV schema, dates, categorical fields, currency and positive monetary amounts.
- Normalizes case and whitespace and uses `Decimal` for monetary calculations.
- Collapses exact duplicate records, but quarantines **all** records in a conflicting ID group rather than guessing which order is correct.
- Produces stable, sorted outputs, counts rejects and records the input SHA-256 digest.
- Computes paid, refunded, pending, cancelled and net paid less refunded totals **per currency**, without pretending different currencies can be summed.
- Offers optional AI-generated commentary based on aggregate counts, separate from the deterministic source of truth.

## Quick start

Requires Python 3.11 or later. No API key or external dependencies are required for the primary workflow.

```bash
python -m ops_pipeline run examples/orders.csv --out output
python -m unittest discover -s tests -v
```

The synthetic example produces:

```json
{"accepted": 6, "rejected": 6}
```

| Currency | Paid | Refunded | Net paid less refunded |
|---|---:|---:|---:|
| EUR | 79.95 | 9.95 | 70.00 |
| GBP | 0.00 | 0.00 | 0.00 |
| KZT | 12500.00 | 0.00 | 12500.00 |

Inspect the three files:

- `output/orders.csv`: canonical accepted records.
- `output/rejections.csv`: source line (ending physical line of each CSV record), canonical ID when valid, and a reason code.
- `output/report.json`: totals, counts, rejection reasons and source hash.

For a scheduled workflow or CI gate, add `--strict`. Exit 2 means one or more rows were rejected (audit files are still produced), exit 1 means a fatal input or runtime error, and exit 0 means the requested operation succeeded. A new output path is required on every run to prevent accidentally overwriting a previous audit.

## Input contract

CSV headers are required; column order may vary, but the set of columns must be exact. UTF-8 and UTF-8 BOM are supported.

| Column | Rule |
|---|---|
| `order_id` | Case-insensitive, 1–40 letters/digits/underscore/hyphen, starts alphanumeric |
| `order_date` | Calendar date as YYYY-MM-DD |
| `channel` | web, mobile or store |
| `country` | Syntactically valid two ASCII uppercase letters (not a country registry lookup) |
| `currency` | EUR, USD, KZT or GBP |
| `status` | paid, pending, cancelled or refunded |
| `amount` | Positive decimal, up to 12 integer and 2 fractional digits |

The export models one current record per order ID. Exact duplicates preserve one record. If otherwise-valid records disagree for an ID, the entire conflicting group is rejected; invalid rows are quarantined before grouping. The sample totals are a simple reporting indicator, not financial reconciliation across transactions or an accounting ledger.

## Design

```text
      UTF-8 CSV
          |
          v
    Schema validation -----------> fatal error, no output
          |
          v
     Canonical records
          |
          +------ invalid / conflicting / duplicate records --> quarantine
          |
          v
    Sorted unique orders
          |
          v
  Deterministic aggregation -----> report.json (SHA-256 + quality metrics)
          |
          +------ optional AI summary (aggregate counts only)
```

The pipeline accumulates validated records in memory and stages all outputs in a sibling temporary directory before renaming it into place. A source hash is evidence that the report corresponds to exact input bytes, not proof of data correctness or authenticity. Financial values are formatted strings in JSON to preserve exact decimal representations.

## Optional AI commentary

The core workflow never calls an AI service. If you deliberately want a narrative summary, supply an OpenAI-compatible chat-completions endpoint and model that you have permission to use:

```bash
python -m ops_pipeline summarize output/report.json \
  --endpoint https://YOUR-APPROVED-PROVIDER/v1/chat/completions \
  --model YOUR-APPROVED-MODEL
```

Set `OPS_AI_API_KEY` in your environment if your chosen provider requires it. Never commit API keys. Only the total, accepted and rejected **counts** are sent; no order rows, identifiers, currency totals or source file paths are transmitted. Remote endpoints require HTTPS, and redirects are disabled. AI commentary is non-authoritative, may be inaccurate, and must be checked against the report. It does not modify the validated files. The adapter is tested with mocked responses; no live API has been called.

## Quality checks and limitations

Run the suite with `python -m unittest discover -s tests -v`. Tests cover schema errors, dates, currency, conflicts, exact duplicates, deterministic outputs, CLI return codes, non-overwriting behavior and aggregate-only payloads. A GitHub Actions workflow is included to run the suite on Python 3.11–3.13; those matrix runs require publishing the repository.

Verified locally: Python 3.12.16, 20 tests passed, the example accepted six and rejected six records.

For production scale I would add bounded-memory streaming (or a staging database), a schema registry, row-level lineage with an authorized replay mechanism and better operational metrics. The validation rules are intentionally constrained and the project does not assume the source CSV is a complete order/transaction ledger.

## Project layout

```
ops_pipeline/
  cli.py         CLI and exit-code handling
  pipeline.py    Domain model, parser, duplicate rules, report publishing
  summary.py     Optional external AI commentary adapter
tests/           unittest suite and mocked provider
examples/        Synthetic CSV input
.github/         CI workflow
INTERVIEW.md     Design rationale and discussion exercises
```
