"""Re-read the exact approved pseudonym source and a proven result."""
from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from colvia.platforms.darwin_claude_installed import _FAILURE_CODES, _refusal_code
from colvia.presentation import failure, protected_interruption_message
from colvia.work_support import report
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



class MacEditContractTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name).resolve()
        self.path = root/'notes.md'
        self.files = PosixFiles()
        self.files.create(self.path, INITIAL)
        self.fixture = Fixture(root, self.path, lambda: self.files.read(self.path))
        self.host = HostTools(self.fixture.work, self.files, self.path, THREAD)
        self.host.begin_turn(THREAD, TURN)
        self.args = dict(IDS, markdown='Synthetic phrase. NEXT')

    def deliver(self):
        self.ready = self.host.invoke('prepare_copy', IDS)
        self.host.response_sent('prepare_copy', self.ready)
        self.initial = self.ready['before_sha256']

    def refused(self, code, args, tool='edit_copy'):
        before = self.path.read_bytes(), self.host.edited
        with self.assertRaises(RecordError) as caught:
            self.host.invoke(tool, args)
        self.assertEqual(caught.exception.code, 'scoped-git-pseudonym-'+code)
        self.assertEqual(_refusal_code(caught.exception), caught.exception.code)
        self.assertEqual(before, (self.path.read_bytes(), self.host.edited))

    def correctable(self, args):
        before = self.path.read_bytes(), self.host.edited
        reply = self.host.invoke('edit_copy', args)
        self.assertEqual(reply['status'], 'denied')
        self.assertTrue(self.host.retry_pending)
        self.assertEqual(before, (self.path.read_bytes(), self.host.edited))

    def test_declared_edit_keys_before_and_after_each_initial_edit(self):
        schema = next(t for t in self.host.tools() if t['name']=='edit_copy')['inputSchema']
        self.assertEqual(set(schema['required']), set(IDS) | {'markdown'})
        self.assertFalse(schema['additionalProperties'])
        self.assertEqual(schema['dependentRequired'], {'old_text': ['before_sha256']})
        optional = set(schema['properties']) - set(schema['required'])
        self.assertEqual(optional, {'old_text', 'before_sha256'})
        for previous in (None, 'whole', 'versioned', 'anchor'):
            for anchor in (False, True):
                for versioned in (False, True):
                    with self.subTest(previous=previous, anchor=anchor, versioned=versioned):
                        case = type(self)()
                        self.addCleanup(case.doCleanups)
                        case.setUp()
                        case.deliver()
                        if previous:
                            first = dict(case.args)
                            if previous != 'whole':
                                first['before_sha256'] = case.initial
                            if previous == 'anchor':
                                first['old_text'] = INITIAL.decode()
                            case.host.invoke('edit_copy', first)
                        before = case.path.read_bytes()
                        args = dict(IDS, markdown='최종 문서')
                        if anchor:
                            args['old_text'] = before.decode()
                        if versioned:
                            args['before_sha256'] = digest(before)
                        if anchor and not versioned:
                            case.refused('missing-version', args)
                        elif previous and not anchor:
                            case.refused('overwrite', args)
                        else:
                            receipt = case.host.invoke('edit_copy', json.loads(json.dumps(args)))
                            self.assertEqual(case.path.read_bytes(), args['markdown'].encode())
                            self.assertEqual(receipt['after_sha256'], digest(case.path.read_bytes()))

    def test_schema_and_edit_sequence(self):
        schema = next(t for t in self.host.tools() if t['name']=='edit_copy')['inputSchema']
        self.assertNotIn('before_sha256', schema['required'])
        self.assertIn('before_sha256', schema['properties'])
        self.refused('delivery', self.args)
        self.deliver()
        self.refused('result-early', dict(IDS, sha256=self.initial), READ_RESULT)
        self.refused('section', dict(IDS, part=self.ready['parts']+1), 'prepare_copy')
        self.refused('version', dict(self.args, before_sha256='0'*64))
        for invalid in ('', None, 'F'*64, True):
            self.refused('arguments', dict(self.args, before_sha256=invalid))
            self.refused('arguments', dict(IDS, part=invalid), 'prepare_copy')
            self.refused('arguments', dict(IDS, sha256=invalid), READ_RESULT)
        result = self.host.invoke('edit_copy', dict(self.args, before_sha256=self.initial))
        current = result['after_sha256']
        self.assertEqual(current, digest(self.path.read_bytes()))
        self.refused('overwrite', self.args)
        self.refused('overwrite', dict(self.args, before_sha256=current))
        self.refused('missing-version', dict(self.args, old_text='NEXT'))
        self.refused('version', dict(self.args, old_text='NEXT', before_sha256=self.initial))
        self.correctable(dict(self.args, old_text='absent', before_sha256=current))
        self.refused('result-version', dict(IDS, sha256=self.initial), READ_RESULT)
        self.refused('result-check', dict(IDS, sha256=current, part=2), READ_RESULT)
        receipt = self.host.invoke('edit_copy', dict(IDS, old_text='NEXT', before_sha256=current, markdown='Done'))
        page = self.host.invoke(READ_RESULT, dict(IDS, sha256=receipt['after_sha256']))
        self.assertEqual(page['markdown'], 'Synthetic phrase. Done')

    def test_same_checks_for_legacy_and_explicit_hash(self):
        self.deliver()
        for extra in ({}, {'before_sha256':self.initial}):
            base = dict(self.args, **extra)
            with self.subTest(has_hash=bool(extra)):
                self.refused('identity', dict(base, copy_id='other'))
                self.refused('arguments', dict(base, extra='bad'))
                self.refused('arguments', dict(base, markdown=chr(0xd800)))
                self.refused('arguments', dict(base, markdown=None))
                self.refused('arguments', dict(base, markdown=''))
                self.refused('unchanged', dict(base, markdown=INITIAL.decode()))
                self.correctable(dict(base, markdown='FORBIDDEN FIXTURE'))
                self.refused('edit-too-large', dict(base, markdown='가'*7000))
        result = self.host.invoke('edit_copy', dict(IDS, markdown='again again'))
        self.assertFalse(self.host.retry_pending)
        # Successful edits never replenish the turn's two correction opportunities.
        self.refused('anchor', dict(self.args, old_text='again', before_sha256=result['after_sha256']))

    def test_initial_anchor_and_empty_replacement(self):
        self.deliver()
        self.refused('anchor', dict(IDS, markdown='', old_text=INITIAL.decode(), before_sha256=self.initial))
        receipt = self.host.invoke('edit_copy', dict(self.args, old_text=INITIAL.decode(), before_sha256=self.initial))
        self.assertEqual(receipt['after_sha256'], digest(self.path.read_bytes()))

    def test_same_bytes_replacement_and_revocation(self):
        self.deliver()
        self.fixture.revoked = True
        with self.assertRaisesRegex(RecordError, 'fixture-approval-revoked'):
            self.host.invoke('edit_copy', self.args)
        self.fixture.revoked = False
        other = self.path.with_suffix('.new')
        self.files.create(other, INITIAL)
        other.replace(self.path)
        self.refused('target', dict(self.args, before_sha256=self.initial))

    def test_failure_guidance_and_private_draft(self):
        codes = {c for c in _FAILURE_CODES if c.startswith('scoped-git-pseudonym-')}
        self.assertIn('scoped-git-pseudonym-version', codes)
        self.assertEqual(_refusal_code(RecordError('scoped-git-pseudonym-private-string')),
                         'scoped-git-claude-runtime-refused')
        for language in ('ko', 'en'):
            with patch('colvia.ui_language.language_status', return_value={'language':language}):
                row = dict(work='private-work', stage='edit', work_state='abandoned', execution_status='closed',
                           action='start', project_application='not-applied', work_copy='unknown', new_review='none',
                           first_failure_step='claude-turn', next_action='start-new-work',
                           pseudonym=dict(masking='confirmed', copy='delivered', local_restoration='unknown', v4_review='none'))
                for code in codes:
                    row.update(first_failure=code, detail='FORBIDDEN FIXTURE', path='/private/secret.md', sha='d'*64)
                    output = report(dict(state='abandoned', interruption=row), mode='protected', channel='bug', language=language)
                    self.assertEqual(output['diagnosis']['first_failure'], code)
                    for secret in ('FORBIDDEN FIXTURE', '/private/secret.md', 'd'*64):
                        self.assertNotIn(secret, str(output))
                    text = protected_interruption_message(row)
                    self.assertNotIn('work report-draft', text)
                    self.assertIn(code, text)
                    if code.endswith('copy-unproven'):
                        self.assertIn('전달한 뒤' if language=='ko' else 'after the copy was delivered', text)
                    else:
                        self.assertIn(failure(code).splitlines()[0].split('. ')[0], text)
                row['first_failure'] = 'scoped-git-pseudonym-copy-unproven'
                row['pseudonym']['copy'] = 'not-delivered'
                self.assertIn('전달하지 못' if language=='ko' else 'not delivered', protected_interruption_message(row))
                row['pseudonym']['copy'] = 'unknown'
                for status in (row['pseudonym'], 'legacy', {'copy':'unknown'}):
                    row['pseudonym'] = status
                    neutral = protected_interruption_message(row)
                    self.assertNotIn('열어' if language=='ko' else 'open the local', neutral)
                    self.assertNotIn('전달한 뒤' if language=='ko' else 'after the copy was delivered', neutral)



class PseudonymInterruptionMessageTests(unittest.TestCase):
    def test_changed_preview_separates_the_attempt_from_existing_copy_status(self):
        stopped = dict(title='가명 사본 Work', work='fixture', action='start', stage='start',
                       work_state='approval', execution_status='not-launched', project_application='not-applied',
                       new_review='none', work_copy='not-edited', next_action='check-work-status',
                       first_failure='scoped-git-pseudonym-preview-changed',
                       pseudonym=dict(masking='unknown', copy='unknown', local_restoration='unknown', v4_review='none'))
        cases = (
            ('ko', '가명 사본 Work', '전송하지 않았습니다.', '기존 기록의 사본 상태', '가명 사본 전달 · 확인 필요'),
            ('en', 'Pseudonym copy Work', 'Nothing was sent.', 'Copy status from existing records',
             'Pseudonym copy delivery · Unconfirmed'),
        )
        for language, title, refused, saved, delivery in cases:
            with self.subTest(language=language), patch(
                    'colvia.ui_language.language_status', return_value={'language': language}):
                before = canonical_bytes(stopped)
                text = protected_interruption_message(stopped)
                self.assertEqual(text.splitlines()[0], title)
                self.assertIn(refused, text)
                self.assertIn(saved, text)
                self.assertIn(delivery, text)
                self.assertLess(text.index(refused), text.index(saved))
                self.assertLess(text.index(saved), text.index(delivery))
                self.assertEqual(canonical_bytes(stopped), before)
                for change in (dict(execution_status='unknown'), dict(action='submit'), dict(stage='edit'),
                               dict(first_failure='scoped-git-pseudonym-copy-unproven')):
                    with self.subTest(change=change):
                        other = protected_interruption_message(dict(stopped, **change))
                        self.assertNotIn(saved, other)
                        self.assertIn(delivery, other)
                custom = protected_interruption_message(dict(stopped, title='User-authored title'))
                self.assertEqual(custom.splitlines()[0], 'User-authored title')
                without_copy = dict(stopped)
                without_copy.pop('pseudonym')
                self.assertEqual(protected_interruption_message(without_copy).splitlines()[0], stopped['title'])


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
            response, = (row for row in wire if row['id'] == ident+'-request')
            item = notification(tool,ident,args,done=True,result=response['result']['contentItems'])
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
        overlap = dict(IDS,sha256=digest(RESULT.encode()))
        start(READ_RESULT,'unfinished-write',overlap)
        call(READ_RESULT,'unfinished-write',overlap)
        self.assertFalse(wire[-1]['result']['success'])
        items = wire[-1]['result']['contentItems']
        refusal = json.loads(items[0]['text'])
        self.assertEqual(refusal['reason'],'edit_pending')
        self.assertNotIn('markdown',refusal)
        end(EDIT_TOOL,'write',edit_args)
        done = notification(READ_RESULT,'unfinished-write',overlap,done=True,result=items)
        calls.notification('item/completed',dict(done,namespace='colvia',status='failed',success=False))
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
        self.assertEqual(len(wire),4)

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

