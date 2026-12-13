"""Fresh ARM ownership evidence supplied only by the trusted lifecycle host.

This is an internal value object, not a bearer credential or JWT verifier.
Never deserialize it from a webhook, VM request, or workflow input.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import re

from .plan_review import ApplyReview

UUID = r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}'


@dataclass(frozen=True)
class VirtualMachineIdentity:
    resource_id: str
    instance_id: str
    principal_id: str
    tenant_id: str
    review: ApplyReview
    observed_at: datetime

    def validate(self, session, reservation, *, now):
        if not isinstance(self.review, ApplyReview):
            raise ValueError("Reviewed VM plan identity required")
        self.review.validate_target(session, reservation)
        name = 'jit-' + hashlib.sha256(f'{session}/{reservation}'.encode()).hexdigest()[:20]
        pattern = (rf'/subscriptions/{UUID}/resourceGroups/[A-Za-z0-9_-]{{1,90}}'
                   rf'/providers/Microsoft.Compute/virtualMachines/{name}')
        if (not isinstance(self.resource_id, str) or not re.fullmatch(pattern, self.resource_id, re.I) or
                not all(isinstance(value, str) and re.fullmatch(UUID, value)
                        for value in (self.instance_id, self.principal_id, self.tenant_id)) or
                not isinstance(self.observed_at, datetime) or self.observed_at.utcoffset() is None or
                not isinstance(now, datetime) or now.utcoffset() is None or
                not timedelta(0) <= now - self.observed_at <= timedelta(minutes=1)):
            raise ValueError('Fresh reservation-bound VM identity required')

    @property
    def fields(self):
        return dict(AzureResourceId=self.resource_id, AzureInstanceId=self.instance_id,
                    AzurePrincipalId=self.principal_id, AzureTenantId=self.tenant_id,
                    AzureObservedAt=self.observed_at)
