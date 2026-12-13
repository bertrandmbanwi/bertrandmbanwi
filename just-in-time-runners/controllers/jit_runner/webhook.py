"""Validate GitHub webhook signatures before parsing any event data.

Reference: https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries
This module does not enqueue events, reserve capacity, or provision resources.
"""

from dataclasses import dataclass
import hashlib
import hmac
import json
import re
from collections.abc import Mapping


class InvalidWebhook(ValueError):
    """Malformed or unauthenticated delivery. Messages never include payloads."""


@dataclass(frozen=True)
class JobEvent:
    delivery_id: str
    repository_id: int
    job_id: int
    run_id: int
    action: str
    runner_id: int | None


def verify_signature(body: bytes, secret: str, signature: str | None) -> None:
    """Verify HMAC-SHA256 over the unmodified request bytes."""
    if not secret:
        raise ValueError("Webhook secret is not configured")
    if not isinstance(signature, str) or not re.fullmatch(r"sha256=[0-9a-f]{64}", signature):
        raise InvalidWebhook("Invalid webhook signature")
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise InvalidWebhook("Invalid webhook signature")


def _positive_id(value: object) -> bool:
    return type(value) is int and value > 0


def parse_delivery(
    body: bytes,
    headers: Mapping[str, str],
    *,
    secret: str,
    repository_id: int,
    runner_labels: frozenset[str],
) -> JobEvent | None:
    """Return a verified eligible event; ignore other valid event types/classes.

    Headers are case-insensitive. Repository identity is an immutable numeric ID.
    Required labels must fit on this one approved runner class. Lifecycle events
    are retained even if labels are missing: cleanup must correlate runner_id
    against owned state, never authorize deletion based on this payload alone.
    Signature validation is not replay protection or workflow trust approval.
    """
    if not _positive_id(repository_id) or not runner_labels:
        raise ValueError("Repository and runner class must be configured")
    normalized = {key.lower(): value for key, value in headers.items()}
    verify_signature(body, secret, normalized.get("x-hub-signature-256"))
    if normalized.get("x-github-event") != "workflow_job":
        return None
    delivery_id = normalized.get("x-github-delivery", "")
    if not re.fullmatch(r"[A-Za-z0-9-]{1,128}", delivery_id):
        raise InvalidWebhook("Invalid delivery identifier")
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeError) as exc:
        raise InvalidWebhook("Invalid JSON payload") from exc
    if not isinstance(payload, dict):
        raise InvalidWebhook("Invalid event payload")
    repository = payload.get("repository")
    if not isinstance(repository, dict) or not _positive_id(repository.get("id")):
        raise InvalidWebhook("Invalid repository identity")
    if repository["id"] != repository_id:
        return None
    action = payload.get("action")
    if action not in ("queued", "in_progress", "completed"):
        return None
    job = payload.get("workflow_job")
    if not isinstance(job, dict) or not all(_positive_id(job.get(key)) for key in ("id", "run_id")):
        raise InvalidWebhook("Invalid job identity")
    if action == "queued":
        labels = job.get("labels")
        if not isinstance(labels, list) or not all(isinstance(label, str) for label in labels):
            raise InvalidWebhook("Invalid job labels")
        requested = {label.casefold() for label in labels}
        available = {label.casefold() for label in runner_labels}
        if "jit-small" not in requested or not requested <= available:
            return None
    runner_id = job.get("runner_id")
    if runner_id is not None and (type(runner_id) is not int or runner_id < 0):
        raise InvalidWebhook("Invalid runner identity")
    return JobEvent(delivery_id, repository_id, job["id"], job["run_id"], action, runner_id or None)
