"""Security and routing checks with synthetic payloads only."""

import hashlib
import hmac
import json
import unittest

from controllers.jit_runner.webhook import InvalidWebhook, parse_delivery, verify_signature

SECRET = "synthetic-test-only"
LABELS = frozenset({"self-hosted", "linux", "x64", "jit-small"})


class SignatureTests(unittest.TestCase):
    def test_github_documented_vector(self):
        verify_signature(
            b"Hello, World!",
            "It's a Secret to Everybody",
            "sha256=757107ea0eb2509fc211221cce984b8a37570b6d7586c22c46f4379c8b043e17",
        )

    def test_missing_wrong_algorithm_and_non_ascii_signatures(self):
        for signature in (None, "", "sha1=abc", "sha256=" + "x" * 64, "sha256=é"):
            with self.subTest(signature=signature), self.assertRaises(InvalidWebhook):
                verify_signature(b"{}", SECRET, signature)

    def test_unconfigured_secret_fails_closed(self):
        with self.assertRaises(ValueError):
            verify_signature(b"{}", "", None)


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.payload = {
            "repository": {"id": 123},
            "action": "queued",
            "workflow_job": {"id": 42, "run_id": 7, "labels": list(LABELS), "runner_id": None},
        }

    def send(self, payload=None, *, event="workflow_job", tamper=False):
        body = json.dumps(self.payload if payload is None else payload, ensure_ascii=False).encode()
        signature = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
        return parse_delivery(
            body + (b" " if tamper else b""),
            {"X-Hub-Signature-256": signature, "X-GitHub-Event": event, "X-GitHub-Delivery": "synthetic-123"},
            secret=SECRET, repository_id=123, runner_labels=LABELS,
        )

    def test_valid_delivery_preserves_identity(self):
        result = self.send()
        self.assertEqual((result.repository_id, result.job_id, result.run_id, result.action), (123, 42, 7, "queued"))

    def test_tampered_raw_bytes_rejected(self):
        with self.assertRaises(InvalidWebhook):
            self.send(tamper=True)

    def test_non_job_event_ignored(self):
        self.assertIsNone(self.send(event="push"))

    def test_unapproved_repository_ignored(self):
        self.payload["repository"]["id"] = 999
        self.assertIsNone(self.send())

    def test_unavailable_extra_label_does_not_create_capacity(self):
        self.payload["workflow_job"]["labels"].append("gpu")
        self.assertIsNone(self.send())

    def test_generic_self_hosted_job_does_not_request_this_pool(self):
        self.payload["workflow_job"]["labels"] = ["self-hosted", "linux"]
        self.assertIsNone(self.send())

    def test_labels_match_case_insensitively(self):
        self.payload["workflow_job"]["labels"] = ["SELF-HOSTED", "Linux", "X64", "JIT-SMALL"]
        self.assertIsNotNone(self.send())

    def test_completion_without_labels_preserves_actual_runner(self):
        self.payload["action"] = "completed"
        self.payload["workflow_job"].pop("labels")
        self.payload["workflow_job"]["runner_id"] = 81
        result = self.send()
        self.assertEqual(result.runner_id, 81)
        self.assertEqual(result.action, "completed")

    def test_cancelled_before_assignment_is_a_valid_terminal_event(self):
        self.payload["action"] = "completed"
        self.assertIsNone(self.send().runner_id)

    def test_untrusted_payload_shapes_fail_safely(self):
        for payload in ([], None, {"repository": None}, {"repository": {"id": True}}, {"repository": {"id": 123}, "action": "queued", "workflow_job": None}):
            if payload is None:
                payload = {"repository": []}
            with self.subTest(payload=payload), self.assertRaises(InvalidWebhook):
                self.send(payload)

    def test_boolean_is_not_a_job_id(self):
        self.payload["workflow_job"]["id"] = True
        with self.assertRaises(InvalidWebhook):
            self.send()

    def test_invalid_labels_rejected(self):
        self.payload["workflow_job"]["labels"] = ["jit-small", {}]
        with self.assertRaises(InvalidWebhook):
            self.send()

    def test_boolean_runner_identity_rejected(self):
        self.payload["workflow_job"]["runner_id"] = False
        with self.assertRaises(InvalidWebhook):
            self.send()

    def test_invalid_json_is_rejected_after_valid_signature(self):
        body = b"{broken"
        signature = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
        with self.assertRaisesRegex(InvalidWebhook, "Invalid JSON"):
            parse_delivery(body, {
                "X-Hub-Signature-256": signature,
                "X-GitHub-Event": "workflow_job",
                "X-GitHub-Delivery": "synthetic-123",
            }, secret=SECRET, repository_id=123, runner_labels=LABELS)

    def test_unicode_body_uses_exact_utf8_bytes(self):
        self.payload["workflow_job"]["name"] = "Vérification"
        self.assertIsNotNone(self.send())


if __name__ == "__main__":
    unittest.main()
