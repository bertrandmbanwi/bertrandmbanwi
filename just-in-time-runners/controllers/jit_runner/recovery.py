"""Pure recovery decisions; no cloud mutations or state persistence.

The live reconciler must obtain fresh GitHub/Azure observations, verify resource
ownership, and dispatch serialized Terraform destroy workflows. This helper must
never be used as proof that a VM was deleted.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum


class State(StrEnum):
    PROVISIONING = "PROVISIONING"
    READY = "READY"
    RUNNING = "RUNNING"
    CLEANING_UP = "CLEANING_UP"
    DELETED = "DELETED"


class Action(StrEnum):
    WAIT = "WAIT"
    DESTROY = "DESTROY"
    VERIFY_GITHUB_REMOVAL = "VERIFY_GITHUB_REMOVAL"
    MARK_DELETED = "MARK_DELETED"
    INVESTIGATE = "INVESTIGATE"


@dataclass(frozen=True)
class Runner:
    state: State
    reserved_at: datetime
    ready_at: datetime | None = None
    finished_at: datetime | None = None
    expires_at: datetime | None = None


@dataclass(frozen=True)
class Observation:
    """None means unknown, not absent; azure_absent includes disks/NICs/IPs."""

    owned: bool
    azure_absent: bool | None
    github_absent: bool | None
    job_running: bool | None
    observed_at: datetime


@dataclass(frozen=True)
class Decision:
    action: Action
    reason: str


def _utc_aware(value: datetime) -> bool:
    return isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None


def decide_recovery(runner: Runner, observation: Observation, *, now: datetime) -> Decision:
    """Decide work under the initial one-runner, 45-minute maximum lease.

    Hard lease expiry is a project test policy, even if a job is still running.
    The destroy workflow must serialize with any outstanding create, recheck
    ownership/session state and retain its tombstone against late dispatches.
    """
    timestamps = [now, runner.reserved_at, observation.observed_at]
    timestamps += [t for t in (runner.ready_at, runner.finished_at) if t is not None]
    if runner.expires_at is not None and not _utc_aware(runner.expires_at):
        raise ValueError("Runner expiry must have a time zone")
    if runner.expires_at is not None and runner.expires_at < runner.reserved_at:
        return Decision(Action.INVESTIGATE, "invalid_expiry")
    if not all(_utc_aware(t) for t in timestamps):
        raise ValueError("Recovery timestamps must have time zones")
    if not isinstance(runner.state, State):
        raise ValueError("Unknown runner state")
    if any(t > now for t in timestamps[1:]):
        return Decision(Action.INVESTIGATE, "future_timestamp")
    if any(t < runner.reserved_at for t in (runner.ready_at, runner.finished_at) if t is not None):
        return Decision(Action.INVESTIGATE, "invalid_timeline")
    if not observation.owned:
        return Decision(Action.INVESTIGATE, "ownership_not_verified")
    if now - observation.observed_at > timedelta(minutes=1):
        return Decision(Action.INVESTIGATE, "stale_observation")
    if observation.azure_absent is True:
        if observation.github_absent is True:
            return Decision(Action.MARK_DELETED, "both_inventories_absent")
        return Decision(Action.VERIFY_GITHUB_REMOVAL, "azure_absent_github_unconfirmed")
    if runner.state == State.DELETED:
        # A tombstone is never permission to provision again.
        return Decision(Action.DESTROY, "resource_after_terminal_state")
    if runner.state == State.CLEANING_UP:
        return Decision(Action.DESTROY, "resume_cleanup")
    deadline = runner.reserved_at + timedelta(minutes=45)
    if runner.expires_at is not None:
        deadline = min(deadline, runner.expires_at)
    if now >= deadline:
        return Decision(Action.DESTROY, "hard_lease_expired")
    if runner.finished_at is not None:
        if observation.job_running is True:
            return Decision(Action.INVESTIGATE, "conflicting_job_status")
        if now - runner.finished_at >= timedelta(minutes=2):
            return Decision(Action.DESTROY, "job_finished")
        return Decision(Action.WAIT, "log_finalization_grace")
    if observation.job_running is True:
        return Decision(Action.WAIT, "job_running_within_lease")
    if runner.state == State.PROVISIONING and now - runner.reserved_at >= timedelta(minutes=10):
        if observation.job_running is False:
            return Decision(Action.DESTROY, "startup_timeout")
        return Decision(Action.INVESTIGATE, "startup_status_unknown")
    if runner.state == State.READY:
        if runner.ready_at is None:
            return Decision(Action.INVESTIGATE, "missing_ready_timestamp")
        if now - runner.ready_at >= timedelta(minutes=5):
            if observation.job_running is False:
                return Decision(Action.DESTROY, "idle_timeout")
            return Decision(Action.INVESTIGATE, "idle_status_unknown")
    return Decision(Action.WAIT, "within_deadline")
