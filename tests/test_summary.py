import io
import json
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import URLError

from ops_pipeline.summary import SummaryError, summarize


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.report = {"input_records": 12, "accepted_records": 6, "rejected_records": 6,
                       "source_sha256": "omitted", "source_rows": ["never send this"]}

    @patch("ops_pipeline.summary.build_opener")
    def test_only_aggregate_counts_are_sent(self, builder):
        response = MagicMock()
        response.read.return_value = json.dumps({"choices": [{"message": {"content": "Six rows accepted."}}]}).encode()
        builder.return_value.open.return_value.__enter__.return_value = response
        with patch.dict("os.environ", {"OPS_AI_API_KEY": "test-secret"}):
            self.assertEqual(summarize(self.report, "https://example.com/v1/chat/completions", "test-model"), "Six rows accepted.")
        request = builder.return_value.open.call_args.args[0]
        data = json.loads(request.data)
        self.assertNotIn("never send this", request.data.decode())
        self.assertEqual(json.loads(data["messages"][1]["content"]),
                         {"input_records": 12, "accepted_records": 6, "rejected_records": 6})
        self.assertEqual(request.get_header("Authorization"), "Bearer test-secret")

    def test_reject_insecure_remote_endpoint(self):
        with self.assertRaisesRegex(SummaryError, "HTTPS"):
            summarize(self.report, "http://example.com/summary", "demo")

    def test_reject_unexpected_aggregate_data(self):
        self.report["input_records"] = "untrusted text"
        with self.assertRaisesRegex(SummaryError, "invalid aggregate"):
            summarize(self.report, "https://example.com", "demo")

    @patch("ops_pipeline.summary.build_opener")
    def test_handle_invalid_response(self, builder):
        builder.return_value.open.return_value.__enter__.return_value = io.BytesIO(b"{}")
        with self.assertRaisesRegex(SummaryError, "provider request or response failed"):
            summarize(self.report, "https://example.com", "demo")

    @patch("ops_pipeline.summary.build_opener")
    def test_provider_unavailable(self, builder):
        builder.return_value.open.side_effect = URLError("network down")
        with self.assertRaisesRegex(SummaryError, "provider request or response failed"):
            summarize(self.report, "https://example.com", "demo")


if __name__ == "__main__":
    unittest.main()
