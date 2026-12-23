"""Display-only notification compatibility with the owned Windows Codex Work."""

from copy import deepcopy
from queue import Queue
from time import monotonic
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from colvia.codec import RecordError, canonical_bytes
from colvia.platforms import windows_codex_first_work as work
from colvia.platforms import windows_codex_startup_channel as transport
from colvia.platforms.windows_codex_notice import notice_audit, validate_notice_audit
import test_foundation_windows_job as job_fixture
import test_windows_codex_arm64_file_worker as fixture
import test_windows_codex_x64_pseudonym_runtime as x64

THREAD, TURN = fixture.THREAD, fixture.TURN
DEPRECATION={'method':'deprecationNotice','params':{'summary':'Synthetic ignored display text','details':None}}
THREAD_NAME={'method':'thread/name/updated','params':{'threadId':THREAD,'threadName':'Private synthetic banner',
                                                        'displayTitle':'Synthetic title'}}
USAGE=fixture.notice('thread/tokenUsage/updated',tokenUsage={'total':123},displayCaption='Private synthetic usage')
TAIL={'method':'deprecationNotice','params':{'summary':'Private synthetic tail','presentationHint':'Synthetic display hint'}}


def channel():
    result=transport.StartupChannel(SimpleNamespace(write_pipe=lambda _,raw:len(raw)),None,1,2,3,monotonic()+5)
    result.work_progress={}
    return result


def turn_frames(before_completion=()):
    answer={'id':'final','type':'agentMessage','phase':'final_answer','text':'Synthetic completed.','moderation':None}
    return [{'id':1,'result':{'turn':{'id':TURN,'status':'inProgress'}}},
            fixture.notice('turn/started',turn={'id':TURN,'status':'inProgress'}),
            *before_completion,fixture.notice('item/completed',item=answer),
            fixture.notice('turn/completed',turn={'id':TURN,'status':'completed','error':None,
                                                  'itemsView':'summary','items':[answer]})]


def read_turn(ch, frames):
    ch.thread_id=THREAD
    editor=fixture.FixtureEditor(ch)
    iterator=iter(frames)
    ch.frames=SimpleNamespace(get=lambda timeout:next(iterator))
    return work._turn_result(ch,1,THREAD,None,launch=editor.launch,read_projection=editor.read)


class WindowsCodexNotice(TestCase):
    def test_intermediate_items_do_not_prove_progress_or_an_answer(self):
        message = dict(type='agentMessage', id='mid', phase='final_answer', text='Interim',
                       delivery='async', moderation=None, questions=None, memoryCitation=None)
        compact = dict(type='contextCompaction', id='k', startedAtMs=1, completedAtMs=2)
        display = dict(type='newCard', id='c', level='info', caption='display')
        for item in (message, compact, display):
            with self.subTest(item=item):
                ch = channel()
                frames = turn_frames([fixture.notice(method, item=dict(item, elapsedMs=1))
                                      for method in ('item/started','item/completed')])
                with patch.object(ch, 'note_work_progress') as note:
                    self.assertEqual(read_turn(ch, frames), (TURN, (), {}, {}))
                    self.assertEqual(note.call_count, 3)
                self.assertEqual(ch.work_turn_permission, 'unconfirmed')
        event = fixture.notice('item/completed', item=message)
        both = turn_frames([event])
        both[-1]['params']['turn']['items'].insert(0, message)
        self.assertEqual(read_turn(channel(), both), (TURN, (), {}, {}))
        for bad in (dict(message, text='changed'), dict(message, id='unseen'),
                    dict(message, moderation={'moderated':True}), dict(message, id='final')):
            changed = deepcopy(both)
            changed[-1]['params']['turn']['items'][0] = bad
            with self.subTest(summary=bad), self.assertRaises(RecordError):
                read_turn(channel(), changed)
        only = deepcopy(both)
        only.pop(-2)
        only[-1]['params']['turn']['items'].pop()
        with self.assertRaises(RecordError):
            read_turn(channel(), only)
        for bad in (dict(message, moderation={'moderated':True}), dict(message, questions=['input']),
                    dict(message, delivery='unknown'), dict(message, id='final'), dict(message, error='failed'),
                    dict(compact, approvalRequired=True), dict(compact, completedAtMs=0),
                    dict(display, arguments={}), dict(display, policy={'blocked':True}),
                    dict(display, type='webSearch'), dict(display, type='mcpToolCall'),
                    dict(display, type='collabAgentToolCall'), dict(display, type='remoteRun')):
            with self.subTest(bad=bad), self.assertRaises(RecordError):
                read_turn(channel(), turn_frames([fixture.notice('item/completed', item=bad)]))

    def test_actual_startup_call_accepts_native_display_notice_and_keeps_reply(self):
        ch=channel()
        ch.frames.put_nowait(deepcopy(DEPRECATION))
        ch.frames.put_nowait({'id':1,'result':{'ready':True}})
        self.assertEqual(ch.call('initialize',{}),{'ready':True})
        self.assertEqual(ch.request_id,1)
        self.assertIsNone(ch.thread_id)
        self.assertEqual(notice_audit(ch),{'methods':['deprecationNotice'],'fields':[],'policy_null_fields':[]})
        self.assertNotIn('Synthetic ignored display text',str(ch.work_progress))

    def test_display_metadata_before_during_and_after_turn_never_changes_binding(self):
        ch=channel()
        frames=turn_frames([deepcopy(DEPRECATION),deepcopy(THREAD_NAME),deepcopy(USAGE)])
        self.assertEqual(read_turn(ch,frames),(TURN,(),{},{}))
        self.assertEqual(ch.notice_turn_id,TURN)
        ch.work_turn_finished=True
        ch.frames=Queue()
        ch.frames.put_nowait(deepcopy(TAIL))
        ch.frames.put_nowait({'method':'thread/status/changed','params':{'threadId':THREAD,'status':{'type':'idle'}}})
        ch.check_owned_work_tail()
        expected={'methods':['deprecationNotice','thread/name/updated','thread/tokenUsage/updated'],
                  'fields':['displayCaption','displayTitle','presentationHint'],'policy_null_fields':[]}
        self.assertEqual(notice_audit(ch),expected)
        self.assertEqual(ch.work_progress['codex_notice_audit'],expected)
        for value in ('Synthetic ignored display text','Private synthetic banner','Private synthetic usage',
                      'Private synthetic tail','Synthetic display hint'):
            self.assertNotIn(value.encode(),canonical_bytes(expected))
        self.assertNotIn(THREAD,expected['methods']+expected['fields']+expected['policy_null_fields'])
        self.assertNotIn(TURN,expected['methods']+expected['fields']+expected['policy_null_fields'])

    def test_server_notification_changes_from_0163_to_0172_to_0179(self):
        # ServerNotification differences. Correlation in params is not an RPC id.
        frames = [
            {'method':'thread/search/partial','params':{'requestId':1,'data':[]}},
            {'method':'thread/section/changed','params':{'threadId':THREAD,'sectionId':None}},
            {'method':'thread/sample/textDelta','params':{'requestId':'r','delta':'private sample'}},
        ]
        ch=channel()
        rows=turn_frames(deepcopy(frames))
        rows[-2]['params']['contentTokenCount']=16
        read_turn(ch,rows)
        ch.work_turn_finished=True
        ch.frames=Queue()
        for frame in frames:
            ch.frames.put_nowait(frame)
        ch.check_owned_work_tail()
        audit=notice_audit(ch)
        self.assertEqual(audit['methods'],sorted(frame['method'] for frame in frames))
        self.assertEqual(audit['fields'],['contentTokenCount'])
        self.assertNotIn('private sample',str(audit))
        for changed in (dict(frames[0],id=None),dict(frames[1],id=4),
                        dict(frames[1],params=dict(threadId='other',sectionId='x')),
                        dict(frames[2],params=dict(requestId=1,delta='x',approval=True))):
            with self.assertRaises(RecordError):
                read_turn(channel(),turn_frames([changed]))
        # Additional fields never make operational parents informational.
        for method,key,value in (
            ('account/gatewayOAuth/changed','loginId','id'),
            ('account/updated','reason','changed'),
            ('mcpServer/startupStatus/updated','environmentId','env'),
            ('mcpServer/startupStatus/updated','durationMs',120),
            ('process/exited','outputDrainTimedOut',False),
        ):
            with self.subTest(key=key),self.assertRaises(RecordError):
                read_turn(channel(),turn_frames([{'method':method,'params':{key:value}}]))

    def test_persisted_thread_attachment_changes_are_refused_in_all_phases(self):
        # Native v0.172's ThreadAttachmentUpdatedNotification represents a
        # persisted attachment mutation, not a display-only announcement.
        for operation in ('created', 'deleted'):
            frame = {'method':'thread/attachment/updated','params': {
                'threadId':THREAD, 'attachmentId':'synthetic-attachment',
                'attachmentType':'file', 'identityKey':'synthetic-identity',
                'operation':operation,
            }}
            for phase in ('startup','turn','tail'):
                with self.subTest(operation=operation,phase=phase):
                    ch=channel()
                    ch.thread_id=THREAD
                    with self.assertRaises(RecordError):
                        if phase=='startup':
                            ch.frames.put_nowait(frame)
                            ch.frames.put_nowait({'id':1,'result':{'config':{}}})
                            ch.call('config/read',{})
                        elif phase=='turn':
                            read_turn(ch,turn_frames([frame]))
                        else:
                            ch.notice_turn_id=TURN
                            ch.work_turn_finished=True
                            ch.frames.put_nowait(frame)
                            ch.check_owned_work_tail()
                    self.assertIsNone(notice_audit(ch))

        # An existing diagnostic containing the formerly admitted name
        # remains readable. Its name does not grant execution authority.
        validate_notice_audit({
            'methods':['thread/attachment/updated'],
            'fields':['attachmentId','attachmentType','identityKey','operation'],
            'policy_null_fields':[],
        })

    def test_unrecognized_one_way_message_is_not_a_reply(self):
        ch=channel()
        msg={'method':'unknown/notification','params':{'sampleCount':34}}
        ch.frames.put_nowait(msg)
        ch.frames.put_nowait({'id':1,'result':{'ready':True}})
        self.assertEqual(ch.call('initialize',{}),{'ready':True})
        self.assertEqual(notice_audit(ch)['methods'],['unknown/notification'])
        self.assertEqual(notice_audit(ch)['fields'],['sampleCount'])
        self.assertNotIn('34',str(notice_audit(ch)))

    def test_non_information_and_unsafe_payloads_are_refused_in_all_phases(self):
        invalid=[
            {'method':'warning','params':{'summary':'not an admitted info notification'}},
            {'method':'configWarning','params':{'summary':'configuration changed'}},
            {'method':'model/rerouted','params':{'message':'rerouted'}},
            {'method':'notice/info/approval','params':{'level':'info','message':'approval'}},
            {'method':'notice/info','params':{'level':'warning','message':'warning'}},
            {'method':'thread/name/updated','params':{'threadId':'other','threadName':'foreign'}},
            {'method':'thread/name/updated','params':{'threadId':THREAD,'threadName':{'newWork':True}}},
            {'method':'thread/name/updated','params':{'threadId':THREAD,'threadName':'title','turnId':'other'}},
            {'method':'notice/info','params':{'level':'info','message':'bad','control_request':None}},
            {'method':'notice/info','params':{'level':'info','message':'bad','displayPolicy':'ignore'}},
            {'method':'deprecationNotice','params':{'summary':'bad','error':'blocked'}},
            {'method':'deprecationNotice','params':{'summary':'bad','displayLabel':{'action':'write'}}},
            {'method':'deprecationNotice','params':{'summary':'x'*4097}},
            dict(DEPRECATION,id=None),dict(DEPRECATION,result={}),dict(DEPRECATION,error={}),
            dict(DEPRECATION,jsonrpc='1.0'),dict(DEPRECATION,emittedAtMs=True),
            {'method':'notice/info','params':{'level':'info','message':'wrong thread','threadId':'other'}},
            {'method':'notice/info','params':{'level':'info','message':'wrong turn','threadId':THREAD,'turnId':'other'}},
            {'method':'notice/info','params':{'level':'info','message':'new binding','turnId':TURN}},
        ]
        for bad in invalid:
            for phase in ('startup','turn','tail'):
                with self.subTest(method=bad['method'],phase=phase):
                    ch=channel()
                    with self.assertRaises(RecordError):
                        if phase=='startup':
                            ch.frames.put_nowait(deepcopy(bad))
                            ch.frames.put_nowait({'id':1,'result':{'ready':True}})
                            ch.call('initialize',{})
                        elif phase=='turn':
                            read_turn(ch,turn_frames([deepcopy(bad)]))
                        else:
                            ch.thread_id=THREAD
                            ch.notice_turn_id=TURN
                            ch.work_turn_finished=True
                            ch.frames.put_nowait(deepcopy(bad))
                            ch.check_owned_work_tail()
                    self.assertIsNone(notice_audit(ch))

    def test_new_startup_and_tail_usage_is_only_admitted_with_safe_payload_and_binding(self):
        ch=channel()
        limits={'method':'account/rateLimits/updated','params':{'rateLimits':{'planType':'pro','primary':None,
               'rateLimitReachedType':None,'spendControlReached':False}}}
        ch.frames.put_nowait(limits)
        ch.frames.put_nowait({'id':1,'result':{'ready':True}})
        self.assertEqual(ch.call('initialize',{}),{'ready':True})
        self.assertEqual(notice_audit(ch)['methods'],['account/rateLimits/updated'])
        ch.thread_id=THREAD
        ch.frames.put_nowait(deepcopy(THREAD_NAME))
        ch.frames.put_nowait({'id':2,'result':{'config':{}}})
        self.assertEqual(ch.call('config/read',{}),{'config':{}})
        self.assertIn('thread/name/updated',notice_audit(ch)['methods'])
        ch.notice_turn_id=TURN
        ch.work_turn_finished=True
        counts={'cachedInputTokens':1,'inputTokens':2,'outputTokens':3,'reasoningOutputTokens':4,'totalTokens':10}
        used=fixture.notice('thread/tokenUsage/updated',tokenUsage={'last':counts,'total':counts,'modelContextWindow':None})
        ch.frames.put_nowait(used)
        ch.check_owned_work_tail()
        self.assertIn('thread/tokenUsage/updated',notice_audit(ch)['methods'])
        # Explicit limits or unsafe nested fields cannot be treated as informative.
        for snapshot in ({'rateLimitReachedType':'rate_limit_reached'},{'spendControlReached':True},
                         {'rateLimitReachedType':'workspace_owner_usage_limit_reached'},
                         {'rateLimitReachedType':'rate_limit_reached','spendControlReached':True},
                         {'newPolicy':None},None):
            bad={'method':'account/rateLimits/updated','params':{'rateLimits':snapshot}}
            for phase in ('startup','turn','tail'):
                with self.subTest(snapshot=snapshot,phase=phase):
                    other=channel()
                    if phase=='turn':
                        with self.assertRaises(RecordError):
                            read_turn(other,turn_frames([bad]))
                    else:
                        other.thread_id=THREAD if phase=='tail' else None
                        other.notice_turn_id=TURN if phase=='tail' else None
                        other.work_turn_finished=phase=='tail'
                        if phase=='tail' and snapshot == {'rateLimitReachedType':'rate_limit_reached'}:
                            other._notification(bad)
                            self.assertEqual(notice_audit(other)['methods'], ['account/rateLimits/updated'])
                        else:
                            with self.assertRaises(RecordError):
                                other._notification(bad)
        for bad in (fixture.notice('thread/tokenUsage/updated',tokenUsage={'total':counts}),
                    fixture.notice('thread/tokenUsage/updated',tokenUsage={'last':counts,'total':dict(counts,totalTokens=-1)}),
                    dict(used,params=dict(used['params'],turnId='foreign')),
                    {'method':'thread/tokenUsage/updated','params':{'tokenUsage':{'last':counts,'total':counts}}}):
            ch.frames.put_nowait(bad)
            with self.assertRaises(RecordError):
                ch.check_owned_work_tail()

    def test_control_flags_in_snapshots_and_extensions_remain_blocking(self):
        for field in ('spendCapReached','isMCPApproval','credentialExpired','isHTTPError','rejected'):
            for row in ({'method':'account/rateLimits/updated','params':{'rateLimits':{field:True}}},
                        {'method':'telemetry','params':{'summary':{field:True}}}):
                with self.subTest(field=field,method=row['method']),self.assertRaises(RecordError):
                    read_turn(channel(),turn_frames([row]))

    def test_existing_notifications_cannot_carry_control_policy_or_changed_bindings(self):
        for changed in (
                dict(USAGE,params=dict(USAGE['params'],threadId='foreign')),
                dict(USAGE,params=dict(USAGE['params'],turnId='foreign')),
                dict(USAGE,params=dict(USAGE['params'],approvalPolicy='always')),
                dict(USAGE,params=dict(USAGE['params'],displayCaption={'tool':'write'})),
                fixture.notice('item/started',item={'type':'unknown-item','id':'unsafe'}),
                fixture.notice('turn/moderationMetadata',metadata={'safety_block':{}}),
                fixture.notice('error',error={'message':'refused'},willRetry=True),
                dict(fixture.request('unknown','request',{}),params={'level':'info','message':'not a notice'})):
            with self.subTest(method=changed['method']):
                with self.assertRaises(RecordError):
                    read_turn(channel(),turn_frames([changed]))
        ch=channel()
        ch.thread_id=THREAD
        ch.notice_turn_id=TURN
        ch.work_turn_finished=True
        ch.frames.put_nowait({'method':'thread/status/changed','params':{'threadId':THREAD,'status':{'type':'systemError'}}})
        with self.assertRaises(RecordError):
            ch.check_owned_work_tail()

    def test_information_does_not_reset_the_progress_budget_and_audit_is_bounded(self):
        ch=channel()
        frames=turn_frames([deepcopy(DEPRECATION) for _ in range(work._MAX_FRAMES_WITHOUT_PROGRESS)])
        with self.assertRaisesRegex(RecordError,'scoped-git-codex-work-unproven'):
            read_turn(ch,frames)
        self.assertEqual(ch.work_check,'turn-frame-limit')
        self.assertEqual(notice_audit(ch)['methods'],['deprecationNotice'])
        valid={'methods':['deprecationNotice'],'fields':['displayCaption'],'policy_null_fields':['FutureNull']}
        validate_notice_audit(valid)
        for invalid in (
                dict(valid,methods=['item/started']),
                dict(valid,fields=['private raw text']),
                dict(valid,fields=['displayCaption','displayCaption']),
                dict(valid,policy_null_fields=['x'*65]),
                dict(valid,policy_null_fields=['field_'+str(i) for i in range(33)]),
                dict(valid,raw='private source')):
            with self.assertRaises(RecordError):
                validate_notice_audit(invalid)

    def test_policy_null_names_are_collected_before_and_after_real_first_turn(self):
        for restricted in (False,True):
            with self.subTest(restricted=restricted):
                ch=channel()
                ch.thread_id=THREAD
                editor=fixture.FixtureEditor(ch)
                ch.job_monitor=SimpleNamespace(sample=lambda **_:None,before_turn=lambda:[SimpleNamespace(pid=20,creation_filetime=5)])
                ch.protected_host=SimpleNamespace(check=lambda:None,begin_work_turn=lambda:None,
                    pair_is_live=lambda:20,host=SimpleNamespace(original_identity=(20,5)))
                replies=iter(({'requirements':None,'supportsIndependentSpeedModes':True,'beforeNull':None},
                              {'requirements':None,'supportsIndependentSpeedModes':True,
                               'afterNull':True if restricted else None}))
                ch.call=lambda *_:next(replies)
                for frame in turn_frames([DEPRECATION]):
                    ch.frames.put_nowait(frame)
                if restricted:
                    with self.assertRaisesRegex(RecordError,'scoped-git-codex-managed-policy-post-turn-unconfirmed'):
                        work._first_work_turn(ch,THREAD,editor.launch,'Synthetic work',None,
                                              read_projection=editor.read,requirements=None)
                else:
                    _,result=work._first_work_turn(ch,THREAD,editor.launch,'Synthetic work',None,
                                                    read_projection=editor.read,requirements=None)
                    self.assertEqual(result,(TURN,(),{},{}))
                    self.assertEqual(notice_audit(ch)['policy_null_fields'],['afterNull','beforeNull'])

    def test_existing_ordinary_and_pseudonym_edits_keep_closed_results_with_notices(self):
        class NoticedQueue(Queue):
            def put_nowait(self, item):
                super().put_nowait(item)
                if item.get('method')=='turn/started':
                    super().put_nowait(deepcopy(THREAD_NAME))
                    super().put_nowait(deepcopy(USAGE))
                elif item.get('method')=='turn/completed':
                    super().put_nowait(deepcopy(TAIL))
        for arch,pseudonym,overlap in (('arm64',False,False),('arm64',True,False),('x64',False,True)):
            with self.subTest(arch=arch,pseudonym=pseudonym):
                seen=[]
                def capture(*args,**kwargs):
                    actual=transport.StartupChannel(*args,**kwargs)
                    seen.append(actual)
                    return actual
                with (patch.object(fixture,'Queue',NoticedQueue),
                      patch.object(fixture,'StartupChannel',side_effect=capture)):
                    fixture.Arm64FileWorkerReceiver().replay(pseudonym,architecture=arch,overlap=overlap)
                self.assertEqual(len(seen),1)
                self.assertEqual(notice_audit(seen[0])['fields'],['displayCaption','displayTitle','presentationHint'])

    def test_actual_owned_x64_pseudonym_check_copy_edit_result_with_notice(self):
        observed=[]
        def wrap(ch,*args,**kwargs):
            receive=ch.frames.get
            queued=[]
            def get(timeout):
                if queued:
                    return queued.pop(0)
                frame=receive(timeout)
                if frame.get('method')=='turn/started':
                    queued.extend([deepcopy(THREAD_NAME),deepcopy(USAGE)])
                return frame
            ch.frames.get=get
            result=work._turn_result(ch,*args,**kwargs)
            ch.work_turn_finished=True
            ch.frames=Queue()
            ch.frames.put_nowait(deepcopy(TAIL))
            ch.check_owned_work_tail()
            observed.append(notice_audit(ch))
            return result
        with patch.object(x64,'_turn_result',side_effect=wrap):
            x64.X64PseudonymRuntime().run_turn('check')
        self.assertEqual(observed[0]['fields'],['displayCaption','displayTitle','presentationHint'])

    def test_common_session_schema_accepts_only_bounded_notice_names(self):
        from colvia.scoped_git_records import schemas
        schema=next(s for s in schemas() if s.kind=='scoped-git.session' and s.version==1)
        valid={'methods':['deprecationNotice'],'fields':['displayCaption'],'policy_null_fields':['FutureNull']}
        session={'closed':True,'protected':True,'child':'closed','profile':work.PROFILE,
                 'probe_sha256':'a'*64,'codex_notice_audit':valid}
        schema.payload({'session':session,'links':{'previous':[0]}})
        for changed in (dict(valid,fields=['path/to/private']),dict(valid,methods=['item/started']),
                        dict(valid,raw='private summary')):
            with self.assertRaises(RecordError):
                schema.payload({'session':dict(session,codex_notice_audit=changed),'links':{'previous':[0]}})

    def test_full_ordinary_owned_job_retains_notice_in_closed_receipt(self):
        class NoticedQueue(Queue):
            def put_nowait(self,item):
                super().put_nowait(item)
                if item.get('method')=='turn/started':
                    super().put_nowait(deepcopy(DEPRECATION))
                if item.get('method')=='turn/completed':
                    super().put_nowait(deepcopy(TAIL))
        events=[]
        with patch.object(transport,'Queue',NoticedQueue):
            result=job_fixture.WindowsJobTests().run_codex_observation(events)
        self.assertEqual(result['state'],'completed-and-closed')
        self.assertIn('verify-turn',events)
        self.assertEqual(result['codex_notice_audit']['methods'],['deprecationNotice'])
        self.assertEqual(result['codex_notice_audit']['fields'],['presentationHint'])
