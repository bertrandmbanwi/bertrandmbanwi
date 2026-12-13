from dataclasses import replace
from datetime import datetime, timedelta, timezone
import unittest

from controllers.jit_runner.recovery import Action, Observation, Runner, State, decide_recovery


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 10, 1, 12, tzinfo=timezone.utc)
        self.runner = Runner(State.PROVISIONING, self.now - timedelta(minutes=11))
        self.observation = Observation(True, False, False, False, self.now)

    def decision(self, runner=None, observation=None):
        return decide_recovery(runner or self.runner, observation or self.observation, now=self.now)

    def test_failed_start_requests_terraform_cleanup(self):
        self.assertEqual(self.decision().reason, "startup_timeout")
        self.assertEqual(self.decision().action, Action.DESTROY)

    def test_never_delete_unowned_resources(self):
        observation = replace(self.observation, owned=False)
        self.assertEqual(self.decision(observation=observation).action, Action.INVESTIGATE)

    def test_github_deregistration_does_not_mean_azure_is_gone(self):
        observation = replace(self.observation, github_absent=True)
        self.assertEqual(self.decision(observation=observation).action, Action.DESTROY)

    def test_both_absence_checks_required(self):
        for github in (False, None):
            with self.subTest(github=github):
                observation = replace(self.observation, azure_absent=True, github_absent=github)
                self.assertEqual(self.decision(observation=observation).action, Action.VERIFY_GITHUB_REMOVAL)
        observation = replace(self.observation, azure_absent=True, github_absent=True)
        self.assertEqual(self.decision(observation=observation).action, Action.MARK_DELETED)

    def test_unknown_azure_inventory_is_not_deletion_evidence(self):
        observation = replace(self.observation, azure_absent=None, github_absent=True)
        self.assertNotEqual(self.decision(observation=observation).action, Action.MARK_DELETED)

    def test_active_job_within_lease_is_not_startup_failure(self):
        observation = replace(self.observation, job_running=True)
        self.assertEqual(self.decision(observation=observation).action, Action.WAIT)

    def test_unknown_job_state_does_not_trigger_early_timeout_delete(self):
        observation = replace(self.observation, job_running=None)
        self.assertEqual(self.decision(observation=observation).action, Action.INVESTIGATE)

    def test_hard_deadline_cannot_be_extended_by_active_job(self):
        runner = replace(self.runner, state=State.RUNNING, reserved_at=self.now - timedelta(minutes=45))
        observation = replace(self.observation, job_running=True)
        self.assertEqual(self.decision(runner, observation).reason, "hard_lease_expired")

    def test_idle_timeout_uses_ready_time_not_reservation_time(self):
        runner = replace(self.runner, state=State.READY, ready_at=self.now - timedelta(minutes=4))
        self.assertEqual(self.decision(runner).action, Action.WAIT)
        runner = replace(runner, ready_at=self.now - timedelta(minutes=5))
        self.assertEqual(self.decision(runner).reason, "idle_timeout")

    def test_completion_allows_bounded_log_finalization(self):
        runner = replace(self.runner, state=State.RUNNING, finished_at=self.now - timedelta(seconds=119))
        self.assertEqual(self.decision(runner).reason, "log_finalization_grace")
        runner = replace(runner, finished_at=self.now - timedelta(minutes=2))
        self.assertEqual(self.decision(runner).reason, "job_finished")

    def test_conflicting_completion_and_running_state_needs_investigation(self):
        runner = replace(self.runner, finished_at=self.now - timedelta(minutes=3))
        observation = replace(self.observation, job_running=True)
        self.assertEqual(self.decision(runner, observation).action, Action.INVESTIGATE)

    def test_interrupted_cleanup_can_be_retried(self):
        runner = replace(self.runner, state=State.CLEANING_UP)
        self.assertEqual(self.decision(runner).reason, "resume_cleanup")

    def test_late_resource_creation_after_tombstone_is_cleaned_up(self):
        runner = replace(self.runner, state=State.DELETED)
        self.assertEqual(self.decision(runner).reason, "resource_after_terminal_state")

    def test_old_inventory_does_not_confirm_deletion(self):
        observation = replace(self.observation, azure_absent=True, github_absent=True, observed_at=self.now - timedelta(minutes=2))
        self.assertEqual(self.decision(observation=observation).reason, "stale_observation")

    def test_future_and_invalid_timestamps_are_rejected(self):
        runner = replace(self.runner, ready_at=self.now + timedelta(seconds=1))
        self.assertEqual(self.decision(runner).reason, "future_timestamp")
        runner = replace(self.runner, ready_at=self.runner.reserved_at - timedelta(seconds=1))
        self.assertEqual(self.decision(runner).reason, "invalid_timeline")

    def test_naive_timestamps_are_rejected(self):
        runner = replace(self.runner, reserved_at=datetime(2026, 10, 1, 11))
        with self.assertRaises(ValueError):
            self.decision(runner)

    def test_missing_ready_timestamp_needs_investigation(self):
        self.assertEqual(self.decision(replace(self.runner, state=State.READY)).reason, "missing_ready_timestamp")


if __name__ == "__main__":
    unittest.main()
