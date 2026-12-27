from pathlib import Path
import csv
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest

from ops_pipeline.pipeline import InputError, clean_order, parse_csv, run_pipeline


FIXTURE = Path(__file__).resolve().parents[1] / "examples" / "orders.csv"
HEADER = b"order_id,order_date,channel,country,currency,status,amount\n"


class PipelineTests(unittest.TestCase):
    def test_fixture_and_accounting(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "report"
            result = run_pipeline(FIXTURE, out)
            self.assertEqual(result["input_records"], 12)
            self.assertEqual(result["accepted_records"], 6)
            self.assertEqual(result["rejected_records"], 6)
            self.assertEqual(result["rejection_reasons"], {
                "conflicting_duplicate": 2,
                "exact_duplicate": 1,
                "invalid_amount": 1,
                "invalid_date": 1,
                "nonpositive_amount": 1,
            })
            self.assertEqual(result["by_currency"]["EUR"]["net_paid_less_refunded"], "70.00")
            self.assertEqual(result["by_currency"]["KZT"]["paid"], "12500.00")
            self.assertEqual(result["source_sha256"], hashlib.sha256(FIXTURE.read_bytes()).hexdigest())
            self.assertEqual(json.loads((out / "report.json").read_text()), result)
            with (out / "orders.csv").open() as stream:
                records = list(csv.DictReader(stream))
            self.assertEqual([r["order_id"] for r in records],
                             ["ORD-100", "ORD-101", "ORD-102", "ORD-103", "ORD-107", "ORD-108"])
            with (out / "rejections.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 6)
            self.assertNotIn("ORD-105", {o["order_id"] for o in records})

    def test_byte_determinism(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a", Path(tmp) / "b"
            run_pipeline(FIXTURE, a)
            run_pipeline(FIXTURE, b)
            for name in ("orders.csv", "rejections.csv", "report.json"):
                self.assertEqual((a / name).read_bytes(), (b / name).read_bytes())

    def test_invalid_schema_does_not_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, out = Path(tmp) / "input.csv", Path(tmp) / "out"
            source.write_text("id,amount\n1,2\n")
            with self.assertRaisesRegex(InputError, "schema mismatch"):
                run_pipeline(source, out)
            self.assertFalse(out.exists())

    def test_existing_output_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            out.mkdir()
            (out / "report.json").write_text("existing")
            with self.assertRaisesRegex(InputError, "output already exists"):
                run_pipeline(FIXTURE, out)
            self.assertEqual((out / "report.json").read_text(), "existing")

    def test_header_only_valid(self):
        accepted, rejected = parse_csv(HEADER)
        self.assertEqual((accepted, rejected), ([], []))

    def test_unsupported_currency(self):
        _, rejected = parse_csv(HEADER + b"X,2026-12-01,web,JP,JPY,paid,10\n")
        self.assertEqual(rejected[0].reason, "unsupported_currency")

    def test_bad_order_id_not_echoed(self):
        _, rejected = parse_csv(HEADER + b"=HYPERLINK(foo),2026-12-01,web,NL,EUR,paid,10\n")
        self.assertEqual(rejected[0].reason, "invalid_order_id")
        self.assertEqual(rejected[0].order_id, "")

    def test_wrong_column_count(self):
        _, rejected = parse_csv(HEADER + b"X,2026-12-01,web,NL,EUR,paid\n")
        self.assertEqual(rejected[0].reason, "wrong_column_count")

    def test_parse_bom_and_reordered_columns(self):
        raw = b"\xef\xbb\xbfamount,status,currency,country,channel,order_date,order_id\n9.1,paid,EUR,NL,web,2026-12-01,x\n"
        accepted, rejected = parse_csv(raw)
        self.assertEqual(accepted[0].amount, "9.10")
        self.assertEqual(rejected, [])

    def test_non_utf8(self):
        with self.assertRaisesRegex(InputError, "UTF-8"):
            parse_csv(b"\xff")
    
    def test_malformed_csv(self):
        with self.assertRaisesRegex(InputError, "malformed CSV"):
            parse_csv(HEADER + b'"unclosed quote')

    def test_duplicate_header(self):
        with self.assertRaisesRegex(InputError, "duplicate headers"):
            parse_csv(b"order_id,order_id\na,b\n")

    def test_noncanonical_date(self):
        with self.assertRaisesRegex(ValueError, "invalid_date"):
            clean_order({"order_id": "X", "order_date": "20261201", "channel": "web",
                         "country": "NL", "currency": "EUR", "status": "paid", "amount": "2"})

    def test_cli_strict_exit_code_with_audit_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "strict"
            proc = subprocess.run([sys.executable, "-m", "ops_pipeline", "run", str(FIXTURE),
                                   "--out", str(out), "--strict"], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertEqual(json.loads(proc.stdout), {"accepted": 6, "rejected": 6})
            self.assertTrue((out / "report.json").is_file())

    def test_cli_fatal_schema_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, out = Path(tmp) / "bad.csv", Path(tmp) / "out"
            source.write_text("invalid\n")
            proc = subprocess.run([sys.executable, "-m", "ops_pipeline", "run", str(source),
                                   "--out", str(out)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("schema mismatch", proc.stderr)
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
