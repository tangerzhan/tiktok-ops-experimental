import unittest
from recovery import recovery_decision


class RecoveryTests(unittest.TestCase):
    def test_unknown_submission_requires_reconciliation(self):
        self.assertEqual(recovery_decision({"sent": True, "verified": False}, {})["mode"], "reconcile")

    def test_notion_failure_does_not_repost(self):
        self.assertEqual(recovery_decision({"sent": True, "verified": True, "notion_logged": False}, {})["mode"], "reconcile")

    def test_second_platform_failure_enters_diagnosis(self):
        first = recovery_decision({"status": "platform_limited"}, {})
        second = recovery_decision({"status": "platform_limited"}, {"consecutive_platform_failures": first["failures"]})
        self.assertEqual(second["mode"], "diagnose")
        self.assertGreaterEqual(second["delay"], 60)

    def test_worker_error_is_not_safe_to_resend(self):
        self.assertEqual(recovery_decision({"status": "error"}, {})["mode"], "reconcile")

    def test_success_resets_recovery(self):
        self.assertEqual(recovery_decision({"status": "sent", "sent": True, "verified": True, "notion_logged": True}, {})["mode"], "normal")

    def test_captcha_requires_human(self):
        self.assertEqual(recovery_decision({"status": "human_action_required"}, {})["mode"], "human")


if __name__ == "__main__":
    unittest.main()
