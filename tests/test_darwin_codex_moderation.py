"""Synthetic Mac copy protocol frames. No provider or credential access."""
from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from colvia.codec import RecordError
from colvia.codex_copy_diagnostics import MODERATION_FAILURES
from colvia.platforms import darwin_codex_protocol as wire

_THREAD = 'private-thread'
_TURN = 'private-turn'
_ID = 'private-answer'
_TEXT = 'untrusted-private-text'
_DISPLAY = dict(version=1,mode='show',trustedContacts='skip')
_HINT = {'presentation':'inline'}
_ALLOW = {'moderated':False,'display':_DISPLAY}
_REQ = {'id':11,'result':dict(requirements=None,supportsIndependentSpeedModes=True)}


def event(method, **params):
    return dict(method=method, emittedAtMs=12, params=dict(threadId=_THREAD,**params))


def notice(metadata):
    return event(wire.MODERATION,turnId=_TURN,metadata=metadata)


def permission(**changes):
    return notice(dict(final_answer_moderation=dict(_ALLOW,item_id=_ID) | changes))


def sequence():
    item = dict(type='agentMessage',id=_ID,phase='final_answer',text='',moderation=None,
                startedAtMs=10,completedAtMs=None,delivery=None)
    answer = dict(item,text=_TEXT,moderation=deepcopy(_ALLOW),completedAtMs=11)
    return [
        event('turn/started',turn=dict(id=_TURN,status='inProgress')),
        notice(_HINT.copy()),
        event('item/started',turnId=_TURN,item=item,startedAtMs=10),
        permission(),
        event('item/completed',turnId=_TURN,item=answer,completedAtMs=11,contentTokenCount=2),
        event('turn/completed',turn=dict(id=_TURN,status='completed',itemsView='summary',
                                        items=[deepcopy(answer)])),
    ]


class Moderation(TestCase):
    def exercise(self, events, reason=None, *, before=False):
        stream = Mock()
        rpc = wire.Protocol(stream,Mock(),1000)
        rpc.thread, rpc.initial = _THREAD,None
        rpc.send = Mock()
        ack = dict(id=3,result=dict(turn=dict(id=_TURN,status='inProgress')))
        stream.read.side_effect = ([] if before else [ack]) + events + [_REQ]
        host = Mock(edited=None,pending_seen=True,retry_pending=False)
        host.work.delivered = None
        args = (host,SimpleNamespace(text='synthetic'),Mock())
        if not reason:
            rpc.run(*args)
            self.assertEqual(rpc.last_passed_step,'turn-completed')
            self.assertEqual(rpc.provider_policy_status,
                'confirmed' if any(e.get('method')==wire.MODERATION for e in events) else 'unconfirmed')
            self.assertEqual(rpc.send.call_args.args[0]['method'],'configRequirements/read')
        else:
            expected = 'scoped-git-codex-moderation-' + reason
            with self.assertRaises(RecordError) as raised:
                rpc.run(*args)
            err = raised.exception
            self.assertIn(expected,MODERATION_FAILURES)
            self.assertEqual(err.args,(expected,))
            self.assertEqual(wire.copy_failure(err),expected)
            self.assertEqual(vars(err),{'code':expected})
            self.assertNotEqual(rpc.last_passed_step,'turn-completed')
            self.assertIsNone(rpc.provider_policy_status)
        host.invoke.assert_not_called()
        args[-1].assert_not_called()

    def test_binding_valid_before_or_after_opening(self):
        s,i,o,p,a,c = sequence()
        for frames in ([s,i,o,p,a,c], [s,p,o,a,c], [s,i,i,p,o,a,c], [s,o,p,a,c]):
            self.exercise(frames)

    def test_no_notice_no_moderation_preserves_existing_contract(self):
        s,_,o,_,a,c = sequence()
        a['params']['item']['moderation'] = None
        c['params']['turn']['items'][0]['moderation'] = None
        self.exercise([s,o,a,c])

    def test_summary_cannot_hide_an_unfinished_or_repeated_answer(self):
        for phase, allowed in (('final_answer',True),('final_answer',False),(None,False)):
            start, hint, opened, decision, answer, end = sequence()
            if not allowed:
                for item in (opened['params']['item'],answer['params']['item'],
                             end['params']['turn']['items'][0]):
                    item.update(phase=phase,moderation=None)
            prefix = [start,hint,decision] if allowed else [start]
            first = [*prefix,opened,answer]
            self.exercise([*first,end])
            for next_phase in ('final_answer',None,'commentary'):
                extra = deepcopy(opened)
                extra['params']['item'].update(id='another',phase=next_phase)
                with self.subTest(phase=phase,allowed=allowed,next_phase=next_phase):
                    self.exercise([*first,extra,end],'order')
            self.exercise([*first,opened,end],'order')
            self.exercise([*first,answer,end],'conflict')
            self.exercise([*prefix,opened,opened,answer,end],'order')
            self.exercise([*prefix,opened,end],'final')
            self.exercise([*prefix,answer,end],'binding')
            other = deepcopy(opened)
            other['params']['item']['id'] = 'another'
            self.exercise([*prefix,opened,other,answer,end],'order')
            self.exercise([*prefix,other,answer,end],'binding')

    def test_no_notice_phase_switch_cannot_pair_an_answer(self):
        start,_,opened,_,answer,end = sequence()
        answer['params']['item']['moderation'] = None
        end['params']['turn']['items'][0]['moderation'] = None
        opened['params']['item']['phase'] = None
        self.exercise([start,opened,answer,end],'binding')
        self.exercise([start,opened,permission(),*sequence()[-2:]],'binding')

    def test_policy_cannot_arrive_before_start_after_answer_or_after_completion(self):
        s,i,o,p,a,c = sequence()
        self.exercise([i], 'order',before=True)
        for frames in ([i,s], [s,i,o,p,a,p,c], [s,i,o,p,a,c,i]):
            self.exercise(frames,'order')
        rpc = wire.Protocol(Mock(),Mock(),1)
        rpc.send = Mock()
        rpc.channel.read.return_value = i
        with self.assertRaisesRegex(RecordError,'moderation-order'):
            rpc._requirements(wire.read_requirements)

    def test_control_signals_stop_before_dispatch_but_content_is_not_policy(self):
        for key in ('safety_block','safety_recourse'):
            for location in ('params','turn','initial-item','status','item','summary','notice'):
                frames = sequence()
                p = frames[0]['params']
                turn = p['turn']
                first = {'type':'userMessage','id':'u'}
                turn['items'] = [first]
                status = {'type':'active'}
                frames.insert(1,event('thread/status/changed',status=status))
                records = {'params':p, 'turn':turn, 'initial-item':first, 'status':status,
                           'item':frames[-2]['params']['item'], 'summary':frames[-1]['params']['turn'],
                           'notice':frames[2]['params']['metadata']}
                records[location]['metadata'] = {'extension':[{key:False}]}
                with self.subTest(key=key,where=location):
                    self.exercise(frames,'restricted')
            frames = sequence()
            frames[0]['params']['turn']['items'] = [{'type':'userMessage','content':[{key:True}]}]
            self.exercise(frames)
            rpc = wire.Protocol(Mock(),Mock(),1000)
            rpc.send = Mock()
            rpc.channel.read.return_value = {'id':3,'result':{'turn':{'status':'inProgress',key:False}}}
            with self.assertRaisesRegex(RecordError,'moderation-restricted'):
                rpc.call('turn/start',{},ident=3)

    def test_thread_and_delta_control_fields_are_distinct_from_text(self):
        for key in ('safety_block','safety_recourse'):
            for extra in [event('thread/started',thread=dict(id=_THREAD,metadata={key:False})),
                          event('item/agentMessage/delta',turnId=_TURN,delta='ok',metadata={key:False})]:
                frames = sequence()
                frames.insert(1,extra)
                self.exercise(frames,'restricted')
            rpc = wire.Protocol(Mock(),Mock(),1000)
            rpc.send = Mock()
            rpc.channel.read.return_value = {'id':2,'result':{'thread':{'id':_THREAD,key:False}}}
            with self.assertRaisesRegex(RecordError,'moderation-restricted'):
                rpc.call('thread/start',{},ident=2)
            frames = sequence()
            frames.insert(1,event('item/agentMessage/delta',turnId=_TURN,delta=key))
            self.exercise(frames)

    def test_policy_frame_is_exactly_a_notification(self):
        s,i,*_ = sequence()
        params = i['params']
        for bad in [dict(i,id=3), dict(i,jsonrpc='2.0'), dict(i,extra=None),
                    dict(i,params=None), dict(i,params=dict(params,other=None)),
                    dict(i,params=dict(params,metadata=None)), dict(i,params={'metadata':{}}),
                    {k:v for k,v in i.items() if k!='emittedAtMs'},
                    *(dict(i,emittedAtMs=v) for v in (None,False,-1,2**63,1.0))]:
            self.exercise([s,bad],'envelope')

    def test_no_cross_thread_turn_or_reused_answer(self):
        s,i,o,p,a,c = sequence()
        for key in ('threadId','turnId'):
            for frame in (i,p):
                self.exercise([s,dict(frame,params=frame['params'] | {key:'foreign'})],'binding')
        for key in ('',False,0,'a/b','a'*129,'이름','unbound'):
            self.exercise([s,i,o,permission(item_id=key)],'binding')
        reused = event('item/started',turnId=_TURN,item=dict(type='reasoning',id=_ID))
        self.exercise([s,reused,p],'binding')
        self.exercise([s,i,permission(item_id='wrong'),o],'binding')

    def test_only_display_information_or_exact_permission(self):
        s,i,o,p,a,c = sequence()
        for hint in ({}, {'unknown':None},dict(_HINT,text=_TEXT),{'presentation':'other'}):
            self.exercise([s,notice(hint)],'unclassified-notice')
        self.exercise([s,notice(dict(_HINT,final_answer_moderation=None))],'mixed-notice')
        self.exercise([s,notice({'final_answer_moderation':None})],'decision-format')
        for kind in ('safety_block','safety_recourse'):
            for value in ({},None,False):
                self.exercise([s,notice(dict(_HINT,**{kind:value}))],'restricted')
        self.exercise([s,i,permission(moderated=True)],'restricted')
        for frame in (permission(moderated=0),permission(moderated=None),permission(note=_TEXT),
                      permission(display=None),
                      permission(display=dict(_DISPLAY,version=True)),
                      permission(display=dict(_DISPLAY,other=_TEXT))):
            self.exercise([s,i,frame],'decision-format')

    def test_notice_failures_keep_only_a_bounded_reason_and_prioritize_restrictions(self):
        s,i,o,p,a,c = sequence()
        self.exercise([s,notice({_TEXT:[0]*1025})],'metadata-limit')
        self.exercise([s,notice({_TEXT:{'safety_block':False},'final_answer_moderation':None})],
                      'restricted')
        o['params']['item']['moderation'] = dict(_ALLOW)
        self.exercise([s,i,o],'misplaced')
        o['params']['item']['moderation'] = dict(moderated=True)
        self.exercise([s,i,o],'restricted')

    def test_explicit_restriction_is_not_a_schema_or_display_error(self):
        for restricted in (dict(moderated=True,reason=_TEXT),
                           dict(display=dict(mode='hide',replacement={})),
                           dict(display=dict(mode='block',reason=_TEXT))):
            self.exercise([sequence()[0],notice(restricted)],'restricted')
            for where in ('notice','answer','summary'):
                frames = sequence()
                if where == 'notice':
                    frames[3] = notice(dict(final_answer_moderation=restricted,unknown=None))
                elif where == 'answer':
                    frames[4]['params']['item']['moderation'] = restricted
                else:
                    frames[5]['params']['turn']['items'][0]['moderation'] = restricted
                with self.subTest(where=where):
                    self.exercise(frames,'restricted')

    def test_absent_or_changed_null_answer_never_earns_a_status(self):
        s,_,o,_,a,c = sequence()
        a['params']['item']['moderation'] = None
        c['params']['turn']['items'][0]['moderation'] = None
        self.exercise([s,c],'final')
        self.exercise([s,o,a,dict(id=99,method='item/tool/call',params={})],'order')
        c['params']['turn']['items'][0]['text'] = 'replacement'
        self.exercise([s,o,a,c],'final')
        del a['params']['item']['moderation']
        self.exercise([s,o,a,c],'final')

    def test_no_later_decision_ambiguity_or_effect(self):
        s,i,o,p,a,c = sequence()
        for again in (p,permission(item_id='different'),i):
            self.exercise([s,i,p,again],'conflict')
        self.exercise([s,i,o,p,a,a,c],'conflict')
        self.exercise([s,i,p,dict(id=1,method='item/tool/call',params={})],'order')
        self.exercise([s,i,p,event('item/started',turnId=_TURN,item=dict(type='dynamicToolCall'))],'order')
        self.exercise([s,i,o,o],'order')

    def test_absent_decision_item_or_summary_never_grants_permission(self):
        s,i,o,p,a,c = sequence()
        self.exercise([s,i,o,a,c],'final')
        self.exercise([s,i,o,p,c],'final')
        self.exercise([s,i,p,a,c],'binding')
        self.exercise([s,o,a,c],'final')
        a['params']['item']['moderation'] = None
        self.exercise([s,i,o,a,c],'final')
        self.exercise([s,i,o,p,a,c],'shape')
        self.exercise([s,o,a,c],'misplaced')

    def test_only_matching_final_items_may_carry_empty_wellbeing_results(self):
        frames = sequence()
        frames[-2]['params']['item']['moderation']['promptWellbeingResults'] = None
        frames[-1]['params']['turn']['items'][0]['moderation']['promptWellbeingResults'] = None
        self.exercise(frames)
        for where in ('item', 'summary'):
            for value, reason in ((None,'conflict'), (False,'shape'), (0,'shape'), ([], 'shape'),
                                  ({},'shape'), ([{}],'shape')):
                frames = sequence()
                item = frames[-2]['params']['item'] if where == 'item' else frames[-1]['params']['turn']['items'][0]
                item['moderation']['promptWellbeingResults'] = value
                with self.subTest(where=where,value=value):
                    self.exercise(frames,reason)
        self.exercise([sequence()[0],permission(promptWellbeingResults=None)],'decision-format')
        frames = sequence()
        frames[-2]['params']['item']['moderation'].update(moderated=True,promptWellbeingResults=None)
        self.exercise(frames,'restricted')

    def test_final_decision_and_summary_use_exact_json_types_independently(self):
        for summary in (False,True):
            for override,reason in (({'moderated':0},'shape'),({'moderated':True},'restricted'),
                    ({'display':dict(_DISPLAY,version=True)},'shape'),
                    ({'display':dict(_DISPLAY,version=1.0)},'shape'),
                    ({'other':None},'shape')):
                frames = sequence()
                item = (frames[-1]['params']['turn']['items'][0] if summary
                        else frames[-2]['params']['item'])
                item['moderation'].update(override)
                self.exercise(frames,reason)

    def test_summary_cannot_hide_replace_or_repeat_the_final_message(self):
        for change,reason in (({'items':[]},'final'),({'itemsView':'other'},'final'),
                              ({'control':None},'envelope'),({'items':None},'final')):
            frames = sequence()
            frames[-1]['params']['turn'].update(change)
            self.exercise(frames,reason)
        for change,reason in (({'id':'other'},'binding'),({'text':'changed'},'conflict'),
                              ({'text':' '},'final'),({'phase':'commentary'},'final'),
                              ({'questions':[]},'final'),({'delivery':'async'},'final'),
                              ({'untrusted':None},'final')):
            frames = sequence()
            frames[-1]['params']['turn']['items'][0].update(change)
            self.exercise(frames,reason)
        frames = sequence()
        frames[-1]['params']['turn']['items'] *= 2
        self.exercise(frames,'final')

    def test_mismatched_lifecycle_stamps_and_extra_fields_are_refused(self):
        for index,change in ((2,{'startedAtMs':False}),(2,{'completedAtMs':10}),
                             (4,{'startedAtMs':9}),(4,{'completedAtMs':10})):
            frames = sequence()
            frames[index]['params']['item'].update(change)
            self.exercise(frames,'envelope')
        for index in (2,4,5):
            frames = sequence()
            frames[index]['params']['other'] = None
            self.exercise(frames,'envelope')
