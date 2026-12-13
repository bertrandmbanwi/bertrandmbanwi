"""One launch of a preinstalled runner from a private stdin configuration pipe.

Guest authentication/delivery and package installation are separate gates. This
program has no Azure/GitHub administration credentials and never creates or
removes infrastructure. Do not invoke until the delivery boundary is verified.
"""

import argparse
import base64
from datetime import datetime, timezone
import os
from pathlib import Path
import platform
import signal
import select
import time
import stat
import subprocess
import sys

if __package__:
    from .install_runner import InstallationBlocked, verify_installation
else:
    from install_runner import InstallationBlocked, verify_installation

MAX_CONFIG_BYTES = 64 * 1024  # Below Linux single-environment-string size limit.


class StartupBlocked(RuntimeError):
    pass


def lease_seconds(reserved_at, expires_at, now):
    if (any(not isinstance(value, datetime) or value.utcoffset() is None
            for value in (reserved_at, expires_at, now)) or
            not 0 < (expires_at - reserved_at).total_seconds() <= 2700 or
            not reserved_at <= now < expires_at):
        raise StartupBlocked('Runner lease is invalid or expired')
    return (expires_at - now).total_seconds()


def read_configuration(stream):
    # stdin must be a private delivery pipe, never cloud-init or a config file.
    raw = stream.read(MAX_CONFIG_BYTES + 1)
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_CONFIG_BYTES:
        raise StartupBlocked('Missing or oversized JIT configuration')
    try:
        value = raw.decode('ascii').strip()
        decoded = base64.b64decode(value, validate=True)
        if not decoded or base64.b64encode(decoded).decode() != value:
            raise ValueError('Noncanonical configuration')
        return value
    except (UnicodeError, ValueError):
        raise StartupBlocked('Invalid JIT configuration encoding') from None


def read_delivery_pipe(descriptor, timeout):
    if not stat.S_ISFIFO(os.fstat(descriptor).st_mode) or timeout <= 0:
        raise StartupBlocked('A private bounded configuration pipe is required')
    deadline, chunks, length = time.monotonic() + timeout, [], 0
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([descriptor], [], [], remaining)[0]:
            raise StartupBlocked('Configuration delivery timed out')
        chunk = os.read(descriptor, min(8192, MAX_CONFIG_BYTES + 1 - length))
        if not chunk:
            import io
            return read_configuration(io.BytesIO(b''.join(chunks)))
        chunks.append(chunk)
        length += len(chunk)
        if length > MAX_CONFIG_BYTES:
            raise StartupBlocked('Configuration delivery exceeded the size bound')


def _kill_group(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def launch(directory, configuration, reserved_at, expires_at, *, clock=None):
    """No shell, re-registration, restart loop, inherited credentials or raw logs.

    The persistent local receipt prevents accidental retries on this disposable
    VM; it is not tamper-proof against a job running as the same Unix user.
    GitHub's JIT one-job behavior and independent cloud teardown are authoritative.
    """
    clock = clock or (lambda: datetime.now(timezone.utc))
    if platform.system() != 'Linux' or os.geteuid() == 0:
        raise StartupBlocked('Use the dedicated unprivileged Linux runner account')
    lease_seconds(reserved_at, expires_at, clock())
    # Revalidate even when called internally instead of through main().
    import io
    configuration = read_configuration(io.BytesIO(configuration.encode('ascii')))
    directory = Path(directory)
    if not directory.is_absolute() or directory.is_symlink():
        raise StartupBlocked('Use an absolute private runner directory')
    directory = directory.resolve(strict=True)
    info = directory.stat()
    if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise StartupBlocked('Runner directory must be owned by the runner with mode 0700')
    verify_installation(directory)
    listener = directory / 'bin/Runner.Listener'
    if listener.is_symlink() or not listener.is_file() or not os.access(listener, os.X_OK):
        raise StartupBlocked('Verified runner package is not installed')
    # An existing registration/work directory is not a fresh disposable runner.
    if any((directory / name).exists() for name in ('.runner', '.credentials', '_work')):
        raise StartupBlocked('Runner directory was already used')
    receipt = directory / '.jit-started'
    try:
        descriptor = os.open(receipt, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise StartupBlocked('Runner launch was already attempted; require cleanup') from None
    with os.fdopen(descriptor, 'w') as stream:
        stream.write(expires_at.astimezone(timezone.utc).isoformat() + '\n')
        stream.flush()
        os.fsync(stream.fileno())
    # The pinned upstream runner supports ACTIONS_RUNNER_INPUT_* and removes
    # these variables during argument parsing before launching any job worker.
    # Keep the JIT value out of argv; do not inherit controller/ARM/App secrets.
    environment = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': str(directory),
                   'LANG': 'C.UTF-8', 'ACTIONS_RUNNER_INPUT_JITCONFIG': configuration}
    process = None
    try:
        remaining = lease_seconds(reserved_at, expires_at, clock())
        process = subprocess.Popen([str(listener), 'run'], cwd=directory, env=environment,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=True)
        code = process.wait(timeout=remaining)
        if code != 0:
            raise StartupBlocked('Runner exited unsuccessfully; require cleanup')
        return code  # Exit is not evidence of successful job or cloud deletion.
    except subprocess.TimeoutExpired:
        raise StartupBlocked('Runner lease expired; require cleanup') from None
    except (OSError, subprocess.SubprocessError):
        raise StartupBlocked('Runner startup outcome is unresolved; require cleanup') from None
    finally:
        environment.clear()
        if process is not None:
            _kill_group(process)
            process.wait()


def timestamp(value):
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        raise argparse.ArgumentTypeError('Use an aware ISO timestamp') from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runner-directory', required=True, type=Path)
    parser.add_argument('--reserved-at', required=True, type=timestamp)
    parser.add_argument('--expires-at', required=True, type=timestamp)
    args = parser.parse_args()
    try:
        if sys.stdin.isatty():
            raise StartupBlocked('A private configuration pipe is required')
        remaining = lease_seconds(args.reserved_at, args.expires_at, datetime.now(timezone.utc))
        configuration = read_delivery_pipe(sys.stdin.fileno(), min(60, remaining))
        launch(args.runner_directory, configuration, args.reserved_at, args.expires_at)
        print('Runner process finished; independent job and teardown verification required.')
        return 0
    except (StartupBlocked, InstallationBlocked, OSError, ValueError, KeyboardInterrupt):
        print('Runner did not finish normally; preserve diagnostics and require cleanup.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
