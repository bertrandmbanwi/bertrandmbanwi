"""Verified package extraction with tiny synthetic archives; no network."""
import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from guest.install_runner import install, verify_installation, InstallationBlocked, RECEIPT


class GuestInstallTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.archive = self.root / 'package.tar.gz'
        self.target = self.root / 'runner'

    def package(self, extras=(), *, listener=True):
        with tarfile.open(self.archive, 'w:gz') as archive:
            if listener:
                member = tarfile.TarInfo('bin/Runner.Listener')
                member.size, member.mode = 9, 0o755
                archive.addfile(member, io.BytesIO(b'synthetic'))
            for member, content in extras:
                archive.addfile(member, io.BytesIO(content) if content is not None else None)
        raw = self.archive.read_bytes()
        self.manifest = dict(version='1.2.3', platform='linux-x64', bytes=len(raw),
                             sha256=hashlib.sha256(raw).hexdigest())

    def install(self):
        with patch('guest.install_runner.package_manifest', return_value=self.manifest):
            return install(self.archive, self.target)

    def test_verified_archive_installs_privately_once(self):
        self.package()
        self.assertEqual(self.install(), '1.2.3')
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.target / 'bin/Runner.Listener').stat().st_mode & 0o777, 0o700)
        self.assertEqual(json.loads((self.target / RECEIPT).read_text()), self.manifest)
        with self.assertRaises(FileExistsError):
            self.install()

    def test_digest_or_size_mismatch_has_no_completion_receipt(self):
        self.package()
        self.manifest['sha256'] = '0' * 64
        with self.assertRaises(InstallationBlocked):
            self.install()
        self.assertFalse((self.target / RECEIPT).exists())
        self.assertFalse((self.target / 'bin').exists())
        self.target = self.root / 'other'
        self.manifest['bytes'] -= 1
        with self.assertRaises(InstallationBlocked):
            self.install()

    def test_traversal_absolute_reserved_and_special_members_rejected(self):
        for index, (name, kind, link) in enumerate((
            ('../outside', tarfile.REGTYPE, ''), ('/absolute', tarfile.REGTYPE, ''),
            (RECEIPT, tarfile.REGTYPE, ''), ('pipe', tarfile.FIFOTYPE, ''),
            ('link', tarfile.SYMTYPE, '/etc/passwd'), ('hard', tarfile.LNKTYPE, 'bin/Runner.Listener'),
            ('externals/node20/bin/npm', tarfile.SYMTYPE, '/etc/passwd'),
        )):
            with self.subTest(name=name):
                self.target = self.root / f'runner{index}'
                member = tarfile.TarInfo(name)
                member.type, member.linkname = kind, link
                self.package([(member, b'' if kind == tarfile.REGTYPE else None)])
                with self.assertRaises(InstallationBlocked):
                    self.install()
                self.assertFalse((self.target / RECEIPT).exists())
                self.assertFalse((self.target / 'bin').exists())
        self.assertFalse((self.root / 'outside').exists())

    def test_only_pinned_relative_node_link_is_created(self):
        target = tarfile.TarInfo('externals/node20/lib/node_modules/npm/bin/npm-cli.js')
        target.size = 1
        link = tarfile.TarInfo('externals/node20/bin/npm')
        link.type, link.linkname = tarfile.SYMTYPE, '../lib/node_modules/npm/bin/npm-cli.js'
        directory = tarfile.TarInfo('externals/node20/bin')
        directory.type = tarfile.DIRTYPE
        self.package([(link, None), (directory, None), (target, b'x')])
        self.install()
        self.assertTrue((self.target / link.name).is_symlink())
        self.assertEqual((self.target / link.name).read_bytes(), b'x')

    def test_duplicate_members_and_expansion_bound_rejected(self):
        duplicate = tarfile.TarInfo('bin/Runner.Listener')
        self.package([(duplicate, b'')])
        with self.assertRaises(InstallationBlocked):
            self.install()
        self.target = self.root / 'bounded'
        self.package()
        with patch('guest.install_runner.MAX_UNPACKED', 1):
            with self.assertRaises(InstallationBlocked):
                self.install()

    def test_interrupted_unpack_never_produces_receipt(self):
        self.package()
        with patch('guest.install_runner.shutil.copyfileobj', side_effect=OSError('synthetic disk failure')):
            with self.assertRaises(OSError):
                self.install()
        self.assertFalse((self.target / RECEIPT).exists())

    def test_missing_listener_or_changed_receipt_cannot_verify(self):
        self.package(listener=False)
        with self.assertRaises(InstallationBlocked):
            self.install()
        self.target = self.root / 'complete'
        self.package()
        self.install()
        (self.target / RECEIPT).write_text('{}')
        with patch('guest.install_runner.package_manifest', return_value=self.manifest):
            with self.assertRaises(InstallationBlocked):
                verify_installation(self.target)
