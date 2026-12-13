import base64
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
import unittest

from controllers.jit_runner.guest_auth import authorize_guest, GuestDenied, TENANT, OBJECT
from controllers.jit_runner.plan_review import ApplyReview
from controllers.jit_runner.vm_identity import VirtualMachineIdentity


class GuestAuthTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 10, 1, tzinfo=timezone.utc)
        name = 'jit-' + hashlib.sha256(b'demo/reservation').hexdigest()[:20]
        self.identity = VirtualMachineIdentity(
            '/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/rg-demo/'
            'providers/Microsoft.Compute/virtualMachines/' + name,
            '00000000-0000-0000-0000-000000000002', '00000000-0000-0000-0000-000000000003',
            '00000000-0000-0000-0000-000000000004',
            ApplyReview('a' * 64, 'b' * 64, 'runners/demo/reservation.tfstate'), self.now)
        self.claims = [{'typ': TENANT, 'val': self.identity.tenant_id},
                       {'typ': OBJECT, 'val': self.identity.principal_id}]

    def header(self, **changes):
        value = dict(auth_typ='aad', claims=self.claims) | changes
        return {'X-MS-CLIENT-PRINCIPAL': base64.b64encode(json.dumps(value).encode()).decode()}

    def authorize(self, headers, identity=None):
        return authorize_guest(headers, identity or self.identity,
                               session='demo', reservation='reservation', now=self.now)

    def test_platform_mapped_and_unmapped_claims(self):
        self.authorize(self.header())
        self.claims[0]['typ'], self.claims[1]['typ'] = 'tid', 'oid'
        self.authorize(self.header())

    def test_wrong_tenant_or_principal_rejected(self):
        for index in (0, 1):
            original = self.claims[index]['val']
            self.claims[index]['val'] = '00000000-0000-0000-0000-000000000099'
            with self.assertRaises(GuestDenied):
                self.authorize(self.header())
            self.claims[index]['val'] = original

    def test_missing_oversized_malformed_headers_and_provider(self):
        for headers in ({}, {'X-MS-CLIENT-PRINCIPAL': 'a' * 16385},
                        {'X-MS-CLIENT-PRINCIPAL': '%%%bad'}, self.header(auth_typ='github'),
                        self.header(claims=[]), self.header(claims=[None])):
            with self.subTest(headers=list(headers)):
                with self.assertRaises(GuestDenied):
                    self.authorize(headers)

    def test_duplicate_aliases_and_headers_rejected(self):
        self.claims.append({'typ': 'oid', 'val': self.identity.principal_id})
        with self.assertRaises(GuestDenied):
            self.authorize(self.header())
        self.claims.pop()
        header = self.header()
        header['x-ms-client-principal'] = header['X-MS-CLIENT-PRINCIPAL']
        with self.assertRaises(GuestDenied):
            self.authorize(header)

    def test_stale_future_and_other_vm_rejected(self):
        for identity in (replace(self.identity, observed_at=self.now-timedelta(seconds=61)),
                         replace(self.identity, observed_at=self.now+timedelta(seconds=1)),
                         replace(self.identity, resource_id=self.identity.resource_id+'other')):
            with self.assertRaises(ValueError):
                self.authorize(self.header(), identity)

    def test_duplicate_json_identity_rejected(self):
        raw = '{"auth_typ":"aad","auth_typ":"aad","claims":[]}'
        with self.assertRaises(GuestDenied):
            self.authorize({'X-MS-CLIENT-PRINCIPAL': base64.b64encode(raw.encode()).decode()})
