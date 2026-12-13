from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import unittest

from controllers.jit_runner.trust import TrustPolicy, UntrustedJob, verify_job
from controllers.jit_runner.webhook import JobEvent


class TrustTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.policy = TrustPolicy(123, 456, 789, "a" * 40, frozenset({"jit-small", "linux"}))
        self.event = JobEvent("delivery", 123, 10, 20, "queued", None)
        self.job = dict(id=10, run_id=20, run_attempt=1, head_sha="a" * 40,
                        status="queued", runner_id=None, labels=["jit-small"])
        self.run = dict(id=20, run_attempt=1, workflow_id=456, repository={"id": 123},
                        head_repository={"id": 123}, actor={"id": 789}, triggering_actor={"id": 789},
                        event="workflow_dispatch", head_branch="main", head_sha="a" * 40, pull_requests=[])

    def verify(self, **kwargs):
        return verify_job(self.event, self.job, self.run, self.policy,
                          fetched_at=kwargs.get("fetched_at", self.now), now=self.now)

    def test_approved_manual_job(self):
        self.verify()

    def test_untrusted_run_fields(self):
        for field, value in dict(id=21, run_attempt=2, workflow_id=999,
                                repository={"id": 999}, head_repository={"id": 999},
                                actor={"id": 999}, triggering_actor={"id": 999},
                                event="pull_request_target", head_branch="feature",
                                head_sha="b" * 40, pull_requests=[{}]).items():
            with self.subTest(field=field):
                old = deepcopy(self.run)
                self.run[field] = value
                with self.assertRaises(UntrustedJob):
                    self.verify()
                self.run = old

    def test_job_mismatch_and_incompatible_labels(self):
        for field, value in dict(id=11, run_id=21, run_attempt=True, head_sha="b" * 40,
                                status="completed", runner_id=5,
                                labels=["jit-small", "gpu"]).items():
            with self.subTest(field=field):
                old = deepcopy(self.job)
                self.job[field] = value
                with self.assertRaises(UntrustedJob):
                    self.verify()
                self.job = old

    def test_missing_fields_fail_closed(self):
        for record in (self.job, self.run):
            for key in list(record):
                with self.subTest(key=key):
                    value = record.pop(key)
                    with self.assertRaises(UntrustedJob):
                        self.verify()
                    record[key] = value

    def test_stale_future_and_naive_observation(self):
        for value in (self.now - timedelta(seconds=61), self.now + timedelta(seconds=1),
                      self.now.replace(tzinfo=None)):
            with self.assertRaises(UntrustedJob):
                self.verify(fetched_at=value)

    def test_actual_runner_must_match(self):
        self.event = replace(self.event, action="completed", runner_id=50)
        self.job.update(status="completed", runner_id=50)
        self.verify()
        self.job["runner_id"] = 51
        with self.assertRaises(UntrustedJob):
            self.verify()

    def test_policy_cannot_default_to_wildcard(self):
        with self.assertRaises(ValueError):
            replace(self.policy, workflow_id=0)
        with self.assertRaises(ValueError):
            replace(self.policy, commit_sha="main")
