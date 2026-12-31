"""Read only the authorized prior pseudonym review through the owned Work tools."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from time import monotonic
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from colvia.codec import RecordError, canonical_bytes
from colvia.platforms.windows_codex_edit_calls import FileEditCalls
from colvia.platforms.windows_codex_file_editor import EDIT_TOOL
from colvia.platforms.windows_codex_first_work import WorkAuthorization, _turn_result, observation_digests
from colvia.platforms.windows_codex_native_observer import AppliedToolPolicy, NativeToolOutcome, _NativeTurn
from colvia.platforms.windows_codex_owned_check import ApprovedCheck, OwnedCheckCalls, TOOL
from colvia.platforms.windows_codex_pseudonym_calls import PseudonymCalls
from colvia.platforms.windows_codex_startup_channel import StartupChannel
from colvia.platforms.windows_pseudonym_work import PseudonymWork

import test_windows_codex_arm64_file_worker as fixture
import test_windows_codex_x64_pseudonym_runtime as x64

# Long synthetic Markdown with multibyte and JSON-escaped characters exercises
# the real multipart response encoding in the channel.
_PRIOR = ('# Prior edition\n\n' + ('기관 A · 〔가림〕 "검수" \\ 경로\n' * 370)).encode()
_CHANGED = b'# Additional title\n\n' + _PRIOR
_COPY = '# Approved source\n기관 A · 〔가림〕\n'
_THREAD, _TURN = fixture.THREAD, fixture.TURN


def digest(raw):
    return sha256(raw).hexdigest()


class WindowsPriorPseudonymReview(TestCase):
    def run_case(self, architecture, case):
        replies = []

        def send(_handle, raw):
            self.assertLessEqual(len(raw), 16384)
            check_replies = int(architecture=='x64')
            if ((case=='prepare-send-failed' and len(replies)==check_replies) or
                (case=='read-send-failed' and len(replies)==check_replies+1)):
                raise OSError('synthetic reply failure')
            replies.append(json.loads(raw))
            return len(raw)

        channel = StartupChannel(SimpleNamespace(write_pipe=send), None, 1, 2, 3, monotonic()+10)
        channel.thread_id = _THREAD
        channel.work_progress = {}
        editor = fixture.FixtureEditor(channel,x64.TARGET)
        editor.launch = (x64.launch_scope() if architecture=='x64'
                         else replace(editor.launch,pseudonym=True))
        editor.current = b'' if case=='empty-target' else _PRIOR
        initial = editor.current
        launch = editor.launch
        target, = launch.writes
        grant = dict(x64.GRANT_IDS, work='fixture', target=target.name, registration_sha256='a'*64,
                     result_id='result-fixture', source_sha256=digest(b'synthetic-source'),
                     names_sha256=digest(b'{}'))
        raw = canonical_bytes(grant)
        files = Mock()
        files.exists.return_value = False
        files.read.return_value = raw
        service = SimpleNamespace(authority=SimpleNamespace(root=Path('/fixture'), files=files),
                                  current_binding=lambda:(SimpleNamespace(sha256='a'*64),None))
        plan = SimpleNamespace(payload={'pseudonym_grant':digest(raw),'work':'fixture',
                                        'preimages':{target.name:{}}})
        driver = SimpleNamespace(prepare=lambda:_COPY, ready=lambda:True,
                                 safe_for_agent=lambda text:text==_COPY,
                                 safe_for_result=lambda text:text.encode() in (_PRIOR,_CHANGED))
        read_edit = Mock(side_effect=lambda:editor.current)
        work = PseudonymWork(service,plan,lambda:None,read_edit,driver,digest(initial))
        # The common owner approval tests establish whether this field may be set.
        # Here we consume precisely the resulting grant to exercise the Windows
        # callback. An initial hash by itself never authorizes reading prior bytes.
        no_prior = case in ('no-prior-approval','no-prior-missing-digest','no-prior-null-part',
                            'no-prior-wrong-part','empty-target')
        if not no_prior:
            work.previous_result_sha256 = digest(initial)
        edits = FileEditCalls(channel,_THREAD,target,editor.read,editor,arm64=architecture=='arm64',
                              pseudonym_work=work,namespace='colvia')
        calls = PseudonymCalls(channel,_THREAD,work,edits)
        if architecture=='x64':
            _,scope = observation_digests(launch)
            approval = WorkAuthorization(launch.digest(),launch.work_sha256,'3'*64,x64.MANIFEST)
            proof = SimpleNamespace(thread_id=_THREAD,scope_sha256=scope)
            watch = _NativeTurn(proof,approval,'4'*64,None,code_mode=True)
            child = replace(fixture.CHILD,pid=58)
            member = SimpleNamespace(identity=child,observed_command_sha256='e'*64,
                                     exit_code=lambda:0,observed_token=fixture.TOKEN)

            def native_check(_channel,dispatch):
                policy = AppliedToolPolicy(dispatch,child,'owned-shell','mxc',scope,'f'*64,'f'*64,'e'*64)
                outcome = NativeToolOutcome(dispatch,child,'2'*64,True)
                return policy,outcome,member

            check = ApprovedCheck('fixed-check',launch.work_sha256,x64.MANIFEST,'e'*64,'f'*64,native_check)
            calls = OwnedCheckCalls(channel,_THREAD,approval,'4'*64,check,calls,watch,namespace='colvia')

        sequence = 0
        last_admitted = 0
        target_reached = False
        ids = x64.GRANT_IDS

        def exchange(name, args, *, turn=_TURN, call_id=None, request_id=None):
            nonlocal sequence, last_admitted
            sequence += 1
            ident = call_id or 'rpc-'+str(sequence)
            last_admitted = len(replies)
            item = dict(fixture.notification(name,ident,args),namespace='colvia')
            yield fixture.notice('item/started',item=item)
            request = fixture.request(name,ident,args,turn=turn)
            if request_id is not None:
                request['id'] = request_id
            request['params'].update(namespace='colvia',supportedResultFormat='structuredContent')
            yield request
            self.assertEqual(replies[-1]['id'],request['id'])
            result = replies[-1]['result']['contentItems']
            done = dict(fixture.notification(name,ident,args,done=True,result=result),namespace='colvia')
            if replies[-1]['result']['success'] is False:
                self.assertIn(case, ('wrong-part','wrong-sha','pending-edit','stale-after-edit',
                                     'combined-corrections'))
                refusal = json.loads(result[0]['text'])
                self.assertEqual(refusal['status'], 'edit_rejected' if name==EDIT_TOOL else 'read_rejected')
                self.assertNotIn('markdown', refusal)
                done.update(status='failed',success=False)
            yield fixture.notice('item/completed',item=done)

        def result():
            return json.loads(replies[-1]['result']['contentItems'][0]['text'])

        def peer():
            nonlocal target_reached, last_admitted
            yield {'id':1,'result':{'turn':{'id':_TURN,'status':'inProgress'}}}
            yield fixture.notice('turn/started',turn={'id':_TURN,'status':'inProgress'})
            if architecture=='x64':
                yield from exchange(TOOL,{'check_id':'fixed-check'})
            old_request = dict(ids,sha256=digest(initial))
            if case=='before-delivery':
                target_reached = True
                yield from exchange('read_result',old_request)
                self.fail('read before delivery returned')
            if case=='pending-review':
                driver.prepare=lambda:None
                driver.ready=lambda:False
            if case=='prepare-send-failed':
                target_reached = True
            yield from exchange('prepare_copy',ids)
            ready = result()
            if case=='pending-review':
                self.assertEqual(ready,{'status':'pending_review'})
                target_reached = True
                yield from exchange('read_result',old_request)
                self.fail('read while review pending returned')
            self.assertEqual(ready['before_sha256'],digest(initial))
            self.assertEqual(ready['markdown'],_COPY)
            self.assertNotIn(_PRIOR.decode(),str(ready))
            if no_prior:
                self.assertNotIn('previous_result_sha256',ready)
                if case=='no-prior-missing-digest':
                    del old_request['sha256']
                elif case=='no-prior-null-part':
                    old_request['part'] = None
                elif case=='no-prior-wrong-part':
                    old_request['part'] = 999999
                target_reached = True
                yield from exchange('read_result',old_request)
                self.fail('read without prior approval returned')
            self.assertEqual(ready['previous_result_sha256'],digest(initial))
            request = dict(ids,sha256=ready['previous_result_sha256'])
            if case=='combined-corrections':
                yield from exchange('read_result',ids)
                self.assertIs(replies[-1]['result']['success'], False)
                self.assertEqual(result()['reason'], 'invalid_digest')
                self.assertEqual(result()['sha256'], request['sha256'])
                request = dict(ids,sha256=result()['sha256'])
            if case=='direct-read':
                target_reached = True
                yield from exchange('colvia_read_approved_file',{'file_id':'approved-file'})
                self.fail('unregistered direct read returned')
            if case=='direct-shell':
                target_reached = True
                last_admitted = len(replies)
                yield fixture.notice('item/started',item={'type':'commandExecution','id':'direct-read',
                    'command':'Get-Content synthetic.md','cwd':str(launch.edit),'status':'inProgress'})
                self.fail('unregistered shell returned')
            if case=='wrong-sha':
                request['sha256']='0'*64
            elif case=='other-copy':
                request['copy_id']='unapproved'
            elif case=='wrong-part':
                request['part']=999999
            elif case=='tampered':
                editor.current=b'Changed independently'
            elif case=='not-safe':
                driver.safe_for_result=lambda _:False
            elif case=='unconfirmed-edit':
                edits.seen.add('missing-receipt')
            elif case=='pending-edit':
                write = {'file_id':ready['file_id'],'before_sha256':digest(initial),'new_text':'Synthetic edit'}
                yield fixture.notice('item/started',item=dict(fixture.notification(EDIT_TOOL,'pending',write),
                                                             namespace='colvia'))
            elif case=='wrong-prior-pin':
                work.previous_result_sha256='0'*64
                request['sha256']='0'*64
            elif case=='revoked':
                driver.ready=lambda:False
            if case in ('wrong-sha','wrong-part','pending-edit'):
                yield from exchange('read_result',request)
                self.assertFalse(replies[-1]['result']['success'])
                if case == 'pending-edit':
                    target_reached = True
                    last_admitted = len(replies)
                    yield fixture.notice('turn/completed',turn={'id':_TURN,'status':'completed','error':None,
                                         'itemsView':'summary','items':[]})
                    return
                self.assertEqual(result()['sha256'], digest(initial))
                request = old_request
            if case in ('other-copy','tampered','not-safe',
                        'unconfirmed-edit','wrong-prior-pin','revoked','other-turn'):
                target_reached = True
                yield from exchange('read_result',request,turn='outside' if case=='other-turn' else _TURN)
                self.fail('unsafe read returned')
            if case=='read-send-failed':
                target_reached = True
            yield from exchange('read_result',request)
            page = result()
            self.assertGreater(page['parts'],1)
            if case=='duplicate-call':
                target_reached = True
                yield from exchange('read_result',request,call_id='rpc-'+str(sequence))
                self.fail('duplicate call returned')
            if case=='duplicate-request':
                target_reached = True
                yield from exchange('read_result',request,request_id=replies[-1]['id'])
                self.fail('duplicate request returned')
            yield from exchange('read_result',dict(request,part=1))
            self.assertEqual(result(),page)
            parts = [page['markdown']]
            for index in range(2,page['parts']+1):
                yield from exchange('read_result',dict(request,part=index))
                part = result()
                self.assertEqual(part['sha256'],request['sha256'])
                self.assertEqual(part['part'],index)
                parts.append(part['markdown'])
            before = ''.join(parts)
            self.assertEqual(before.encode(),initial)
            self.assertEqual(edits.receipts,[])
            if case=='read-only':
                target_reached = True
                answer = {'id':'final','type':'agentMessage','phase':'final_answer',
                          'text':'Synthetic read only.','moderation':None}
                yield fixture.notice('item/completed',item=answer)
                yield fixture.notice('turn/completed',turn={'id':_TURN,'status':'completed','error':None,
                                                      'itemsView':'summary','items':[answer]})
                return
            # No fixture-supplied edit anchor: derive it from the tool response.
            anchor = before.splitlines()[0]
            edit = dict(file_id=ready['file_id'], before_sha256=request['sha256'],
                        old_text=anchor, new_text='# Additional title\n\n'+anchor)
            if case=='combined-corrections':
                for overrides,reason in (({'before_sha256':'0'*64}, 'stale_before'),
                                         ({'old_text':'absent heading'}, 'old_text_mismatch')):
                    yield from exchange(EDIT_TOOL,dict(edit,**overrides))
                    self.assertIs(replies[-1]['result']['success'], False)
                    self.assertEqual(result()['reason'], reason)
                    self.assertEqual(result()['before_sha256'], digest(initial))
                    self.assertEqual(editor.current, initial)
                    self.assertEqual((edits.receipts,editor.children), ([],[]))
                    self.assertNotEqual(channel.work_progress.get('stage'), 'approved-edit-completed')
                    edit['before_sha256'] = result()['before_sha256']
            yield from exchange(EDIT_TOOL,edit)
            self.assertEqual(editor.current,_CHANGED)
            self.assertEqual(len(edits.receipts),1)
            current = result()['after_sha256']
            self.assertEqual(current,digest(_CHANGED))
            if case in ('stale-after-edit','combined-corrections'):
                target_reached = True
                yield from exchange('read_result',request)
                self.assertIs(replies[-1]['result']['success'], False)
                self.assertEqual(result()['reason'], 'stale_digest')
                self.assertEqual(result()['sha256'], current)
                current = result()['sha256']
            yield from exchange('read_result',dict(ids,sha256=current))
            page = result()
            sections = [page['markdown']]
            for index in range(2,page['parts']+1):
                yield from exchange('read_result',dict(ids,sha256=current,part=index))
                sections.append(result()['markdown'])
            self.assertEqual(''.join(sections).encode(),_CHANGED)
            answer = {'id':'final','type':'agentMessage','phase':'final_answer',
                      'text':'Synthetic edit verified.','moderation':None}
            yield fixture.notice('item/completed',item=answer)
            yield fixture.notice('turn/completed',turn={'id':_TURN,'status':'completed','error':None,
                                                  'itemsView':'summary','items':[answer]})

        iterator = peer()
        channel.frames = SimpleNamespace(get=lambda timeout:next(iterator))
        with patch.object(work,'verify_selected_source'):
            if case in ('success','wrong-sha','wrong-part','stale-after-edit','combined-corrections'):
                outcome = _turn_result(channel,1,_THREAD,None,launch=launch,
                                       read_projection=editor.read,edit_calls=calls,owned_check=architecture=='x64')
                self.assertEqual(outcome[3],{str(target):digest(_CHANGED)})
                self.assertEqual(work.finish(digest(_CHANGED))['edit_sha256'],digest(_CHANGED))
                self.assertEqual(len(calls.closed_digest(editor.children)),64)
                if case=='combined-corrections':
                    self.assertEqual(channel.work_progress['read_corrections'], ['invalid_digest','stale_digest'])
                    self.assertEqual(channel.work_progress['edit_corrections'], ['stale_before','old_text_mismatch'])
                    self.assertEqual(sum(r['result']['success'] is False for r in replies), 4)
                    self.assertEqual(len(editor.children), 1)
                    self.assertEqual(len(outcome[1]), int(architecture=='x64'))
            else:
                with self.assertRaises(RecordError):
                    _turn_result(channel,1,_THREAD,None,launch=launch,
                                 read_projection=editor.read,edit_calls=calls,owned_check=architecture=='x64')
                self.assertTrue(target_reached, 'refusal occurred before the intended event')
                self.assertEqual(len(replies),last_admitted + int(case=='read-only'))
                self.assertEqual(len(edits.receipts),0)
                if no_prior:
                    self.assertNotIn('read_corrections', channel.work_progress)
                expected = b'Changed independently' if case=='tampered' else initial
                self.assertEqual(editor.current,expected)
                if case in ('before-delivery','pending-review','prepare-send-failed'):
                    self.assertIsNone(work.delivered)
                if case in ('prepare-send-failed','read-send-failed'):
                    self.assertTrue(channel.failed.is_set())

    def test_prior_review_is_read_then_edited_and_latest_review_read(self):
        for architecture in ('arm64','x64'):
            with self.subTest(architecture=architecture):
                self.run_case(architecture,'success')

    def test_read_corrections_release_no_content_before_the_correct_request(self):
        for architecture in ('arm64','x64'):
            for case in ('wrong-sha','wrong-part','stale-after-edit'):
                with self.subTest(architecture=architecture,case=case):
                    self.run_case(architecture,case)

    def test_two_read_and_two_edit_corrections_close_in_one_verified_turn(self):
        for architecture in ('arm64','x64'):
            with self.subTest(architecture=architecture):
                self.run_case(architecture,'combined-corrections')

    def test_prior_review_refuses_unapproved_or_inconsistent_reads(self):
        cases = ('no-prior-approval','no-prior-missing-digest','no-prior-null-part','no-prior-wrong-part',
                 'empty-target','before-delivery','pending-review','prepare-send-failed',
                 'read-send-failed','duplicate-call','duplicate-request','direct-read','direct-shell','other-copy',
                 'tampered','not-safe','unconfirmed-edit','pending-edit','wrong-prior-pin',
                 'revoked','other-turn','read-only')
        for architecture in ('arm64','x64'):
            for case in cases:
                with self.subTest(architecture=architecture,case=case):
                    self.run_case(architecture,case)
