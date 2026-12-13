"""Run a fixed local job with real policy checks and synthetic service records."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import hmac
import json
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory

from controllers.jit_runner.recovery import Action, Observation, Runner, State, decide_recovery
from controllers.jit_runner.trust import TrustPolicy, UntrustedJob, verify_job
from controllers.jit_runner.webhook import InvalidWebhook, parse_delivery


def admit(scenario, now):
    policy = TrustPolicy(123, 456, 789, "a" * 40, frozenset({"jit-small"}))
    job = dict(id=10, run_id=20, run_attempt=1, head_sha=policy.commit_sha,
               status="queued", runner_id=None, labels=["jit-small"])
    run = dict(id=20, run_attempt=1, workflow_id=456, repository={"id": 123},
               head_repository={"id": 999 if scenario == "fork" else 123},
               actor={"id": 789}, triggering_actor={"id": 789},
               event="workflow_dispatch", head_branch="main",
               head_sha=policy.commit_sha, pull_requests=[])
    body = json.dumps(dict(repository=run["repository"], action="queued",
                           workflow_job=job)).encode()
    secret = secrets.token_hex(32)
    headers = {"X-Hub-Signature-256": "sha256=" + hmac.new(secret.encode(), body, sha256).hexdigest(),
               "X-GitHub-Event": "workflow_job", "X-GitHub-Delivery": "local-1"}
    event = parse_delivery(body + (b" " if scenario == "tamper" else b""), headers,
                           secret=secret, repository_id=123, runner_labels=policy.labels)
    if event is None:
        raise RuntimeError("Expected an eligible job")
    verify_job(event, job, run, policy, fetched_at=now, now=now)
    return event.job_id


def check(runner, observation, now, expected):
    decision = decide_recovery(runner, observation, now=now)
    print(f"  {decision.action.value:<24} {decision.reason}")
    if decision.action != expected:
        raise RuntimeError(f"Expected {expected}, got {decision}")
    return decision.action


def main():
    start = datetime.now(timezone.utc)
    print("Local rehearsal • synthetic GitHub and Azure records • accelerated clock")
    for scenario, expected in (("tamper", InvalidWebhook), ("fork", UntrustedJob)):
        try:
            admit(scenario, start)
        except expected:
            print(f"  BLOCKED                  {scenario}")
        else:
            raise RuntimeError(f"Unexpected admission: {scenario}")

    job_id = admit("trusted", start)
    with TemporaryDirectory(prefix="jit-demo-") as directory:
        workspace = Path(directory)
        print(f"  0 → 1                    local workspace for job {job_id}")
        # No event data is executed. A temporary directory is not a sandbox.
        subprocess.run([sys.executable, "-I", "-c",
                        "from pathlib import Path; Path('result').write_text('ok')"],
                       cwd=workspace, check=True, timeout=10, env={})
        if (workspace / "result").read_text() != "ok":
            raise RuntimeError("Job result missing")
        end = datetime.now(timezone.utc)
        runner = Runner(State.RUNNING, start, ready_at=start, finished_at=end)
        check(runner, Observation(True, False, False, False, end), end, Action.WAIT)
        later = end + timedelta(minutes=2)
        check(runner, Observation(True, False, False, False, later), later, Action.DESTROY)
    if workspace.exists():
        raise RuntimeError("Workspace remains")
    print("  1 → 0                    local workspace removed")
    cleanup = Runner(State.CLEANING_UP, start, finished_at=end)
    check(cleanup, Observation(True, True, None, False, later), later, Action.VERIFY_GITHUB_REMOVAL)
    check(cleanup, Observation(True, True, True, False, end), later, Action.INVESTIGATE)
    check(cleanup, Observation(True, True, True, False, later), later, Action.MARK_DELETED)
    print("Startup failure • simulated ten-minute timeout")
    timeout = start + timedelta(minutes=10)
    for owned, expected in ((False, Action.INVESTIGATE), (True, Action.DESTROY)):
        check(Runner(State.PROVISIONING, start),
              Observation(owned, False, None, False, timeout), timeout, expected)


if __name__ == "__main__":
    main()
