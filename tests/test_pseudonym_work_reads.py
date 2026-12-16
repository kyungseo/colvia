"""Re-read the exact approved pseudonym source and a proven result."""
from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from colvia.codec import RecordError, canonical_bytes
from colvia.platforms.darwin_claude_pptx import HOST_TOOLS
from colvia.platforms.darwin_claude_pptx_backend import HostTools
from colvia.platforms.darwin_claude_sdk_tools import ClaudeToolChannel
from colvia.platforms.darwin_scoped_git import _claude_settings
from colvia.platforms.windows_codex_edit_calls import FileEditCalls
from colvia.platforms.windows_codex_file_editor import EDIT_TOOL
from colvia.platforms.windows_codex_pseudonym_calls import PseudonymCalls
from colvia.platforms.windows_pseudonym_work import PseudonymWork, READ_RESULT
from colvia.pseudonym_intake import LOCATOR, SOURCE_CHANGED
from colvia.storage.files import PosixFiles

from test_windows_codex_arm64_file_worker import (
    FixtureEditor, THREAD, TURN, digest, notification, request,
)

PROJECT = 'synthetic-project'
IDS = {'project_id':PROJECT,'document_id':'synthetic-document','copy_id':'synthetic-copy'}
INITIAL = b'Unapproved prior result that the tool must not disclose.'
SHORT = '# Approved fixture\nPublic requirement.\n'
LONG = ''.join(f'## 원본 {index}쪽\n' + '가명 시험 요구사항과 검증.\n'*190
               for index in range(1,23)) + 'Final requirement: verify retained sections.\n'
RESULT = '# Verified proposal\n' + '확인된 합성 결과.\n'*540 + 'Review marker'


class Fixture:
    def __init__(self, root, target, read, *, source=LONG):
        self.files = PosixFiles()
        self.document = root/'original.md'
        self.document.write_bytes(b'Synthetic original cannot leave the host.')
        self.authority = root/'authority'
        self.project = root/'project'
        self.files.create_directory(self.authority)
        self.files.create_directory(self.project)
        locator = canonical_bytes(str(self.document))
        self.registration = SimpleNamespace(sha256='f'*64)
        names = canonical_bytes({'Vendor A':'Private fixture name'})
        self.grant = dict(IDS,result_id='synthetic-result',work='fixture',target=target.name,
                          registration_sha256=self.registration.sha256,source_type='.md',
                          source_sha256=digest(self.document.read_bytes()),names_sha256=digest(names),
                          source_locator_sha256=digest(locator))
        raw = canonical_bytes(self.grant)
        commitment = digest(raw)
        self.files.create_directory(self.authority/'pseudonym-work')
        grant_root = self.authority/'pseudonym-work'/commitment
        self.files.create_directory(grant_root)
        self.files.create(grant_root/'grant.json',raw)
        self.files.create(grant_root/LOCATOR,locator)
        self.revoked = False
        self.driver = SimpleNamespace(prepare=Mock(return_value=source),ready=Mock(return_value=True),
                                      safe_for_agent=lambda _:True,
                                      safe_for_result=lambda text:'FORBIDDEN FIXTURE' not in text)
        service = SimpleNamespace(authority=SimpleNamespace(root=self.authority,files=self.files),
                                  current_binding=lambda:(self.registration,SimpleNamespace(
                                      root=SimpleNamespace(path=self.project))))
        plan = SimpleNamespace(payload={'pseudonym_grant':commitment,'work':'fixture',
                                        'preimages':{target.name:{}}})
        self.work = PseudonymWork(service,plan,self.checkpoint,read,self.driver,digest(INITIAL))

    def checkpoint(self):
        if self.revoked:
            raise RecordError('fixture-approval-revoked')


class PseudonymReadTests(unittest.TestCase):
    def workspace(self):
        if os.name != 'posix':
            self.skipTest('Host fixture uses the POSIX file adapter')
        fixture = TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        return Path(fixture.name).resolve()

    def test_long_copy_reopens_first_last_and_middle_without_regenerating(self):
        root = self.workspace()
        f = Fixture(root,root/'notes.md',lambda: INITIAL)
        first = f.work.copy_response(THREAD,TURN)
        f.work.delivered_to(THREAD,TURN)
        count = first['parts']
        self.assertGreater(count,16)
        for _ in range(4):
            chunks = [f.work.copy_response(THREAD,TURN,n) for n in range(count,0,-1)]
            self.assertEqual(''.join(chunk['markdown'] for chunk in reversed(chunks)),LONG)
        self.assertEqual(f.work.copy_response(THREAD,TURN)['markdown'],first['markdown'])
        f.driver.prepare.assert_called_once()
        with self.assertRaises(RecordError):
            f.work.copy_response('foreign-thread',TURN)
        f.revoked=True
        with self.assertRaisesRegex(RecordError,'fixture-approval-revoked'):
            f.work.copy_response(THREAD,TURN)

    def test_copy_refuses_same_content_replacement_and_new_pending_read(self):
        root = self.workspace()
        f = Fixture(root,root/'notes.md',lambda: INITIAL,source=SHORT)
        with self.assertRaises(RecordError):
            f.work.copy_response(THREAD,TURN,2)
        f.driver.prepare.assert_not_called()
        f.driver.prepare.return_value = None
        self.assertEqual(f.work.copy_response(THREAD,TURN),{'status':'pending_review'})
        f.driver.prepare.return_value = SHORT
        f.work.copy_response(THREAD,TURN,1)
        f.work.delivered_to(THREAD,TURN)
        self.assertEqual(f.work.copy_response(THREAD,TURN,1)['markdown'],SHORT)
        replacement=root/'replacement.md'
        replacement.write_bytes(f.document.read_bytes())
        os.replace(replacement,f.document)
        with self.assertRaisesRegex(RecordError,SOURCE_CHANGED):
            f.work.copy_response(THREAD,TURN,1)

    def test_windows_rejects_unfinished_edit_stale_digest_bad_id_and_replay(self):
        wire = []
        channel = SimpleNamespace(thread_id=THREAD,work_turn_id=TURN,_send=wire.append)
        editor = FixtureEditor(channel,r'C:\Work\editing\notes.md')
        editor.launch = replace(editor.launch,pseudonym=True)
        editor.current = INITIAL
        target, = editor.launch.writes
        f = Fixture(self.workspace(),target,lambda:editor.read(target),source=SHORT)
        edits = FileEditCalls(channel,THREAD,target,editor.read,editor,pseudonym_work=f.work,
                              arm64=True,namespace='colvia')
        calls = PseudonymCalls(channel,THREAD,f.work,edits)

        def start(tool, ident, args):
            calls.notification('item/started',dict(notification(tool,ident,args),namespace='colvia'))

        def call(tool, ident, args, request_id=None):
            frame = request(tool,ident,args)
            if request_id is not None:
                frame['id'] = request_id
            frame['params']['namespace'] = 'colvia'
            calls.request(frame,TURN)

        def end(tool, ident, args):
            item = notification(tool,ident,args,done=True,result=wire[-1]['result']['contentItems'])
            calls.notification('item/completed',dict(item,namespace='colvia'))

        start('prepare_copy','prepare',IDS)
        call('prepare_copy','prepare',IDS)
        end('prepare_copy','prepare',IDS)
        with self.assertRaises(RecordError):
            start(READ_RESULT,'prepare',dict(IDS,sha256=digest(INITIAL)))
        with self.assertRaises(RecordError):
            start(READ_RESULT,'other-id',dict(IDS,copy_id='different-copy',sha256=digest(INITIAL)))
        edit_args={'file_id':'approved-file','before_sha256':digest(INITIAL),'new_text':RESULT}
        start(EDIT_TOOL,'write',edit_args)
        call(EDIT_TOOL,'write',edit_args)
        with self.assertRaises(RecordError):
            start(READ_RESULT,'unfinished-write',dict(IDS,sha256=digest(RESULT.encode())))
        end(EDIT_TOOL,'write',edit_args)
        with self.assertRaises(RecordError):
            start(EDIT_TOOL,'write',edit_args)
        args=dict(IDS,sha256=digest(RESULT.encode()))
        start(READ_RESULT,'read',args)
        for mismatch in (dict(args,sha256=digest(INITIAL)),dict(args,part=2)):
            with self.assertRaises(RecordError):
                call(READ_RESULT,'read',mismatch)
        with self.assertRaises(RecordError):
            call(READ_RESULT,'read',args,'write-request')
        call(READ_RESULT,'read',args)
        value=json.loads(wire[-1]['result']['contentItems'][0]['text'])
        self.assertIn('확인된 합성 결과',value['markdown'])
        self.assertNotIn(INITIAL.decode(),value['markdown'])
        end(READ_RESULT,'read',args)
        editor.current = b'an altered result'
        start(READ_RESULT,'tampered',args)
        with self.assertRaises(RecordError):
            call(READ_RESULT,'tampered',args)
        self.assertEqual(len(wire),3)

    @unittest.skipUnless(os.name=='posix','Mac host fixture uses the POSIX file adapter')
    def test_mac_host_result_requires_completed_edit_latest_hash_and_same_file(self):
        root=self.workspace()
        target = root/'notes.md'
        files=PosixFiles()
        files.create(target,INITIAL)
        f=Fixture(root,target,lambda:files.read(target),source=SHORT)
        host=HostTools(f.work,files,target,THREAD)
        host.begin_turn(THREAD,TURN)
        first=host.invoke('prepare_copy',IDS)
        host.response_sent('prepare_copy',first)
        self.assertEqual(host.invoke('prepare_copy',dict(IDS,part=1))['markdown'],SHORT)
        with self.assertRaises(RecordError):
            host.invoke(READ_RESULT,dict(IDS,sha256=digest(INITIAL)))
        first_edit=host.invoke('edit_copy',dict(IDS,markdown=RESULT))
        old=first_edit['after_sha256']
        page=host.invoke(READ_RESULT,dict(IDS,sha256=old))
        self.assertGreater(page['parts'],1)
        for _ in range(3):
            result = ''.join(host.invoke(READ_RESULT,dict(IDS,sha256=old,part=n))['markdown']
                             for n in range(1,page['parts']+1))
            self.assertEqual(result,RESULT)
            self.assertEqual(host.invoke('prepare_copy',IDS)['markdown'],SHORT)
        second=host.invoke('edit_copy',dict(IDS,old_text='Review marker',markdown='Completed',before_sha256=old))
        latest=second['after_sha256']
        with self.assertRaises(RecordError):
            host.invoke(READ_RESULT,dict(IDS,sha256=old,part=2))
        self.assertEqual(f.work.finish(latest)['edit_sha256'],latest)
        page=host.invoke(READ_RESULT,dict(IDS,sha256=latest))
        self.assertIn('Completed',host.invoke(READ_RESULT,dict(IDS,sha256=latest,part=page['parts']))['markdown'])
        f.driver.safe_for_result=lambda text:False
        with self.assertRaises(RecordError):
            host.invoke(READ_RESULT,dict(IDS,sha256=latest))
        f.driver.safe_for_result=lambda text:True
        substitute=root/'another.md'
        files.create(substitute,files.read(target))
        os.replace(substitute,target)
        with self.assertRaises(RecordError):
            host.invoke(READ_RESULT,dict(IDS,sha256=latest))

    def test_mac_host_read_budget_uses_turn_protection_and_rejects_request_replay(self):
        def rpc(number):
            return {'type':'control_request','request_id':f'request-{number}',
                    'request':{'subtype':'mcp_message','server_name':'colvia','message':{
                        'jsonrpc':'2.0','method':'tools/call','id':number,
                        'params':{'name':'prepare_copy','arguments':IDS}}}}

        frames=iter([*(rpc(n) for n in range(300)),{'type':'end'},rpc(299)])
        wire=SimpleNamespace(lines=None,deadline=20,read=lambda _:next(frames),
                             write_tool_response=Mock(),record_progress=Mock())
        handler=SimpleNamespace(invoke=Mock(return_value={'status':'section'}),tools=lambda:[],
                                response_sent=Mock())
        channel=ClaudeToolChannel(wire,handler)
        self.assertEqual(channel.read(20),{'type':'end'})
        self.assertEqual(wire.write_tool_response.call_count,300)
        self.assertEqual(wire.record_progress.call_count,300)
        with self.assertRaises(RecordError):
            channel.read(20)
        self.assertEqual(handler.invoke.call_count,300)

    def test_mac_settings_route_result_reads_through_host_tool(self):
        self.assertIn('mcp__colvia__read_result',HOST_TOOLS)
        path=Path('/Users/synthetic/Protected/notes.md')
        scratch=Path('/Users/synthetic/Scratch')
        settings=_claude_settings((path,),(),scratch,HOST_TOOLS,('/Users',str(path.parent)),(scratch,))
        permissions=settings['permissions']
        self.assertEqual([rule for rule in permissions['allow'] if rule.startswith('Read(')],
                         ['Read(//Users/synthetic/Scratch/.colvia-read-approved.txt)'])
        self.assertIn('Read(//Users/synthetic/Protected/notes.md)',permissions['deny'])
        self.assertIn(str(path.parent),settings['sandbox']['filesystem']['denyRead'])
        self.assertNotIn(str(path.parent),settings['sandbox']['filesystem']['allowRead'])

