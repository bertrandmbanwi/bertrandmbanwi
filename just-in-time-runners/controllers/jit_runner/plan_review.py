"""Immutable plan identity supplied by the authenticated review boundary."""

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class ApplyReview:
    plan_sha256: str
    scope_sha256: str
    state_key: str

    def validate_target(self, session, reservation):
        if (not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value)
                    for value in (self.plan_sha256, self.scope_sha256)) or
                self.state_key != f'runners/{session}/{reservation}.tfstate'):
            raise ValueError('Reviewed plan identity does not match the reservation')

    @classmethod
    def from_summary(cls, summary):
        if (summary.get('operation') != 'create' or
                type(summary.get('resource_count')) is not int or summary['resource_count'] != 10):
            raise ValueError('A complete reviewed runner creation plan is required')
        return cls(summary['plan_sha256'], summary['scope_sha256'], summary['state_key'])

    @classmethod
    def from_destroy_summary(cls, summary):
        if (summary.get('operation') != 'destroy' or
                type(summary.get('resource_count')) is not int or
                not 0 <= summary['resource_count'] <= 10):
            raise ValueError('A reviewed runner deletion-only plan is required')
        return cls(summary['plan_sha256'], summary['scope_sha256'], summary['state_key'])
