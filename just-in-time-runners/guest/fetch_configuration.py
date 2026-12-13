"""Fetch once using VM managed identity; hand off only through a private pipe.

No retry after uncertainty: timeout/lost reply could follow a registration.
Only explicit pre-registration 425 responses allow three bounded attempts.
Trusted bootstrap supplies the fixed worker host, API client ID and lease. The
CLI imposes a delivery alarm; bootstrap additionally bounds the service lifetime.
"""

import argparse
from datetime import datetime, timezone
import http.client
import io
import json
import os
from pathlib import Path
import re
import signal
import ssl
import subprocess
import sys
import time
from urllib.parse import urlencode

if __package__:
    from .start_runner import lease_seconds, read_configuration, timestamp
else:
    from start_runner import lease_seconds, read_configuration, timestamp


class DeliveryBlocked(RuntimeError):
    pass


class DeliveryPending(DeliveryBlocked):
    pass


def _request(connection, method, path, headers, limit):
    try:
        connection.request(method, path, body=b'' if method == 'POST' else None, headers=headers)
        response = connection.getresponse()
        if method == 'POST' and response.status == 425:
            raise DeliveryPending('Successful apply is not yet confirmed')
        # Never follow redirects or echo an error body (which may contain tokens).
        if response.status != 200:
            raise DeliveryBlocked('Delivery was not confirmed; do not retry registration')
        data = response.read(limit + 1)
        if not 0 < len(data) <= limit:
            raise DeliveryBlocked('Delivery response size was invalid')
        return data
    finally:
        connection.close()


def fetch_configuration(host, client_id, session, reservation, *, now=None):
    """Direct connections, no environment proxy, redirect, bearer cache or file."""
    if (not isinstance(host, str) or
            not re.fullmatch(r'jit-[a-z0-9-]{1,50}-worker(?:-[a-z0-9]{1,32}\.[a-z0-9-]{1,32})?\.azurewebsites\.net', host) or
            not re.fullmatch(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}', client_id) or
            not re.fullmatch(r'[a-z0-9-]{1,40}', session) or
            not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', reservation)):
        raise DeliveryBlocked('Invalid trusted delivery configuration')
    now = now or (lambda: datetime.now(timezone.utc))
    audience = 'api://' + client_id
    query = urlencode({'api-version': '2018-02-01', 'resource': audience})
    try:
        raw = _request(http.client.HTTPConnection('169.254.169.254', timeout=5), 'GET',
                       '/metadata/identity/oauth2/token?' + query, {'Metadata': 'true'}, 32 * 1024)
        token = json.loads(raw)
        if (token['token_type'] != 'Bearer' or token['resource'] != audience or
                int(token['expires_on']) <= now().timestamp() + 30 or
                not isinstance(token['access_token'], str) or
                not re.fullmatch(r'[A-Za-z0-9_.-]{1,24000}', token['access_token'])):
            raise DeliveryBlocked('Managed identity token was not confirmed')
        headers = {'Authorization': 'Bearer ' + token['access_token'],
                   'Accept': 'application/octet-stream', 'Cache-Control': 'no-store'}
        try:
            for attempt in range(3):
                connection = http.client.HTTPSConnection(host, timeout=10, context=ssl.create_default_context())
                try:
                    raw = _request(connection, 'POST', f'/api/jit/{session}/{reservation}', headers, 64 * 1024)
                    break
                except DeliveryPending:
                    # Our endpoint returns 425 only before claiming registration.
                    # All other failures, including ambiguous 5xx/timeouts, stop.
                    if attempt == 2:
                        raise
                    time.sleep(5)
        finally:
            headers.clear()
            token.clear()
        return read_configuration(io.BytesIO(raw))
    except Exception:
        raise DeliveryBlocked('Configuration delivery failed; require cleanup') from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', required=True)
    parser.add_argument('--client-id', required=True)
    parser.add_argument('--session', required=True)
    parser.add_argument('--reservation', required=True)
    parser.add_argument('--runner-directory', required=True, type=Path)
    parser.add_argument('--reserved-at', required=True, type=timestamp)
    parser.add_argument('--expires-at', required=True, type=timestamp)
    args = parser.parse_args()
    process = None
    try:
        if os.geteuid() == 0:
            raise DeliveryBlocked('Use the dedicated unprivileged runner account')
        remaining = lease_seconds(args.reserved_at, args.expires_at, datetime.now(timezone.utc))
        def timed_out(*_):
            raise DeliveryBlocked('Guest delivery deadline reached')
        previous = signal.signal(signal.SIGALRM, timed_out)
        signal.setitimer(signal.ITIMER_REAL, min(60, remaining))
        try:
            configuration = fetch_configuration(args.host, args.client_id, args.session, args.reservation)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous)
        remaining = lease_seconds(args.reserved_at, args.expires_at, datetime.now(timezone.utc))
        process = subprocess.Popen([
            sys.executable, str(Path(__file__).with_name('start_runner.py')),
            '--runner-directory', str(args.runner_directory),
            '--reserved-at', args.reserved_at.isoformat(), '--expires-at', args.expires_at.isoformat(),
        ], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env={'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'})
        process.communicate(configuration.encode('ascii'), timeout=remaining + 5)
        if process.returncode != 0:
            raise DeliveryBlocked('Runner did not finish normally')
        return 0
    except Exception:
        print('Guest delivery/startup failed; require independent cleanup.', file=sys.stderr)
        return 1
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait()


if __name__ == '__main__':
    sys.exit(main())
