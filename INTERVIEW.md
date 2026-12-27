# Interview notes

Review and run the code before discussing it with an interviewer. The project was scaffolded with AI assistance as a portfolio learning example. Describe what you have actually reviewed, changed, tested and learned; do not invent prior deployment or commercial impact.

## A 60-second explanation

The project validates a CSV export of orders and generates a clean dataset, quarantine report, and grouped financial indicators. I used it to explore how data quality mistakes affect reporting: exact duplicate records must not inflate totals, while contradictory records require a deliberate reconciliation policy. The deterministic pipeline is authoritative, and the optional AI step is isolated and receives only aggregate counts.

## Questions to be ready to answer

- **Why Decimal?** Floating-point representations can introduce rounding surprises. For currencies, parse a restricted decimal string and format to two places. Never combine currencies without explicit exchange rates.
- **Why quarantine conflicting IDs rather than take the latest row?** The example has no trustworthy event timestamp or version field; choosing one may silently corrupt data. A production system could use a versioned source and a documented precedence rule instead.
- **How do you detect source changes?** The report stores SHA-256 over the original bytes; identical inputs produce identical files. It helps correlate reports with their sources but doesn't guarantee truth.
- **Why use a staging directory?** Fatal schema errors never create deliverables. Staging avoids publishing a partially built output directory. Existing output directories aren't overwritten.
- **Why separate an LLM?** AI commentary can be useful but cannot be the authority for amounts or status counts. The adapter receives three numeric counts and the validated report remains unchanged even if a provider fails.
- **What if this must process 10 million orders?** Current grouping is O(n) memory. Use disk-backed staging or a database sorted/grouped by ID, storing normalized fields and row lineage. Add input budgets, process metrics and retention policies.
- **How does --strict differ from a fatal error?** Strict rejected rows result in exit 2 with audit files available; fatal input or system errors return exit 1. This allows a scheduler to route quality failures separately.
- **What permissions does publishing require?** Only repository content is intended for publication. Use synthetic fixtures, no secrets or production records, and review all artifacts before a public commit.

## Hands-on exercises

1. Add one new synthetic order and predict the EUR total before running the pipeline.
2. Add a duplicate with an inconsistent status, then compare the accepted IDs and rejection reason.
3. Write a test for an empty date or unsupported status.
4. Design an explicit version-based conflict strategy with test cases for late-arriving records.
5. Replace the memory-based grouping with a SQLite staging table; measure memory/time on synthetic data.

Keep a short log of the changes you make and what the tests taught you. Genuine review and iteration are more valuable than a decorative repository.
