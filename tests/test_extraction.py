import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from doc_extract.core import SCHEMA, decode, review
from doc_extract.providers import generate

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.document = (EXAMPLES / "clean.txt").read_text()
        self.data = decode((EXAMPLES / "clean.json").read_text())

    def test_clean_invoice_references_exact_lines(self):
        result = review(self.document, self.data)
        self.assertEqual(result["status"], "checks_passed")
        self.assertEqual(result["evidence_lines"]["items[0]"], 6)

    def test_evidence_mismatch_and_arithmetic_are_independent(self):
        self.data["vendor"]["evidence"] = "Vendor: Fabricated"
        self.data["total_cents"]["value"] = 5200
        issues = review(self.document, self.data)["issues"]
        self.assertIn({"code": "evidence_not_found", "field": "vendor"}, issues)
        self.assertIn({"code": "value_not_supported", "field": "total_cents"}, issues)
        self.assertIn({"code": "total_mismatch", "field": "total_cents"}, issues)

    def test_duplicate_line_cannot_establish_a_unique_citation(self):
        doc = self.document + self.data["vendor"]["evidence"] + "\n"
        result = review(doc, self.data)
        self.assertIn({"code": "ambiguous_evidence", "field": "vendor"}, result["issues"])
        self.assertNotIn("vendor", result["evidence_lines"])

    def test_missing_value_does_not_bypass_review(self):
        self.data["tax_cents"] = None
        payload = decode(json.dumps(self.data))
        self.assertIn({"code": "missing_field", "field": "tax_cents"}, review(self.document, payload)["issues"])

    def test_strict_shape_rejects_bools_and_extra_keys(self):
        self.data["items"][0]["quantity"] = True
        with self.assertRaisesRegex(ValueError, "expected integer"):
            decode(json.dumps(self.data))
        self.data["items"][0]["quantity"] = 4
        self.data["other"] = "not allowed"
        with self.assertRaisesRegex(ValueError, "unexpected"):
            decode(json.dumps(self.data))

    def test_duplicate_keys_rejected(self):
        with self.assertRaisesRegex(ValueError, "Duplicate JSON field"):
            decode('{"currency":null,"currency":null}')

    def test_negative_printed_amount_not_treated_as_positive(self):
        self.data["total_cents"]["evidence"] = "Total: -54.00"
        doc = self.document.replace("Total: 54.00", "Total: -54.00")
        self.assertIn({"code": "value_not_supported", "field": "total_cents"}, review(doc, self.data)["issues"])


class LocalProviderTests(unittest.TestCase):
    @patch("doc_extract.providers.http.client.HTTPConnection")
    def test_contract_to_fixed_loopback_endpoint(self, connect):
        conn = connect.return_value
        conn.getresponse.return_value = Mock(status=200)
        conn.getresponse.return_value.read.return_value = b'{"done":true,"message":{"content":"{}"}}'
        self.assertEqual(generate("Untrusted sample"), "{}")
        connect.assert_called_once_with("127.0.0.1", 11434, timeout=120)
        method, path, body, _ = conn.request.call_args.args
        self.assertEqual((method, path), ("POST", "/api/chat"))
        payload = json.loads(body)
        self.assertFalse(payload["stream"])
        self.assertEqual(payload["format"], SCHEMA)
        self.assertEqual(json.loads(payload["messages"][1]["content"])["invoice_source"], "Untrusted sample")
        self.assertNotIn("tools", payload)
        conn.close.assert_called_once()

    @patch("doc_extract.providers.http.client.HTTPConnection")
    def test_redirect_not_followed(self, connect):
        connect.return_value.getresponse.return_value.status = 302
        with self.assertRaisesRegex(ValueError, "HTTP 302"):
            generate("sample")
        connect.return_value.request.assert_called_once()


class CliTests(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "doc_extract", *args], cwd=ROOT, capture_output=True, text=True)

    def test_clean_demo(self):
        result = self.cli("demo")
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["backend"], "fixture-replay (no generation)")
        self.assertEqual(payload["review"]["status"], "checks_passed")

    def test_review_exit_and_reasons(self):
        result = self.cli("demo", "review")
        self.assertEqual(result.returncode, 2, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["review"]["status"], "needs_review")
        self.assertEqual({issue["code"] for issue in payload["review"]["issues"]},
                         {"item_values_not_supported", "item_arithmetic", "total_mismatch"})

    def test_verify_uses_supplied_json(self):
        result = self.cli("verify", "examples/clean.txt", "examples/clean.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["backend"], "provided-json (no generation)")

    def test_bad_file_returns_error(self):
        result = self.cli("verify", "examples/clean.txt", "examples/missing.json")
        self.assertEqual(result.returncode, 1)
        self.assertFalse(result.stdout)
        self.assertIn("Extraction error", result.stderr)
