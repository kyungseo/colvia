"""Mac Claude information-only extensions cannot carry protocol actions."""
import json
import unittest
from uuid import uuid4

from colvia.codec import RecordError
from colvia.platforms.darwin_claude_startup import ClaudeJsonLines, STARTUP_ERROR
from colvia.platforms.darwin_managed_policy import LOGIN_REQUIRED

SESSION = str(uuid4())
READY = dict(type='system',subtype='init')


def notice(subtype, **fields):
    return dict(type='system',subtype=subtype,session_id=SESSION,uuid=str(uuid4()),**fields)


def retry(**extra):
    return notice('api_retry',**(dict(attempt=1,max_retries=2,retry_delay_ms=5,
                  error='overloaded',error_status=529)|extra))


def wire(frame):
    return json.dumps(frame).encode()+b'\n'


class MacClaudeNoticeTests(unittest.TestCase):
    def lines(self, *, installed=True, existing_login=True):
        return ClaudeJsonLines(rate_limit_session=SESSION,existing_login=existing_login,
                               allow_information_extensions=installed)

    def test_known_extensions_and_empty_notice_discard_values(self):
        lines=self.lines()
        for frame in (notice('status',status='requesting',newField=91234567,extraToggle=True),
                      retry(newField=None), notice('some_future_notice'),
                      notice('information',level='info',written_at='2026-12-22T01:00:00.000Z')):
            lines.feed(wire(frame))
            self.assertIsNone(lines.pop())
        lines.feed(wire(READY))
        self.assertEqual(lines.pop(),READY)
        self.assertEqual(lines.notice_names(),['system.api_retry.newField','system.information',
                          'system.some_future_notice','system.status.extraToggle','system.status.newField'])
        self.assertNotIn('91234567',str(lines.notice_names()))

    def test_system_control_variations_cannot_become_display_metadata(self):
        for kind in ('credential_expired','background_tasks_changed','isMCPApproval','mcp_call','access_rejected'):
            for frame in (notice(kind),notice('status',status='requesting',**{kind:True})):
                with self.subTest(kind=kind),self.assertRaises(RecordError):
                    self.lines().feed(wire(frame)+wire(READY))
        lines=self.lines()
        lines.feed(wire(notice('telemetry',models={'claude-opus-5-6':{'count':2}}))+wire(READY))
        self.assertEqual(lines.pop(),READY)
        self.assertEqual(lines.notice_names(),['system.telemetry','system.telemetry.models'])

    def test_other_runtime_retains_exact_original_frame_contract(self):
        lines=self.lines(installed=False)
        with self.assertRaisesRegex(RecordError,STARTUP_ERROR):
            lines.feed(wire(notice('status',status='requesting',newField=1)))
        lines=self.lines(installed=False)
        row=notice('some_future_notice')
        lines.feed(wire(row))
        self.assertEqual(lines.pop(),row)
        self.assertEqual(lines.notice_names(),[])

    def test_system_extensions_are_inert_and_keep_only_names(self):
        lines=self.lines()
        for frame in (notice('status',status='requesting',user_message_uuid=SESSION),
                      notice('thinking_tokens',estimated_tokens=7,estimated_tokens_delta=1,
                             cumulative_dropped_tokens=120),
                      retry(precomputed=True),
                      notice('context_usage',duration_ms=300,messages_summarized=4,
                             model_usage_since_last_result={'samples':2})):
            lines.feed(wire(frame))
            self.assertIsNone(lines.pop())
        self.assertIn('system.status.user_message_uuid',lines.notice_names())
        self.assertIn('system.thinking_tokens.cumulative_dropped_tokens',lines.notice_names())
        self.assertIn('system.context_usage',lines.notice_names())
        self.assertIn('system.api_retry.precomputed',lines.notice_names())
        self.assertNotIn(SESSION,str(lines.notice_names()))
        for bad in (notice('permission_denied'),notice('context_usage',data={'tool_use':{}}),
                    notice('context_usage',request_id='1'),notice('account_changed')):
            with self.assertRaises(RecordError):
                self.lines().feed(wire(bad))

    def test_unsafe_added_field_shapes_and_control_names_refuse(self):
        cases=(
            {'newField':{'approval':True}},{'newField':[{'request_id':2}]},{'newField':'x'*4097},
            {'newField':2**64},{'newField':-1},{'newField':.5},
            {'approved':False},{'denied':True},{'execution_pending':True},{'execPending':True},
            {'displayApproved':False},{'unexpectedAction':None},{'halt':False},
            {'permissionGranted':True},{'authorization':None},{'newRequestId':1},
            {'tool_count':1},{'approval':False},{'policyVersion':2},{'isError':False},
            {'requiresConfirmation':True},{'executeNew':1},{"newGrant":True},
            {'accountid':1},{'newWork':True},{'result':None},{'a'*65:0},
            {f'newField{i}':i for i in range(17)},
        )
        for extra in cases:
            for row in (notice('status',status='requesting',**extra),retry(**extra)):
                with self.subTest(subtype=row['subtype'],fields=list(extra)):
                    lines=self.lines()
                    with self.assertRaisesRegex(RecordError,STARTUP_ERROR):
                        lines.feed(wire(row)+wire(READY))
                    self.assertEqual(lines.notice_names(),[])
                    with self.assertRaisesRegex(RecordError,'protocol_refused'):
                        lines.pop()

    def test_unknown_empty_notice_requires_bound_identity_and_information_shape(self):
        rows=(
            dict(notice('some_future_notice'),session_id=str(uuid4())),
            dict(notice('some_future_notice'),uuid='x'*36),
            dict(notice('some_future_notice'),uuid=SESSION),
            dict(notice('some_future_notice'),written_at='2026-02-30T01:00:00.000Z'),
            notice('denied_notice'), notice('execution_pending_notice'), notice('info_approved'),
            notice('some_future_notice',level='error'),
            notice('some_future_notice',message='x'*4097),
            notice('some_future_notice',payload={'permission':True}),
            notice('some_future_notice',result=1),
            notice('some_future_notice',request_id='x'),
        )
        for row in rows:
            with self.subTest(fields=list(row)):
                lines=self.lines()
                with self.assertRaisesRegex(RecordError,STARTUP_ERROR):
                    lines.feed(wire(row))
                self.assertEqual(lines.notice_names(),[])

    def test_retry_errors_status_changes_and_compaction_not_relaxed(self):
        for row in (
            notice('status',status='failed',newField=1),
            retry(attempt=3,newField=1),
            retry(error='authorization_failed',error_status=403,newField=1),
            notice('thinking_tokens',estimated_tokens=-1,estimated_tokens_delta=1,newField=1),
            notice('status',status='compacting',newField=1),
        ):
            with self.subTest(subtype=row['subtype']):
                lines=self.lines()
                with self.assertRaisesRegex(RecordError,STARTUP_ERROR):
                    lines.feed(wire(row))
        lines=self.lines()
        with self.assertRaisesRegex(RecordError,LOGIN_REQUIRED):
            lines.feed(wire(retry(error='authentication_failed',error_status=401,newField=1)))
        lines=self.lines()
        lines.feed(wire(notice('status',status='compacting')))
        with self.assertRaisesRegex(RecordError,STARTUP_ERROR):
            lines.feed(wire(notice('some_future_notice')))

    def test_prior_notice_evidence_keeps_only_names_when_later_frame_refuses(self):
        lines=self.lines()
        lines.feed(wire(notice('status',status='requesting',newField=1234567)))
        self.assertIsNone(lines.pop())
        with self.assertRaisesRegex(RecordError,STARTUP_ERROR):
            lines.feed(wire(notice('status',status='requesting',approval='synthetic-private-value')))
        self.assertEqual(lines.notice_names(),['system.status.newField'])
        self.assertNotIn('synthetic-private-value',str(lines.notice_names()))
        with self.assertRaisesRegex(RecordError,'protocol_refused'):
            lines.pop()

    def test_name_storage_is_bounded_across_many_information_frames(self):
        lines=self.lines()
        for i in range(80):
            lines.feed(wire(notice(f'info_{i}')))
            self.assertIsNone(lines.pop())
        lines.feed(wire(READY))
        self.assertEqual(lines.pop(),READY)
        self.assertEqual(len(lines.notice_names()),16)
        self.assertEqual(set(lines.notice_names()),{f'system.info_{i}' for i in range(16)})
