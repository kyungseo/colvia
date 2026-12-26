"""Display-only notification compatibility with the owned Windows Codex Work."""

from copy import deepcopy
from queue import Queue
from time import monotonic
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from colvia.codec import RecordError, canonical_bytes
from colvia.platforms import codex_moderation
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


def permitted_turn():
    decision = {'moderated':False, 'display':{'version':1, 'mode':'show', 'trustedContacts':'skip'}}
    notice = fixture.notice('turn/moderationMetadata',
                            metadata={'final_answer_moderation':dict(deepcopy(decision), item_id='final')})
    notice['emittedAtMs'] = 123
    frames = turn_frames([notice])
    item = frames[-2]['params']['item']
    item['moderation'] = decision
    # Keep the wire item and the completion proof independent.
    frames[-1]['params']['turn']['items'] = [deepcopy(item)]
    return frames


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

    def assert_refused_at(self, frames, stage):
        ch = channel()
        code = ('scoped-git-codex-moderation-restricted' if stage == 'turn-moderation-restricted'
                else 'scoped-git-codex-work-unproven')
        with self.assertRaises(RecordError) as caught:
            read_turn(ch, frames)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(stage, ch.work_check)
        self.assertIsNone(ch.work_turn_permission)

    def test_explicit_permit_requires_a_bound_final_answer(self):
        ch = channel()
        self.assertEqual(read_turn(ch, permitted_turn()), (TURN, (), {}, {}))
        self.assertEqual('confirmed', ch.work_turn_permission)
        for field, value, stage in (
                ('moderated', True, 'turn-moderation-restricted'),
                ('moderated', 0, 'turn-moderation-decision-shape'),
                ('item_id', '', 'turn-moderation-answer-binding'),
                ('item_id', 'other', 'answer-moderation')):
            with self.subTest(field=field, value=value):
                frames = permitted_turn()
                frames[2]['params']['metadata']['final_answer_moderation'][field] = value
                self.assert_refused_at(frames, stage)
        for field, value in (('version', True), ('mode', 'hide'), ('trustedContacts', 'show')):
            with self.subTest(field=field):
                frames = permitted_turn()
                frames[2]['params']['metadata']['final_answer_moderation']['display'][field] = value
                stage = 'turn-moderation-restricted' if field == 'mode' else 'turn-moderation-display'
                self.assert_refused_at(frames, stage)

    def test_restrictions_are_refused_after_valid_envelope_and_turn_binding(self):
        for key in ('safety_block', 'safety_recourse'):
            for keep_permit in (True, False):
                with self.subTest(key=key, keep_permit=keep_permit):
                    frames = permitted_turn()
                    metadata = frames[2]['params']['metadata']
                    if not keep_permit:
                        metadata.clear()
                    metadata[key] = {}
                    self.assert_refused_at(frames, 'turn-moderation-restricted')
        for field, stage in (('threadId','notification-thread'), ('turnId','turn-moderation-turn-binding')):
            with self.subTest(field=field):
                frames = permitted_turn()
                frames[2]['params'][field] = 'foreign'
                self.assert_refused_at(frames, stage)
        frames = permitted_turn()
        del frames[2]['emittedAtMs']
        self.assert_refused_at(frames, 'turn-moderation-envelope')
        frames = permitted_turn()
        frames.insert(1, frames.pop(2))
        self.assert_refused_at(frames, 'turn-moderation-notice')

    def test_auxiliary_notification_control_is_not_display_text(self):
        events = [
            fixture.notice('item/agentMessage/delta',itemId='final',delta='safety_block'),
            fixture.notice('item/reasoning/textDelta',itemId='final',delta='safety_recourse'),
            fixture.notice('turn/diff/updated',diff='safety_recourse'),
            {'method':'thread/name/updated','params':{'threadId':THREAD,'threadName':'safety_block'}},
            {'method':'remoteControl/status/changed','params':{'status':'disabled'}},
        ]
        for event in events:
            frames = permitted_turn()
            frames.insert(2,event)
            ch = channel()
            read_turn(ch,frames)
            self.assertEqual(ch.work_turn_permission,'confirmed')
            event['params']['metadata'] = {'extension':[{'safety_block':False}]}
            with self.subTest(method=event['method']):
                self.assert_refused_at(frames,'turn-moderation-restricted')
        thread = {'id':THREAD,'metadata':{'safety_recourse':None}}
        ch = channel()
        ch.thread_start_sent = True
        with self.assertRaisesRegex(RecordError,'moderation-restricted'):
            ch._notification({'method':'thread/started','params':{'thread':thread}})

    def test_known_restrictions_survive_other_fields_and_later_permission(self):
        for restricted in ({'safety_block':None}, {'safety_recourse':False}, {'moderated':True},
                           {'display':{'mode':'hide'}}, {'display':{'mode':'block'}}):
            for follow in ('null','permit'):
                frames = permitted_turn() if follow == 'permit' else turn_frames()
                notice = permitted_turn()[2]
                notice['params']['metadata'] = {'extension':[{},[restricted]], 'presentation':'inline'}
                frames.insert(2, notice)
                with self.subTest(restricted=restricted, follow=follow):
                    self.assert_refused_at(frames, 'turn-moderation-restricted')
        frames = permitted_turn()
        frames[2]['params']['metadata']['final_answer_moderation'].update(extra=True, moderated=True)
        self.assert_refused_at(frames, 'turn-moderation-restricted')

    def test_untyped_presentation_in_bound_metadata_cannot_grant_or_mask_a_restriction(self):
        for value in ('hide', 'block'):
            for meta in ({'presentation':value}, {'extension':[{'presentation':value}]}):
                notice = permitted_turn()[2]
                notice['params']['metadata'] = meta
                permit = permitted_turn()
                permit.insert(2,notice)
                for frames in (turn_frames([notice]), permit):
                    ch = channel()
                    read_turn(ch,frames)
                    self.assertEqual(ch.work_turn_permission,'unconfirmed')
                    self.assertIs(ch.work_progress['unclassified_moderation_notice'],True)
                for signal in ({'moderated':True}, {'display':{'mode':'hide'}},
                               {'safety_block':{}}, {'safety_recourse':None}):
                    blocked = deepcopy(notice)
                    blocked['params']['metadata']['nested'] = [signal]
                    self.assert_refused_at(turn_frames([blocked]),'turn-moderation-restricted')
                mismatch = turn_frames([notice])
                mismatch[-1]['params']['turn']['items'] = [dict(mismatch[-2]['params']['item'],text='other')]
                self.assert_refused_at(mismatch,'turn-completion-moderation')

    def test_restricted_item_and_summary_use_the_same_failure(self):
        for where in ('item','summary'):
            for value in ({'display':{'mode':'hide'}}, {'display':{'mode':'block'}}, {'moderated':True}):
                frames = permitted_turn()
                item = (frames[-2]['params']['item'] if where == 'item' else
                        frames[-1]['params']['turn']['items'][0])
                item['moderation'].update(value)
                with self.subTest(where=where, value=value):
                    self.assert_refused_at(frames, 'turn-moderation-restricted')

    def test_unclassified_flag_is_sticky_private_and_never_grants_permission(self):
        other = permitted_turn()[2]
        other['params']['metadata'] = {'privateUnknown':[
            {'description':'private synthetic safety_block and hide', 'moderated':1, 'mode':'block'},
            {'promptWellbeingResults':None}]}
        inline = permitted_turn()[2]
        inline['params']['metadata'] = {'presentation':'inline'}
        yes = permitted_turn()
        yes[2:2] = [other,inline]
        for frames, expected, unknown in (
                (turn_frames(),'unconfirmed',False), (turn_frames([inline]),'unconfirmed',False),
                (turn_frames([other]),'unconfirmed',True), (yes,'unconfirmed',True)):
            with self.subTest(expected=expected, unknown=unknown):
                ch = channel()
                read_turn(ch,frames)
                self.assertEqual(ch.work_turn_permission, expected)
                self.assertIs(ch.work_progress.get('unclassified_moderation_notice',False), unknown)
                self.assertNotIn('private',repr(ch.work_progress))
                self.assertIsNone(notice_audit(ch))

    def test_later_permit_does_not_hide_unknown_notice_on_either_windows_copy_path(self):
        def wrap(ch,*args,**kwargs):
            receive = ch.frames.get
            queued = []
            yes = permitted_turn()
            unknown = deepcopy(yes[2])
            unknown['params']['metadata'] = {'future':{}}
            def get(*a,**kw):
                if queued:
                    return queued.pop(0)
                frame = receive(*a,**kw)
                if (frame.get('method') == 'item/completed' and
                        frame['params']['item'].get('phase') == 'final_answer'):
                    queued.extend([yes[2],yes[-2]])
                    return unknown
                if frame.get('method') == 'turn/completed':
                    return yes[-1]
                return frame
            ch.frames.get = get
            result = work._turn_result(ch,*args,**kwargs)
            self.assertIs(ch.work_progress['unclassified_moderation_notice'], True)
            self.assertEqual(ch.work_turn_permission, 'unconfirmed')
            return result
        with patch.object(x64,'_turn_result',side_effect=wrap) as owned:
            x64.X64PseudonymRuntime().run_turn('check')
            owned.assert_called_once()
        with patch.object(fixture,'_turn_result',side_effect=wrap) as arm:
            fixture.Arm64FileWorkerReceiver().replay(True)
            arm.assert_called_once()

    def test_unknown_before_permit_never_relaxes_final_matching_or_depends_on_diagnostics(self):
        frames = permitted_turn()
        other = deepcopy(frames[2])
        other['params']['metadata'] = {'future':{}}
        frames.insert(2,other)
        ch = channel()
        ch.work_progress = None
        read_turn(ch,frames)
        self.assertEqual(ch.work_turn_permission, 'unconfirmed')
        frames[-1]['params']['turn']['items'][0]['text'] = 'changed'
        self.assert_refused_at(frames,'turn-completion-moderation')

    def test_moderation_budget_counts_all_values_without_recursion(self):
        notice = permitted_turn()[2]
        metadata = {'future':[None]*(codex_moderation.MAX_MODERATION_VALUES-2)}
        notice['params']['metadata'] = metadata
        ch = channel()
        read_turn(ch,turn_frames([notice]))
        self.assertEqual(ch.work_turn_permission, 'unconfirmed')
        metadata['future'].append(None)
        self.assert_refused_at(turn_frames([notice]), 'turn-moderation-envelope')
        deep = {'safety_block':{}}
        for _ in range(codex_moderation.MAX_MODERATION_VALUES-3):
            deep = [deep]
        notice['params']['metadata'] = {'nested':deep}
        self.assert_refused_at(turn_frames([notice]), 'turn-moderation-restricted')

    def test_restricted_notice_before_check_stops_copy_and_reaches_status(self):
        from pathlib import Path
        from colvia.scoped_git_interruption import observation

        ch = channel()
        ch.work_progress['version'] = 2
        notice = permitted_turn()[2]
        notice['params']['metadata'] = {'extension':[{'safety_block':{}}]}
        def wrap(current,*args,**kwargs):
            current.work_progress = ch.work_progress
            original = current.frames.get
            queued = []
            def get(timeout):
                if queued:
                    return queued.pop()
                frame = original(timeout)
                if frame.get('method') == 'turn/started':
                    queued.append(notice)
                return frame
            current.frames.get = get
            try:
                return work._turn_result(current,*args,**kwargs)
            except RecordError as error:
                transport.record_channel_refusal(current,error)
                raise
        with patch.object(x64,'_turn_result',side_effect=wrap):
            # This fixture checks no tool reply, owned check, copy delivery or edit occurred.
            x64.X64PseudonymRuntime().run_turn('prepare')
        def read(path,limit):
            if path.name != 'codex-start-steps.json':
                raise FileNotFoundError
            return canonical_bytes(ch.work_progress)
        service = SimpleNamespace(authority=SimpleNamespace(root=Path('fixture'), files=SimpleNamespace(read=read)),
                                  edit_root=lambda _:Path('fixture'), closed_start_evidence=lambda _:{'child':'closed'})
        head = SimpleNamespace(ref=SimpleNamespace(kind='scoped-git.abandoned',sha256='a'*64),
                               payload={'reason':'policy-unproven'})
        chain = {'start':object(),'abandoned':head,'plan':SimpleNamespace(payload={'title':'Synthetic'})}
        stopped = observation(service,head,chain,'fixture')
        self.assertEqual(stopped['first_failure'], 'scoped-git-codex-moderation-restricted')
        self.assertEqual(stopped['first_failure_step'], 'turn-moderation-restricted')
        self.assertEqual(stopped['next_action'], 'check-work-status')
        self.assertEqual(stopped['new_review'], 'none')
        self.assertEqual(stopped['project_application'], 'not-applied')

    def test_known_restrictions_on_turns_items_and_non_message_summaries_stop_the_turn(self):
        for signal in ('safety_block','safety_recourse'):
            for where in ('ack','start','end','start-item','final','summary','tool','reasoning','input','metadata'):
                with self.subTest(signal=signal,where=where):
                    frames = permitted_turn()
                    start = frames[1]['params']['turn']
                    end = frames[-1]['params']['turn']
                    final = frames[-2]['params']['item']
                    summary = end['items'][0]
                    restricted = {signal:False}
                    if where == 'start-item':
                        start['items'] = [dict(restricted,type='userMessage',id='begin')]
                    elif where in ('tool','reasoning','input'):
                        kind = {'tool':'dynamicToolCall','reasoning':'reasoning','input':'userMessage'}[where]
                        end['items'].insert(0,dict(restricted,type=kind,id='earlier'))
                    elif where == 'metadata':
                        end['items'].insert(0,dict(type='contextCompaction',id='entry',
                                                   metadata={'other':[restricted]}))
                    elif where == 'final':
                        # Exact final/summary equality alone must not qualify this result.
                        final.update(restricted)
                        summary.update(restricted)
                    else:
                        record = {'ack':frames[0]['result']['turn'],'start':start,'end':end,'summary':summary}[where]
                        record.update(restricted)
                    self.assert_refused_at(frames,'turn-moderation-restricted')

    def test_dynamic_tool_notice_restriction_precedes_the_owned_callback(self):
        def wrap(ch,*args,**kwargs):
            receive = ch.frames.get
            def get(timeout):
                frame = receive(timeout)
                if frame.get('method') == 'item/started' and frame['params']['item'].get('id') == 'copy':
                    frame['params']['item']['safety_block'] = {}
                return frame
            ch.frames.get = get
            try:
                return work._turn_result(ch,*args,**kwargs)
            finally:
                calls = kwargs['edit_calls']
                calls.check.execute.assert_called_once()
                self.assertIsNone(calls.edits.work.delivered)
                self.assertIsNone(ch.work_turn_permission)
        with patch.object(x64,'_turn_result',side_effect=wrap), self.assertRaises(RecordError) as caught:
            x64.X64PseudonymRuntime().run_turn('check')
        self.assertEqual(caught.exception.code,'scoped-git-codex-moderation-restricted')

    def test_status_restrictions_are_terminal_during_and_after_the_turn(self):
        for value in ({'safety_block':None},{'metadata':{'v2':[{'safety_recourse':{}}]}},
                      {'moderated':True},{'display':{'mode':'hide'}},{'presentation':'block'}):
            with self.subTest(value=value):
                status = fixture.notice('thread/status/changed',status=dict(value,type='idle'))
                frames = permitted_turn()
                frames.insert(2,status)
                self.assert_refused_at(frames,'turn-moderation-restricted')
                ch = channel()
                ch.thread_id, ch.notice_turn_id, ch.work_turn_finished = THREAD, TURN, True
                ch.frames.put_nowait(status)
                with self.assertRaises(RecordError) as caught:
                    ch.check_owned_work_tail()
                self.assertEqual(caught.exception.code,'scoped-git-codex-moderation-restricted')
                self.assertEqual(ch.work_check,'turn-moderation-restricted')

    def test_body_words_user_content_and_arguments_are_not_policy_fields(self):
        words = 'safety_block safety_recourse {"moderated":true,"display":{"mode":"hide"}}'
        frames = permitted_turn()
        user = dict(type='userMessage',id='user',content=[{'safety_block':True,'text':words}])
        frames.insert(2,fixture.notice('item/completed',item=user))
        frames[-2]['params']['item']['text'] = words
        summary = frames[-1]['params']['turn']['items']
        summary[0]['text'] = words
        summary[:0] = [user,dict(type='dynamicToolCall',id='d',arguments={'safety_recourse':True},
                                 contentItems=[{'text':words}])]
        ch = channel()
        read_turn(ch,frames)
        self.assertEqual(ch.work_turn_permission,'confirmed')
        ch.work_turn_finished = True
        ch.frames = Queue()
        ch.frames.put_nowait(fixture.notice('thread/status/changed',
            status={'type':'idle','label':words,'metadata':{'extension':'ordinary'}}))
        ch.check_owned_work_tail()
        self.assertNotIn(words,repr(ch.work_progress))

    def test_only_matching_final_items_may_carry_empty_wellbeing_results(self):
        frames = permitted_turn()
        frames[-2]['params']['item']['moderation']['promptWellbeingResults'] = None
        frames[-1]['params']['turn']['items'][0]['moderation']['promptWellbeingResults'] = None
        ch = channel()
        read_turn(ch, frames)
        self.assertEqual(ch.work_turn_permission, 'confirmed')
        for where in ('item', 'summary'):
            for value in (None, False, 0, [], {}, [{}]):
                frames = permitted_turn()
                item = frames[-2]['params']['item'] if where == 'item' else frames[-1]['params']['turn']['items'][0]
                item['moderation']['promptWellbeingResults'] = value
                stage = 'answer-moderation' if where == 'item' and value is not None else 'turn-completion-moderation'
                with self.subTest(where=where,value=value):
                    self.assert_refused_at(frames,stage)
        frames = permitted_turn()
        frames[2]['params']['metadata']['final_answer_moderation']['promptWellbeingResults'] = None
        self.assert_refused_at(frames,'turn-moderation-decision-shape')
        frames = permitted_turn()
        frames[-2]['params']['item']['moderation'].update(moderated=True,promptWellbeingResults=None)
        self.assert_refused_at(frames,'turn-moderation-restricted')

    def test_summary_preserves_json_types_and_allows_reordered_keys(self):
        # Python dict equality aliases false with 0 and 1 with true.
        for field, value in (('moderated', 0), ('version', True)):
            with self.subTest(field=field):
                frames = permitted_turn()
                summary = frames[-1]['params']['turn']['items'][0]['moderation']
                if field == 'version':
                    summary = summary['display']
                summary[field] = value
                self.assert_refused_at(frames, 'turn-completion-moderation')
        frames = permitted_turn()
        items = frames[-1]['params']['turn']['items']
        items[0] = dict(reversed(items[0].items()))
        ch = channel()
        self.assertEqual(read_turn(ch, frames), (TURN, (), {}, {}))
        self.assertEqual(ch.work_turn_permission, 'confirmed')

    def test_repeated_permission_late_notice_and_changed_summary_are_refused(self):
        frames = permitted_turn()
        frames.insert(3, deepcopy(frames[2]))
        self.assert_refused_at(frames, 'turn-moderation-conflict')
        frames = permitted_turn()
        late = deepcopy(frames[2])
        late['params']['metadata'] = {'presentation':'inline'}
        frames.insert(-1, late)
        self.assert_refused_at(frames, 'turn-final-permission-unproven')
        frames = permitted_turn()
        frames[-1]['params']['turn']['items'][0]['text'] = 'Changed'
        self.assert_refused_at(frames, 'turn-completion-moderation')
        for retry in (False, True):
            with self.subTest(retry=retry):
                frames = permitted_turn()
                frames.insert(-1, fixture.notice('error', error={'message':'refused'}, willRetry=retry))
                self.assert_refused_at(frames, 'turn-error-retry' if retry else 'turn-error')

    def test_existing_notifications_cannot_carry_control_policy_or_changed_bindings(self):
        for changed in (
                dict(USAGE,params=dict(USAGE['params'],threadId='foreign')),
                dict(USAGE,params=dict(USAGE['params'],turnId='foreign')),
                dict(USAGE,params=dict(USAGE['params'],approvalPolicy='always')),
                dict(USAGE,params=dict(USAGE['params'],displayCaption={'tool':'write'})),
                fixture.notice('item/started',item={'type':'unknown-item','id':'unsafe'}),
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
