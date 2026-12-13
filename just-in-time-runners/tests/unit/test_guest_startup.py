"""Guest launcher checks with synthetic processes, no runner execution/network."""
import base64
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from guest.install_runner import InstallationBlocked, package_manifest, RECEIPT
from guest.start_runner import StartupBlocked, launch, lease_seconds, read_configuration, read_delivery_pipe


class GuestStartupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.root.chmod(0o700)
        (self.root / RECEIPT).write_text(json.dumps(package_manifest()))
        (self.root / 'bin').mkdir()
        (self.root / 'bin/Runner.Listener').write_text('synthetic, never executed')
        (self.root / 'bin/Runner.Listener').chmod(0o700)
        self.now = datetime(2026, 10, 1, 12, tzinfo=timezone.utc)
        self.expiry = self.now + timedelta(minutes=20)
        self.config = base64.b64encode(b'synthetic-secret-config').decode()
        self.real_popen, self.real_kill = subprocess.Popen, os.killpg
        self.process = Mock(pid=987654, wait=Mock(return_value=0))
        self.popen = patch('guest.start_runner.subprocess.Popen', return_value=self.process).start()
        self.kill = patch('guest.start_runner.os.killpg').start()
        patch('guest.start_runner.platform.system', return_value='Linux').start()
        self.addCleanup(patch.stopall)

    def launch(self):
        return launch(self.root, self.config, self.now, self.expiry, clock=lambda: self.now)

    def test_launch_has_no_secret_argv_inherited_credentials_or_restart(self):
        with patch.dict(os.environ, {'ARM_CLIENT_SECRET': 'must-not-inherit', 'GITHUB_TOKEN': 'must-not-inherit'}):
            self.assertEqual(self.launch(), 0)
        args, kwargs = self.popen.call_args
        self.assertEqual(args[0], [str(self.root.resolve() / 'bin/Runner.Listener'), 'run'])
        self.assertNotIn(self.config, str(args))
        # Retained environment is cleared after launch; inspect it during Popen
        # in the dedicated test below. No command can shell-interpolate the JIT.
        self.assertTrue(kwargs['start_new_session'])
        self.assertEqual(kwargs['stdin'], subprocess.DEVNULL)
        self.assertNotIn(self.config, (self.root / '.jit-started').read_text())
        with self.assertRaises(StartupBlocked):
            self.launch()
        self.popen.assert_called_once()

    def test_only_required_environment_reaches_listener(self):
        captured = {}
        def spawn(*args, **kwargs):
            captured.update(kwargs['env'])
            return self.process
        self.popen.side_effect = spawn
        self.launch()
        self.assertEqual(set(captured), {'PATH', 'HOME', 'LANG', 'ACTIONS_RUNNER_INPUT_JITCONFIG'})
        self.assertEqual(captured['ACTIONS_RUNNER_INPUT_JITCONFIG'], self.config)

    def test_lease_expiry_kills_process_group_and_never_restarts(self):
        self.process.wait.side_effect = [subprocess.TimeoutExpired('synthetic', 1200), 0]
        with self.assertRaises(StartupBlocked):
            self.launch()
        self.kill.assert_called_once()
        self.assertTrue((self.root / '.jit-started').exists())
        self.popen.assert_called_once()

    def test_failed_spawn_leaves_receipt_and_sanitizes_error(self):
        self.popen.side_effect = OSError(self.config)
        with self.assertRaises(StartupBlocked) as caught:
            self.launch()
        self.assertNotIn(self.config, str(caught.exception))
        self.assertTrue((self.root / '.jit-started').exists())

    def test_nonzero_exit_does_not_retry(self):
        self.process.wait.return_value = 2
        with self.assertRaises(StartupBlocked):
            self.launch()
        self.popen.assert_called_once()

    def test_root_used_directory_or_public_permissions_block_before_spawn(self):
        with patch('guest.start_runner.os.geteuid', return_value=0):
            with self.assertRaises(StartupBlocked):
                self.launch()
        self.root.chmod(0o755)
        with self.assertRaises(StartupBlocked):
            self.launch()
        self.root.chmod(0o700)
        (self.root / '.credentials').write_text('synthetic')
        with self.assertRaises(StartupBlocked):
            self.launch()
        self.popen.assert_not_called()

    def test_expired_future_naive_or_extended_lease_is_rejected(self):
        for start, end, now in ((self.now, self.expiry, self.expiry),
                                (self.now, self.expiry, self.now - timedelta(seconds=1)),
                                (self.now, self.now + timedelta(hours=1), self.now),
                                (self.now.replace(tzinfo=None), self.expiry, self.now)):
            with self.assertRaises(StartupBlocked):
                lease_seconds(start, end, now)

    def test_configuration_encoding_and_bound(self):
        self.assertEqual(read_configuration(io.BytesIO(self.config.encode())), self.config)
        for raw in (b'', b'not base64!', b'a' * (1024 * 1024 + 1), b'\xff', b'Zg==='):
            with self.assertRaises(StartupBlocked):
                read_configuration(io.BytesIO(raw))

    def test_real_private_pipe_delivers_only_after_eof(self):
        read_end, write_end = os.pipe()
        try:
            os.write(write_end, self.config.encode())
            os.close(write_end)
            write_end = None
            self.assertEqual(read_delivery_pipe(read_end, 1), self.config)
        finally:
            os.close(read_end)
            if write_end is not None:
                os.close(write_end)

    def test_open_or_regular_file_input_is_not_unbounded_delivery(self):
        read_end, write_end = os.pipe()
        try:
            with self.assertRaises(StartupBlocked):
                read_delivery_pipe(read_end, 0.01)
        finally:
            os.close(read_end)
            os.close(write_end)
        with tempfile.TemporaryFile() as stream:
            with self.assertRaises(StartupBlocked):
                read_delivery_pipe(stream.fileno(), 1)

    def test_real_process_is_stopped_at_deadline(self):
        (self.root / 'bin/Runner.Listener').write_text('#!/bin/sh\nexec sleep 20\n')
        self.expiry = self.now + timedelta(seconds=0.05)
        started = []
        def spawn(*args, **kwargs):
            process = self.real_popen(*args, **kwargs)
            started.append(process)
            return process
        self.popen.side_effect = spawn
        self.kill.side_effect = self.real_kill
        with self.assertRaises(StartupBlocked):
            self.launch()
        self.assertEqual(len(started), 1)
        self.assertEqual(started[0].returncode, -9)

    def test_missing_installation_receipt_blocks_before_configuration_use(self):
        (self.root / RECEIPT).unlink()
        with self.assertRaises(InstallationBlocked):
            self.launch()
        self.popen.assert_not_called()
        self.assertFalse((self.root / '.jit-started').exists())
