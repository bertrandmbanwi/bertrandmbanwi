"""Fail-closed checks over freshly fetched GitHub REST records, not webhooks."""

from dataclasses import dataclass
from datetime import datetime, timedelta
import re

from .webhook import JobEvent, _positive_id


class UntrustedJob(ValueError):
    pass


@dataclass(frozen=True)
class TrustPolicy:
    repository_id: int
    workflow_id: int
    actor_id: int
    commit_sha: str
    labels: frozenset[str]

    def __post_init__(self):
        if (not all(_positive_id(v) for v in
                    (self.repository_id, self.workflow_id, self.actor_id)) or
                not re.fullmatch(r"[0-9a-f]{40}", self.commit_sha) or
                not self.labels or not all(isinstance(v, str) for v in self.labels) or
                "jit-small" not in {v.casefold() for v in self.labels}):
            raise ValueError("An explicit reviewed workflow, actor, commit and class are required")


def verify_job(event: JobEvent, job: dict, run: dict, policy: TrustPolicy,
               *, fetched_at: datetime, now: datetime, allow_unassigned_completion=False) -> None:
    """Require fresh authenticated GET job/run responses from the fixed repo.

    The first pilot accepts only manual runs on main at a reviewed commit.
    Callers must fetch from constructed api.github.com endpoints (Actions read),
    never payload-provided URLs. Failure or missing data must block admission.
    This check does not authenticate the supplied dictionaries itself.
    """
    if (fetched_at.utcoffset() is None or now.utcoffset() is None or
            not timedelta(0) <= now - fetched_at <= timedelta(minutes=1)):
        raise UntrustedJob("GitHub observation is stale or invalid")
    try:
        ids = (job["id"], job["run_id"], job["run_attempt"], run["id"],
               run["run_attempt"], run["workflow_id"], run["repository"]["id"],
               run["head_repository"]["id"], run["actor"]["id"],
               run["triggering_actor"]["id"])
        valid = (
            all(_positive_id(v) for v in ids) and
            event.repository_id == policy.repository_id == run["repository"]["id"] == run["head_repository"]["id"] and
            event.job_id == job["id"] and event.run_id == job["run_id"] == run["id"] and
            job["run_attempt"] == run["run_attempt"] and
            run["workflow_id"] == policy.workflow_id and
            run["actor"]["id"] == run["triggering_actor"]["id"] == policy.actor_id and
            run["event"] == "workflow_dispatch" and run["head_branch"] == "main" and
            run["head_sha"] == job["head_sha"] == policy.commit_sha and
            run["pull_requests"] == [] and
            event.action == job["status"] and event.action in ("queued", "in_progress", "completed")
        )
        labels = job["labels"]
        valid = valid and isinstance(labels, list) and all(isinstance(v, str) for v in labels)
        if valid:
            requested = {v.casefold() for v in labels}
            valid = "jit-small" in requested and requested <= {v.casefold() for v in policy.labels}
        runner = job["runner_id"]
        if event.action == "queued":
            valid = valid and (runner is None or type(runner) is int and runner == 0) and event.runner_id is None
        elif allow_unassigned_completion is True and event.action == "completed" and event.runner_id is None:
            valid = valid and (runner is None or type(runner) is int and runner == 0)
        else:
            valid = valid and _positive_id(runner) and runner == event.runner_id
    except (KeyError, TypeError):
        valid = False
    if not valid:
        raise UntrustedJob("GitHub job does not match the approved pilot policy")
