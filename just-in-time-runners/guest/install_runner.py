"""Verify and unpack the pinned official runner into a fresh private directory.

No network, package-manager, runner execution or infrastructure operations. The
trusted image/bootstrap stage must supply Linux dependencies independently.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tarfile
import tempfile
import sys

MANIFEST = Path(__file__).with_name('runner-package.json')
RECEIPT = '.package-verified.json'
MAX_MEMBERS = 25000
MAX_UNPACKED = 2 * 1024**3
# The pinned official archive contains these six relative Node tool links.
ALLOWED_LINKS = {f'externals/{node}/bin/{tool}': target
                 for node in ('node20', 'node24')
                 for tool, target in (
                     ('corepack', '../lib/node_modules/corepack/dist/corepack.js'),
                     ('npm', '../lib/node_modules/npm/bin/npm-cli.js'),
                     ('npx', '../lib/node_modules/npm/bin/npx-cli.js'))}


class InstallationBlocked(RuntimeError):
    pass


def package_manifest():
    data = json.loads(MANIFEST.read_text())
    version = data.get('version')
    if (not isinstance(version, str) or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version) or
            data.get('platform') != 'linux-x64' or
            data.get('url') != f'https://github.com/actions/runner/releases/download/v{version}/actions-runner-linux-x64-{version}.tar.gz' or
            not isinstance(data.get('sha256'), str) or not re.fullmatch(r'[0-9a-f]{64}', data['sha256']) or
            type(data.get('bytes')) is not int or not 0 < data['bytes'] <= 512 * 1024**2):
        raise InstallationBlocked('Invalid pinned package manifest')
    return {key: data[key] for key in ('version', 'platform', 'sha256', 'bytes')}


def verify_installation(directory):
    """Trusted bootstrap receipt, not attestation against a compromised guest."""
    directory = Path(directory)
    receipt, listener = directory / RECEIPT, directory / 'bin/Runner.Listener'
    if (receipt.is_symlink() or listener.is_symlink() or
            not receipt.is_file() or receipt.stat().st_size > 1024 or
            json.loads(receipt.read_text()) != package_manifest() or
            not listener.is_file() or not os.access(listener, os.X_OK)):
        raise InstallationBlocked('Complete pinned runner installation required')


def install(archive_path, destination):
    manifest = package_manifest()
    destination = Path(destination)
    if not destination.is_absolute():
        raise InstallationBlocked('Absolute fresh installation directory required')
    # Exclusive creation refuses an existing directory, symlink or partial install.
    destination.mkdir(mode=0o700)
    destination = destination.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix='jit-package-') as temporary:
        snapshot = Path(temporary) / 'verified.tar.gz'
        digest, size = hashlib.sha256(), 0
        with Path(archive_path).open('rb') as source, snapshot.open('xb') as target:
            for chunk in iter(lambda: source.read(1024 * 1024), b''):
                size += len(chunk)
                if size > manifest['bytes']:
                    raise InstallationBlocked('Package size mismatch')
                digest.update(chunk)
                target.write(chunk)
        if size != manifest['bytes'] or digest.hexdigest() != manifest['sha256']:
            raise InstallationBlocked('Package integrity verification failed')
        # Extract files/directories privately; create only the six pinned links last.
        # Do not delegate path/link/ownership interpretation to extractall().
        with tarfile.open(snapshot, 'r:gz') as archive:
            members, seen, total = [], set(), 0
            for member in archive:
                path = PurePosixPath(member.name)
                if (path.is_absolute() or '..' in path.parts or '\\' in member.name or
                        any(ord(c) < 32 for c in member.name) or
                        not (member.isfile() or member.isdir() or
                             member.issym() and ALLOWED_LINKS.get(str(path)) == member.linkname) or member.issparse() or
                        (path.parts and (path.parts[0] in {RECEIPT, '.jit-started', '.runner', '.credentials', '_work'}))):
                    raise InstallationBlocked('Unsupported package member')
                key = str(path)
                if key in seen or (key == '.' and not member.isdir()):
                    raise InstallationBlocked('Duplicate package member')
                seen.add(key)
                total += member.size
                members.append((member, path))
                if len(members) > MAX_MEMBERS or total > MAX_UNPACKED:
                    raise InstallationBlocked('Package exceeds extraction bounds')
            for member, path in members:
                if member.issym():
                    continue
                target = destination.joinpath(*path.parts)
                if member.isdir():
                    target.mkdir(mode=0o700, parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with archive.extractfile(member) as source, target.open('xb') as output:
                    shutil.copyfileobj(source, output, length=1024 * 1024)
                target.chmod(0o700 if member.mode & 0o111 else 0o600)
            for member, path in members:
                if member.issym():
                    target = destination.joinpath(*path.parts)
                    resolved = (target.parent / member.linkname).resolve(strict=True)
                    if not resolved.is_relative_to(destination) or not resolved.is_file():
                        raise InstallationBlocked('Invalid pinned package link target')
                    target.symlink_to(member.linkname)
        listener = destination / 'bin/Runner.Listener' 
        if not listener.is_file() or not os.access(listener, os.X_OK):
            raise InstallationBlocked('Pinned package has no executable listener')
        with (destination / RECEIPT).open('x') as output:
            json.dump(manifest, output, sort_keys=True)
            output.flush()
            os.fsync(output.fileno())
        (destination / RECEIPT).chmod(0o600)
    verify_installation(destination)
    return manifest['version']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', required=True, type=Path)
    parser.add_argument('--destination', required=True, type=Path)
    args = parser.parse_args()
    try:
        version = install(args.archive, args.destination)
        print(f'Pinned runner {version} unpacked; runtime dependencies and live approval still required.')
        return 0
    except (InstallationBlocked, OSError, ValueError, tarfile.TarError):
        print('Runner installation failed; do not start or reuse the partial directory.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
