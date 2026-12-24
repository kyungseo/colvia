"""Synthetic metadata, failure dispatch, and official WinGet discovery boundaries."""

from contextlib import contextmanager, nullcontext, redirect_stdout
from dataclasses import replace
from io import BytesIO, StringIO
import json
import os
from pathlib import PureWindowsPath
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from colvia import cli
from colvia.codec import RecordError
from colvia.platforms import windows_observation, windows_protected_tool_sources as sources
from colvia.platforms.windows_directory import _HEADER, listing_stamps
from colvia.release_protected_tools import SUPPLIES, WINDOWS_CLAUDE_SIGNER
from colvia.storage import windows
import test_foundation_windows_observation as observation_cases


_FLAGS = (0x1000, 0x40000, 0x400000)


class DirectoryBuffer(SimpleNamespace):
    def __len__(self):
        return 32


class WindowsContentMetadataTests(unittest.TestCase):
    def test_file_and_directory_metadata_refuse_nonlocal_data(self):
        api = object.__new__(windows.API)
        api.Tag = api.Id = api.Standard = api.Basic = SimpleNamespace
        api.GetVolumeInformationByHandleW = lambda *args: setattr(args[6], 'value', 'NTFS') or 1
        api.GetDriveTypeW = lambda _: 3
        api.check_final_path = Mock()
        c = SimpleNamespace(create_unicode_buffer=lambda size: DirectoryBuffer(value=''),
                            byref=lambda item: item, sizeof=lambda _: 16)
        for directory in (False, True):
            for flag in (0, *_FLAGS):
                attrs = flag | (0x10 if directory else 0x20)
                fields = {9: dict(attributes=attrs, tag=0),
                          18: dict(volume=1, identifier=bytes(16)),
                          1: dict(directory=directory, deleted=False, links=1, size=1),
                          0: dict(attributes=attrs, creation=1, write=1, change=1)}

                def metadata(_, kind, item, size):
                    item.__dict__.update(fields[kind])
                    return 1

                api.GetFileInformationByHandleEx = metadata
                with self.subTest(directory=directory, flag=flag), patch.object(windows,'C',c):
                    # 0x40000 alone on a handle can be an extended attribute.
                    if flag in (0, 0x40000):
                        self.assertEqual(api.state(1,r'C:\synthetic\entry')['directory'],directory)
                    else:
                        api.check_final_path.reset_mock()
                        with self.assertRaisesRegex(RecordError, windows.WINDOWS_SYNC_PLACEHOLDER):
                            api.state(1,r'C:\synthetic\entry')
                        api.check_final_path.assert_not_called()

    def test_bulk_enumeration_refuses_without_fallback_for_every_flag(self):
        name = 'fixture'.encode('utf-16-le')
        for mode in (0x10, 0x20):
            for flag in _FLAGS:
                raw = _HEADER.pack(0,0,1,0,1,1,1,1,mode|flag,len(name),0,0,b'\1'*16)+name
                with self.subTest(mode=mode, flag=flag), self.assertRaisesRegex(
                        RecordError, windows.WINDOWS_SYNC_PLACEHOLDER):
                    list(listing_stamps(raw, '', '1'))

    def test_name_enumeration_refuses_before_open_but_checks_only_selected_child(self):
        port = windows_observation.Observer(files=SimpleNamespace(api=object()))
        normal = SimpleNamespace(name='normal', stat=Mock(return_value=SimpleNamespace(st_file_attributes=0x20)))
        for flag in _FLAGS:
            for mode in (0x10, 0x20):
                flagged = SimpleNamespace(name='flagged',
                    stat=Mock(return_value=SimpleNamespace(st_file_attributes=mode|flag)))
                with (
                    self.subTest(flag=flag, mode=mode),
                    patch.object(windows_observation,'sys',SimpleNamespace(platform='win32')),
                    patch.object(windows_observation.os,'scandir', side_effect=lambda _: nullcontext([normal,flagged])),
                ):
                    with self.assertRaisesRegex(RecordError, windows.WINDOWS_SYNC_PLACEHOLDER):
                        port.names('fixture',2)
                    flagged.stat.assert_called_once_with(follow_symlinks=False)
                    flagged.stat.reset_mock()
                    self.assertEqual(port.names('fixture',2,selected='normal'),['flagged','normal'])
                    flagged.stat.assert_not_called()
                    with self.assertRaisesRegex(RecordError, windows.WINDOWS_SYNC_PLACEHOLDER):
                        port.names('fixture',2,selected='flagged')

    def test_nonlocal_error_does_not_enter_ordinary_recheck_fallback(self):
        port = windows_observation.Observer(files=SimpleNamespace(api=object()))
        with patch('colvia.platforms.windows_observation.directory_stamps',
                   side_effect=RecordError(windows.WINDOWS_SYNC_PLACEHOLDER)):
            with self.assertRaisesRegex(RecordError, windows.WINDOWS_SYNC_PLACEHOLDER):
                port._directory_stamps('fixture','',{'identity':('1','a',1)},2,None,listing_handle=1)


class WindowsContentTraversalTests(unittest.TestCase):
    def setUp(self):
        self.native_fixture = observation_cases.DirectoryComparisonTests()
        self.native_fixture.setUp()
        self.addCleanup(self.native_fixture.tearDown)
        self.addCleanup(self.native_fixture.doCleanups)

    def test_cache_hit_and_excluded_content_are_refused_before_open(self):
        case = self.native_fixture
        original = case.port._directory_stamps
        file = case.root/'report.md'
        for flag in _FLAGS:
            base = case.hint()
            stamps = dict(base.stamps)
            stamps['report.md'] = replace(stamps['report.md'],attributes=0x20|flag)
            cached = replace(base,stamps=stamps)
            def listing(*args, **kwargs):
                data = original(*args, **kwargs)
                data['report.md'] = replace(data['report.md'],attributes=0x20|flag)
                return data
            for included in (True, False):
                with (self.subTest(flag=flag,included=included),
                      patch.object(case.port,'_directory_stamps',side_effect=listing),
                      patch.object(case.port,'regular',side_effect=AssertionError('body read'))):
                    case.api.opened_paths.clear()
                    with self.assertRaisesRegex(RecordError, windows.WINDOWS_SYNC_PLACEHOLDER):
                        case.snapshot(plan_inventory=cached, admit=lambda path:included)
                    self.assertNotIn(file, case.api.opened_paths)


class WindowsLockGuidanceTests(unittest.TestCase):
    def test_write_dispatch_preserves_exit_error_and_single_attempt_for_5_32_33(self):
        entry = SimpleNamespace(workspace=lambda *a,**kw:(None,Mock(),None),lease=SimpleNamespace(hold=nullcontext))
        for language, busy in (('en','Another app is using'), ('ko','다른 프로그램이 파일을 사용 중입니다')):
            for number in (5,32,33):
                problem = PermissionError('synthetic Windows error')
                problem.winerror = number
                cli_args = ['--json','ordinary','submit','fixture','--summary','synthetic']
                with (self.subTest(number=number,language=language),
                      patch('colvia.ui_language.ui_language',return_value=language),
                      patch('colvia.presentation.ui_language',return_value=language),
                      patch.object(cli,'dispatch',side_effect=problem) as write,
                      redirect_stdout(StringIO()) as output):
                    self.assertEqual(cli.main(cli_args,entry=entry),2)
                    write.assert_called_once()
                    reply = json.loads(output.getvalue())
                    self.assertEqual(set(reply), {'error','message','interruption'})
                    self.assertEqual(reply['error'],'access-denied')
                    self.assertEqual(busy in reply['message'], number in (32,33))

    def test_buffered_permission_error_preserves_uncertainty_only_on_windows(self):
        entry = SimpleNamespace(workspace=lambda *a,**kw:(None,Mock(),None),lease=SimpleNamespace(hold=nullcontext))
        for platform in ('win32','darwin'):
            for lang, marker in (('en','another app'), ('ko','다른 앱')):
                with (self.subTest(language=lang, platform=platform),
                      patch.object(cli.sys, 'platform', platform),
                      patch('colvia.ui_language.ui_language',return_value=lang),
                      patch('colvia.presentation.ui_language',return_value=lang),
                      patch.object(cli,'dispatch',side_effect=PermissionError(13,'synthetic')) as dispatch,
                      redirect_stdout(StringIO()) as output):
                    self.assertEqual(cli.main(['--json','ordinary','submit','fixture','--summary','test'],entry=entry),2)
                    dispatch.assert_called_once()
                    reply = json.loads(output.getvalue())
                    self.assertEqual(reply['error'],'access-denied')
                    self.assertEqual(marker in reply['message'],platform=='win32')
                    self.assertNotIn(cli.failure('file-in-use'),reply['message'])

    def test_execution_and_delivery_guard_errors_prioritize_outcome_recovery(self):
        operations = (
            ('execution','start','document_execution'),
            ('execution','resolve','document_resolution'),
            ('delivery','run','run_document_delivery'),
            ('delivery','finish-execution','finish_document_delivery'),
        )
        ambiguous = PermissionError(13, 'synthetic buffered read')
        guard_errors = [RecordError(windows.WINDOWS_SYNC_PLACEHOLDER), ambiguous]
        for kind in (PermissionError,OSError):
            for number in (32,33):
                problem = kind('synthetic Windows error')
                problem.winerror = number
                guard_errors.append(problem)
        text = (
            ('en','The outcome is unconfirmed','Check the current status'),
            ('ko','처리 결과를 확인하지 못했습니다','현재 상태를 확인해 주세요'),
        )
        for language, outcome, recovery in text:
            for group, action, method in operations:
                args = [group,action,'fixture']
                if group == 'execution':
                    args.extend(['--receipt','r','--statement','s'])
                for problem in guard_errors:
                    write = Mock(side_effect=problem)
                    entry = SimpleNamespace(
                        workspace=lambda *a, **kw: (None,Mock(),None),
                        lease=SimpleNamespace(hold=nullcontext),
                        require_document_execution=Mock(),
                        **{method: write},
                    )
                    with (
                        patch.object(cli.sys, 'platform', 'win32'),
                        self.subTest(language=language, group=group, action=action,
                                     kind=type(problem).__name__, winerror=getattr(problem,'winerror',None)),
                        patch('colvia.ui_language.ui_language',return_value=language),
                        patch('colvia.presentation.ui_language',return_value=language),
                        patch('colvia.delivery.service.DeliveryService.read',
                              return_value=(None,SimpleNamespace(payload={'action':'execute'}))),
                        redirect_stdout(StringIO()) as output,
                    ):
                        self.assertEqual(cli.main(['--json', *args],entry=entry),2)
                        write.assert_called_once()
                        reply = json.loads(output.getvalue())
                        if isinstance(problem,RecordError):
                            code = problem.code
                        elif isinstance(problem,PermissionError):
                            code = 'access-denied'
                        else:
                            code = group+'-outcome-unknown'
                        self.assertEqual(reply['error'],code)
                        self.assertTrue(reply['message'].startswith(outcome),reply['message'])
                        self.assertIn(recovery,reply['message'])
                        if problem is ambiguous:
                            for word in (('another app','permissions') if language=='en' else ('다른 앱','권한')):
                                self.assertIn(word,reply['message'])
                            self.assertNotIn(cli.failure('file-in-use'),reply['message'])
                        else:
                            cause = code if isinstance(problem, RecordError) else 'file-in-use'
                            self.assertIn(cli.failure(cause),reply['message'])
                        self.assertEqual(reply['recovery_command'],group+' view fixture')
                        self.assertIn(reply['recovery_command'],reply['message'])

    def test_placeholder_guidance_points_to_separate_local_ntfs_copy(self):
        from colvia.presentation import failure

        for language,needle in (('en','unsynced folder on a local NTFS drive'),
                                ('ko','동기화되지 않은 로컬 NTFS 폴더')):
            with patch('colvia.ui_language.ui_language',return_value=language):
                self.assertIn(needle, failure(windows.WINDOWS_SYNC_PLACEHOLDER))


class WindowsWinGetClaudeTests(unittest.TestCase):
    def test_per_user_actual_image_uses_existing_authenticode_machine_and_version_checks(self):
        appdata=r'C:\fixture\Local'
        home=r'C:\fixture'
        winget=PureWindowsPath(appdata)/'Microsoft/WinGet'
        package=winget/'Packages/Anthropic.ClaudeCode_Microsoft.Winget.Source_8wekyb3d8bbwe'
        links=winget/'Links'
        existing=PureWindowsPath(home)/'.local/bin'
        env={'LOCALAPPDATA':appdata,'USERPROFILE':home,'PATH':str(links)}
        for arch, machine in (('x64',b'\x64\x86'),('arm64',b'\x64\xaa')):
            supply=SUPPLIES[('windows',arch,'claude-code',False)].packages[0]
            raw = b'MZ'+b'\0'*58+(64).to_bytes(4,'little')+b'PE\0\0'+machine+b'\0'*18
            modified = raw[:68]+b'\xff\xff'+raw[70:]
            for scenario in ('valid','wrong-machine','unsigned','old-version','reparse','hardlink'):
                with (
                    self.subTest(arch=arch,scenario=scenario),
                    patch.object(sources,'sys',SimpleNamespace(platform='win32')),
                    patch.object(sources,'Path',PureWindowsPath),
                    patch.dict(os.environ,env,clear=True),
                ):
                    self.assertNotIn(links,sources._candidate_roots(supply,arch))
                    opened=Mock()
                    signer=Mock()
                    bodies={}

                    @contextmanager
                    def open_image(path, *, read):
                        opened(path)
                        if path.parent not in (existing,package):
                            raise FileNotFoundError()
                        trial = path.parent == package
                        if trial and scenario=='reparse':
                            raise RecordError('windows-reparse-or-changing-file')
                        process = modified if trial and scenario=='wrong-machine' else raw
                        bodies[path] = process
                        yield path,dict(directory=False,links=2 if trial and scenario=='hardlink' else 1,size=len(process))

                    def signature(path, expected):
                        signer(path,expected)
                        if path.parent != package:
                            return '2.1.350'
                        if scenario=='unsigned':
                            raise RecordError('untrusted-image')
                        return '2.1.332' if scenario=='old-version' else '2.1.351.0'

                    observer = SimpleNamespace(opened=open_image,api=SimpleNamespace(check_final_path=Mock()))
                    files = SimpleNamespace(_stream_handle=lambda path:BytesIO(bodies[path]))
                    with patch.object(sources,'Observer',return_value=observer):
                        chosen,root=sources.find_claude(files,supply,arch,signature)
                    self.assertEqual(root,package if scenario=='valid' else existing)
                    self.assertEqual(chosen.version,'2.1.351' if scenario=='valid' else '2.1.350')
                    self.assertIn(unittest.mock.call(package/'claude.exe'),opened.call_args_list)
                    self.assertNotIn(unittest.mock.call(links/'claude.exe'),opened.call_args_list)
                    self.assertTrue(all(call.args[1]==WINDOWS_CLAUDE_SIGNER for call in signer.call_args_list))
