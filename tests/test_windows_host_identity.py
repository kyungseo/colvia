"""Exercise the system PowerShell identity and MXC environment gates."""
from contextlib import contextmanager
from io import BytesIO
import json
from pathlib import PureWindowsPath
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from colvia.codec import RecordError
from colvia.platforms import windows_architecture
from colvia.platforms.windows_codex_mxc_check import probe_process_container
from colvia.platforms.windows_system_powershell import (
    ERROR, _SYSTEM32, _TRUSTED_INSTALLER, _validate_acl, hold_verified_system_powershell,
)


class ShellFiles:
    def __init__(self, *, size, aliases, official=True):
        self.api = self
        self.image = b'MZ' + bytes(58) + (64).to_bytes(4, 'little') + b'PE\0\0\x64\x86'
        self.image += bytes(size - len(self.image))
        self.aliases = aliases
        self.catalog_verified = official
        self.mapped_id = 1
        self.handles = {}

    @contextmanager
    def opened(self, name, *, access=0x20080, share):
        assert share == 1
        handle = object()
        self.handles[handle] = name, self.mapped_id
        try:
            yield handle
        finally:
            del self.handles[handle]

    def state(self, handle, name):
        assert self.handles[handle][0] == name
        directory = name != str(_SYSTEM32)
        return dict(identity=self.handles[handle][1], directory=directory, symlink=False,
                    links=self.aliases, size=0 if directory else len(self.image))

    def check_final_path(self, handle, name, *, exact):
        assert exact and self.handles[handle][0] == name

    def _stream_handle(self, handle):
        assert self.handles[handle][0] == str(_SYSTEM32)
        return BytesIO(self.image)

    def acl(self, handle, *, system_image=False):
        assert system_image == (self.handles[handle][0] == str(_SYSTEM32))
        return _validate_acl(_TRUSTED_INSTALLER, [(0, 0, 0x100, _TRUSTED_INSTALLER)],
                             system_image=system_image)

    def microsoft_catalog(self, handle, name):
        assert str(name) == str(_SYSTEM32) == self.handles[handle][0]
        return self.catalog_verified


class SystemPowerShellTests(unittest.TestCase):
    def test_trust_unchanged_when_size_and_hardlink_count_change(self):
        for size, aliases in ((491520, 2), (512000, 3), (514048, 1)):
            with self.subTest(size=size, aliases=aliases):
                files = ShellFiles(size=size, aliases=aliases)
                with hold_verified_system_powershell(files, str(_SYSTEM32), trust=files) as confirm:
                    confirm()
                self.assertEqual(files.handles, {})

    def test_rejects_replacement_before_admission(self):
        files = ShellFiles(size=512000, aliases=2)
        with self.assertRaisesRegex(RecordError, ERROR):
            with hold_verified_system_powershell(files, str(_SYSTEM32), trust=files) as confirm:
                files.mapped_id = 2
                confirm()
        self.assertEqual(files.handles, {})

    def test_rejects_bad_catalog_wrong_location_and_mutable_acl(self):
        files = ShellFiles(size=512000, aliases=2, official=False)
        for name in (_SYSTEM32, PureWindowsPath('C:/Users/fixture/powershell.exe')):
            with self.assertRaisesRegex(RecordError, ERROR):
                with hold_verified_system_powershell(files, str(name), trust=files):
                    self.fail('unverified image ran')
        with self.assertRaisesRegex(RecordError, ERROR):
            _validate_acl('S-1-5-18', [(0, 0, 0x100, 'S-1-5-18')], system_image=True)
        with self.assertRaisesRegex(RecordError, ERROR):
            _validate_acl(_TRUSTED_INSTALLER, [(0, 0, 0x100, 'S-1-5-32-545')], system_image=True)


class NativeWindowsProtectionTests(unittest.TestCase):
    def test_build_floor_does_not_pin_the_feature_update(self):
        for build in (26300, 26301, 27000):
            with patch.object(windows_architecture.sys, 'platform', 'win32'), \
                    patch.object(windows_architecture.sys, 'getwindowsversion',
                                 return_value=SimpleNamespace(build=build), create=True):
                windows_architecture.require_windows_protection_build()
        with patch.object(windows_architecture.sys, 'platform', 'win32'), \
                patch.object(windows_architecture.sys, 'getwindowsversion',
                             return_value=SimpleNamespace(build=26200), create=True):
            with self.assertRaisesRegex(RecordError, 'scoped-git-windows-build-unqualified'):
                windows_architecture.require_windows_protection_build()

    def test_mxc_probes_only_the_held_image_and_checks_reported_capabilities(self):
        path = 'x/wxc-exec.exe'
        valid = dict(tier='base-container', needsDaclAugmentation=False,
                     probes=dict(baseContainerApiPresent=True, baseContainerSupportsDenyPaths=True))
        for report, code, stderr in (
            (valid, 0, b''),
            (dict(valid, tier='appcontainer-dacl'), 0, b''),
            (dict(valid, needsDaclAugmentation=True), 0, b''),
            (dict(valid, probes=dict(baseContainerApiPresent=True)), 0, b''),
            (dict(valid, probes=dict(baseContainerApiPresent=1, baseContainerSupportsDenyPaths=True)), 0, b''),
            (valid, 1, b''),
            (valid, 0, b'error'),
        ):
            with self.subTest(report=report, code=code, stderr=stderr):
                runner = Mock(return_value=SimpleNamespace(code=code, stdout=json.dumps(report).encode(),
                                                           stderr=stderr))
                if report is valid and code == 0 and not stderr:
                    probe_process_container(path, {}, runner=runner)
                else:
                    with self.assertRaisesRegex(RecordError, 'scoped-git-mxc-capability-unproven'):
                        probe_process_container(path, {}, runner=runner)
                self.assertEqual(runner.call_args.args, ([path, '--probe'],))
