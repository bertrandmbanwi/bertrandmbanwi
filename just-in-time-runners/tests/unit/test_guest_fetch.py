from datetime import datetime, timezone
import json
import ssl
import unittest
from unittest.mock import Mock, patch

from guest.fetch_configuration import fetch_configuration, DeliveryBlocked


class GuestFetchTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 10, 1, tzinfo=timezone.utc)
        self.client = '00000000-0000-0000-0000-000000000001'
        self.host = 'jit-synthetic-worker.azurewebsites.net'
        self.token = dict(access_token='synthetic.token.only', token_type='Bearer',
                          resource='api://' + self.client, expires_on=str(int(self.now.timestamp())+3600))
        self.imds, self.remote = Mock(), Mock()
        self.imds.getresponse.return_value.status = 200
        self.imds.getresponse.return_value.read.side_effect = lambda _: json.dumps(self.token).encode()
        self.remote.getresponse.return_value.status = 200
        self.remote.getresponse.return_value.read.return_value = b'c3ludGhldGlj'
        self.sent = []
        self.remote.request.side_effect = lambda *args, **kwargs: self.sent.append((args, dict(kwargs['headers'])))
        self.http = patch('guest.fetch_configuration.http.client.HTTPConnection', return_value=self.imds).start()
        self.https = patch('guest.fetch_configuration.http.client.HTTPSConnection', return_value=self.remote).start()
        self.addCleanup(patch.stopall)

    def fetch(self, host=None):
        return fetch_configuration(host or self.host, self.client, 'demo', 'reservation', now=lambda: self.now)

    def test_imds_direct_and_tls_delivery_no_query_secret(self):
        self.assertEqual(self.fetch(), 'c3ludGhldGlj')
        self.http.assert_called_once_with('169.254.169.254', timeout=5)
        _, options = self.https.call_args
        self.assertEqual(options['context'].verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(options['context'].check_hostname)
        args, headers = self.sent[0]
        self.assertEqual(args, ('POST', '/api/jit/demo/reservation'))
        self.assertEqual(headers['Authorization'], 'Bearer synthetic.token.only')
        self.imds.close.assert_called_once()
        self.remote.close.assert_called_once()

    def test_redirect_timeout_and_lost_response_never_retry(self):
        for status in (301, 302, 401, 403, 409, 500, 503):
            self.remote.reset_mock()
            self.remote.getresponse.return_value.status = status
            with self.assertRaises(DeliveryBlocked):
                self.fetch()
            self.remote.request.assert_called_once()
            self.remote.getresponse.return_value.read.assert_not_called()
        self.remote.reset_mock()
        self.remote.getresponse.side_effect = TimeoutError('synthetic.token.only')
        with self.assertRaises(DeliveryBlocked) as caught:
            self.fetch()
        self.assertNotIn('synthetic.token.only', str(caught.exception))
        self.remote.request.assert_called_once()

    def test_only_explicit_pre_registration_pending_can_retry(self):
        self.remote.getresponse.return_value.status = 425
        with patch('guest.fetch_configuration.time.sleep') as sleep:
            with self.assertRaises(DeliveryBlocked):
                self.fetch()
        self.assertEqual(self.remote.request.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_foreign_host_or_url_rejected_before_token_request(self):
        for host in ('evil.example', 'https://'+self.host, self.host+':443',
                     self.host+'/path', 'jit-example-ingress.azurewebsites.net'):
            with self.assertRaises(DeliveryBlocked):
                self.fetch(host)
        self.http.assert_not_called()

    def test_unique_azure_default_hostname_supported(self):
        self.assertEqual(self.fetch('jit-test-worker-abc123.eastus2-01.azurewebsites.net'), 'c3ludGhldGlj')

    def test_bad_or_expired_imds_token_never_sent(self):
        original = dict(self.token)
        for change in (dict(token_type='Basic'), dict(resource='https://management.azure.com/'),
                       dict(expires_on='0'), dict(access_token='bad\r\nHeader: bad')):
            self.token = original | change
            with self.assertRaises(DeliveryBlocked):
                self.fetch()
        self.https.assert_not_called()

    def test_oversized_or_invalid_configuration_rejected(self):
        for payload in (b'a' * (65536+1), b'not base64', b''):
            self.remote.getresponse.return_value.read.return_value = payload
            with self.assertRaises(DeliveryBlocked):
                self.fetch()
