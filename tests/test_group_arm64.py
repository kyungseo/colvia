from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
import ctypes
from hashlib import sha256

from colvia.codec import RecordError, canonical_bytes
from colvia import group_records as records
from colvia.group_windows_runner import ARM64_GROUP_FEATURE, HARNESS, MXC_RUNNER, MXC_SHA256, ManagedFileCheck, group_runner
from colvia.platforms import windows_architecture as arch
from colvia.release_protected_tools import BUNDLED_NODE_PATH
from colvia.platforms.windows_group_workers import open_workers


class WindowsArm64GroupTests(TestCase):
    def test_host_and_process_machines_must_match(self):
        kernel=Mock()
        host=0xAA64
        def wow64(_handle,guest,native):
            ctypes.cast(guest,ctypes.POINTER(ctypes.c_uint16)).contents.value=0
            ctypes.cast(native,ctypes.POINTER(ctypes.c_uint16)).contents.value=host
            return True
        kernel.IsWow64Process2.side_effect=wow64
        kernel.GetCurrentProcess.return_value=-1
        for process,expected in ((0xAA64,'arm64'),(0x8664,None),(0xA641,None),(0,None)):
            def machine(_handle,kind,out,amount):
                self.assertEqual((kind,amount),(9,8))
                ctypes.cast(out,ctypes.POINTER(arch._ProcessMachine)).contents.machine=process
                return True
            kernel.GetProcessInformation.side_effect=machine
            with patch.object(arch.sys,'platform','win32'),patch.object(arch.C,'WinDLL',return_value=kernel,create=True):
                self.assertEqual(arch.native_group_process(42),expected)
        host=0x8664
        with patch.object(arch.sys,'platform','win32'),patch.object(arch.C,'WinDLL',return_value=kernel,create=True):
            process=0x8664
            self.assertEqual(arch.native_group_process(), 'x64')
            kernel.GetProcessInformation.side_effect=None
            kernel.GetProcessInformation.return_value=0
            self.assertIsNone(arch.native_group_process())

    def test_signed_package_requires_native_architecture_and_exact_runner(self):
        arunner, ahash = group_runner('arm64')
        root=Path('/installation')
        cases=(
            ('arm64','arm64',arunner,ahash,[ARM64_GROUP_FEATURE],False,True),
            ('arm64','arm64',arunner,ahash,[],False,False),
            ('arm64','arm64',arunner,ahash,[ARM64_GROUP_FEATURE],True,False),
            ('arm64','arm64',arunner,ahash,[ARM64_GROUP_FEATURE],'extra-native',False),
            ('arm64','arm64',arunner,ahash,[ARM64_GROUP_FEATURE],'missing-node',False),
            ('arm64','arm64',arunner,MXC_SHA256,[ARM64_GROUP_FEATURE],False,False),
            ('arm64','x64',MXC_RUNNER,MXC_SHA256,[],False,False),
            ('x64','x64',MXC_RUNNER,MXC_SHA256,[],False,True),
        )
        for current,package,runner,digest,features,extra,expected in cases:
            files=[{'path':runner,'sha256':digest},{'path':HARNESS,'sha256':'a'*64}]
            if package == 'arm64' and extra != 'missing-node':
                files.append({'path':BUNDLED_NODE_PATH,'sha256':'b'*64})
            if extra is True:
                files.append({'path':MXC_RUNNER,'sha256':MXC_SHA256})
            if extra == 'extra-native':
                files.append({'path':'native/protected-tools/new.dll','sha256':'c'*64})
            raw=canonical_bytes(dict(os='windows',architecture=package,inventory=files,
                                     python='runtime/python.exe',features=features))
            verified=SimpleNamespace(slot='current',python=root/'slots/current/runtime/python.exe',
                                     manifest_sha256=sha256(raw).hexdigest())
            entry=SimpleNamespace(lease=SimpleNamespace(verified=verified),
                home=SimpleNamespace(slots=SimpleNamespace(root=root),files=SimpleNamespace(read=lambda *_:raw)))
            with patch('colvia.group_windows_runner.require_group_architecture',return_value=current):
                self.assertEqual(ManagedFileCheck(entry).available(),expected)

    def test_architecture_is_part_of_capability_and_a_group_plan_gate(self):
        for version, platform in ((records.WINDOWS_GROUP_VERSION,'windows-x64'),
                                  (records.WINDOWS_ARM64_GROUP_VERSION,'windows-arm64')):
            plan=SimpleNamespace(ref=SimpleNamespace(version=version),payload={'platform':platform})
            with patch.object(arch,'require_group_architecture',return_value=platform[8:]) as guarded:
                self.assertEqual(records.require_plan_host(plan),platform[8:])
            guarded.assert_called_once_with(platform[8:])
        plan.payload['platform']='windows-x64'
        with self.assertRaisesRegex(RecordError,'group-platform-unqualified'):
            records.require_plan_host(plan)

    def test_arm64_codex_workers_bind_the_installed_lease_and_group_checker(self):
        entry=Mock()
        entry.home.os_name,entry.home.architecture='windows','arm64'
        entry.home.root=Path('/management')
        with (patch('colvia.platforms.windows_group_workers.native_required',return_value='arm64'),
              patch('colvia.group_windows_runner.ManagedFileCheck.available',return_value=False) as checker,
              patch('colvia.protected_tools.ProtectedTools') as tools,
              patch('colvia.managed_scoped_git.qualified_profile') as profile):
            with self.assertRaisesRegex(RecordError,'group-windows-arm64-unavailable'):
                with open_workers(entry,{'codex'}):
                    self.fail('unproven checker')
            tools.assert_not_called()
            checker.return_value=True
            @contextmanager
            def lease(**_):
                yield {'path':'native-arm64'},(10,'b'*64)
            tools.return_value.hold_installed_codex.side_effect=lease
            with open_workers(entry,{'codex'}) as workers:
                self.assertEqual(workers.architecture,'arm64')
            profile.assert_called_once_with(('windows','arm64','codex'))
