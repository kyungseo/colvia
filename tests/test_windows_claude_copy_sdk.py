"""Replay the dedicated Windows copy pipe without launching a provider."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from colvia.codec import RecordError, canonical_bytes
from colvia.platforms.pptx_pseudonym_driver import PptxDriver
from colvia.platforms.windows_claude_copy_sdk import run_copy
from colvia.platforms.windows_pseudonym_work import open_pseudonym_work
from colvia.pseudonym_intake import LOCATOR, REVIEW_POSITIONS
from test_pseudonym_work_reads import Fixture, IDS, INITIAL, LONG, SHORT


SESSION = '88a235dd-3354-49fb-92cf-09ecc75db116'
CWD = r'C:\Synthetic\Empty'
VERSION = '2.1.353'
GOAL = 'Summarize the public requirement for Example B.'
RESULT = 'The synthetic check must pass.\n'
NAMES = ('prepare_copy', 'edit_copy', 'read_result')
PREFIX = 'mcp__colvia__'
SERVER = dict(name='colvia', source='sdk', status='connected')


def digest(data):
    return sha256(data).hexdigest()


def rpc(ident, method, params):
    message = dict(jsonrpc='2.0', method=method, params=params)
    if method != 'notifications/initialized':
        message['id'] = ident
    return dict(type='control_request', request_id='rpc-'+str(ident),
                request=dict(subtype='mcp_message', server_name='colvia', message=message))


def call(ident, name, **arguments):
    permit = dict(type='control_request', request_id='permit-'+str(ident),
                  request=dict(subtype='can_use_tool', tool_name=PREFIX+name,
                               input=deepcopy(arguments), tool_use_id='tool-'+str(ident)))
    return [permit, rpc(ident, 'tools/call', dict(name=name, arguments=arguments))]


def startup():
    return [
        rpc(0, 'initialize', {'protocolVersion': '2025-06-18'}),
        rpc(1, 'notifications/initialized', {}),
        rpc(2, 'tools/list', {}),
        dict(type='control_response', response=dict(subtype='success', request_id='init',
             response=dict(current_permission_mode='manual', claude_code_version=VERSION))),
        dict(type='system', subtype='init', session_id=SESSION, cwd=CWD,
             claude_code_version=VERSION, permissionMode='default', plugins=[], skills=[],
             mcp_servers=[SERVER.copy()], tools=[PREFIX+name for name in NAMES]),
    ]


def terminal():
    return dict(type='result', session_id=SESSION, subtype='success', is_error=False,
                permission_denials=[], result='Done', usage=dict(output_tokens=17), stop_reason='end_turn')


def payload(frame):
    content = frame['response']['response']['mcp_response']['result']['content']
    return json.loads(content[0]['text'])


class Wire:
    def __init__(self, rows):
        self.rows = iter(rows)
        self.output = []
        self.fail_at = None

    def read(self):
        row = next(self.rows, None)
        return row() if callable(row) else row

    def write(self, frame):
        if len(self.output) == self.fail_at:
            raise BrokenPipeError
        self.output.append(json.loads(json.dumps(frame)))


class WindowsCopySdkTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        root = Path(folder).resolve()
        self.path = root / 'proposal.md'
        self.path.write_bytes(INITIAL)
        self.fixture = Fixture(root, self.path, self.path.read_bytes, source=SHORT)
        self.work = self.fixture.work
        self.prepare = call(3, 'prepare_copy')
        self.edit = call(4, 'edit_copy', markdown=RESULT)
        self.read = call(5, 'read_result', sha256=digest(RESULT.encode()))

    def drive(self, rows, *, session=SESSION, fail_at=None):
        self.wire = Wire(rows)
        self.wire.fail_at = fail_at
        return run_copy(self.wire, self.work, self.fixture.files, self.path, session, CWD, VERSION, GOAL)

    def test_progress_during_edit_is_not_another_permission_or_an_edit(self):
        def event(subtype, **fields):
            return dict(type='system', session_id=SESSION, subtype=subtype, **fields)
        notes = [
            event('thinking_tokens', estimated_tokens=140, estimated_tokens_delta=70),
            event('api_retry', attempt=1, max_retries=10, retry_delay_ms=500,
                  error='overloaded', error_status=529),
            event('status', status='compacting'),
            event('compact_boundary', compact_metadata=dict(trigger='auto', pre_tokens=1500, post_tokens=200)),
            event('status', status=None, compact_result='success'),
            event('display_count', count=2),
        ]
        result = self.drive(startup()+self.prepare+self.edit[:1]+notes+self.edit[1:]+self.read+[terminal()])
        self.assertEqual(result['edit_sha256'], digest(RESULT.encode()))
        self.assertEqual(self.path.read_bytes(), RESULT.encode())
        self.assertEqual(sum(f['type'] == 'user' for f in self.wire.output), 1)

    def test_progress_bursts_do_not_spend_the_control_budget(self):
        notice = dict(type='system', session_id=SESSION, subtype='thinking_tokens',
                      estimated_tokens=1, estimated_tokens_delta=1)
        result = self.drive(startup()+self.prepare+[notice]*4097+self.edit+self.read+[terminal()])
        self.assertEqual(result['edit_sha256'], digest(RESULT.encode()))
        self.assertEqual(sum(row['type'] == 'user' for row in self.wire.output), 1)

    def test_progress_budget_still_stops_a_runaway_stream(self):
        from unittest.mock import patch
        notice = dict(type='system', session_id=SESSION, subtype='thinking_tokens',
                      estimated_tokens=1, estimated_tokens_delta=1)
        with patch('colvia.platforms.windows_claude_copy_sdk._MAX_PROGRESS_ROWS', 2), self.assertRaises(RecordError):
            self.drive(startup()+[notice]*3+self.prepare+self.edit+self.read+[terminal()])
        self.assertIsNone(self.work.delivered)
        self.assertEqual(self.path.read_bytes(), INITIAL)

    def test_progress_cannot_replace_init_or_open_a_control_channel(self):
        notice = dict(type='system', session_id=SESSION, subtype='thinking_tokens',
                      estimated_tokens=1, estimated_tokens_delta=1)
        with self.assertRaises(RecordError):
            self.drive(startup()[:-1]+[notice]+startup()[-1:]+self.prepare+self.edit+self.read+[terminal()])
        for extra in ({'session_id':'another'}, {'sessionId':'wrong'}, {'isReplay': True},
                      {'subtype':'init'}, {'subtype':'hook_started'}, {'estimated_tokens': True},
                      {'permission_denied':False}, {'meta':{'tools':[]}}, {'level':'warning'},
                      {'subtype':'status', 'status':None, 'compact_result':'failed'},
                      {'subtype':'compact_boundary', 'compact_metadata':{'trigger':'manual'}}):
            with self.subTest(fields=extra), self.assertRaises(RecordError):
                self.drive(startup()+[dict(notice, **extra)]+self.prepare+self.edit+self.read+[terminal()])
        with self.assertRaises(RecordError):
            self.drive(startup()+[notice, terminal()])
        self.assertIsNone(self.work.delivered)
        self.assertEqual(self.path.read_bytes(), INITIAL)

    def test_rejected_usage_and_expired_credentials_are_not_tool_failures(self):
        login = 'scoped-git-claude-copy-login-expired'
        limit = 'scoped-git-claude-usage-limited'
        cases = [(login, dict(type='system', subtype='api_retry', error='authentication_failed',
                              error_status=401, attempt=1, max_retries=4, retry_delay_ms=500)),
                 (login, dict(type='assistant', isApiErrorMessage=True, api_error_status=401)),
                 (login, dict(type='assistant', error='authentication_failed')),
                 (limit, dict(type='assistant', error='rate_limit')),
                 (limit, dict(type='result', is_error=True, error='rate_limit')),
                 (limit, dict(type='rate_limit_event', rate_limit_info={'status':'rejected'}))]
        for code, row in cases:
            with self.subTest(row=row):
                with self.assertRaises(RecordError) as denied:
                    self.drive(startup()+[dict(row, session_id=SESSION)])
                self.assertEqual(denied.exception.code, code)
                with self.assertRaises(RecordError) as unrelated:
                    self.drive(startup()+[dict(row, session_id='other')])
                self.assertNotEqual(unrelated.exception.code, code)
        self.assertIsNone(self.work.delivered)
        self.assertEqual(self.path.read_bytes(), INITIAL)

    def test_registered_session_one_prompt_and_exact_visibility(self):
        rows = startup()
        # The host response can arrive before the SDK finishes discovery.
        rows.insert(0, rows.pop(3))
        rows.append(dict(type='rate_limit_event', session_id=SESSION, rate_limit_info={'status':'allowed'}))
        rows.append(dict(type='assistant', session_id=SESSION, message=dict(role='assistant', content=[
            dict(type='tool_use', name=PREFIX+'prepare_copy', input={}, id='tool-3')])))
        rows.extend(self.prepare)
        rows.append(dict(type='user', session_id=SESSION, message=dict(role='user', content=[
            dict(type='tool_result', tool_use_id='tool-3', content='Approved response')])))
        receipt = self.drive(rows+self.edit+self.read+[terminal()])
        self.assertEqual(receipt, dict(grant_sha256=self.work.commitment, copy_sha256=digest(SHORT.encode()),
                                       edit_sha256=digest(RESULT.encode())))
        self.assertEqual(self.path.read_bytes(), RESULT.encode())
        frames = self.wire.output
        self.assertEqual(frames[0]['request'], dict(subtype='initialize', hooks=None, sdkMcpServers=['colvia']))
        self.assertEqual([frame['type'] for frame in frames].count('user'), 1)
        schemas = frames[4]['response']['response']['mcp_response']['result']['tools']
        self.assertEqual({s['name'] for s in schemas}, set(NAMES))
        for tool in schemas:
            schema = tool['inputSchema']
            self.assertFalse(schema['additionalProperties'])
            self.assertFalse(IDS.keys() & schema['properties'].keys())
        for hidden in (GOAL, self.path.name, SHORT, *IDS.values()):
            self.assertNotIn(hidden, str(frames[:6]))
        for hidden in ('Private fixture name', 'Synthetic original cannot leave the host.', INITIAL.decode()):
            self.assertNotIn(hidden, str(frames))
        self.assertEqual((payload(frames[6])['task'], payload(frames[6])['markdown']), (GOAL, SHORT))
        self.assertEqual(payload(frames[10])['markdown'], RESULT)
        for i, request in zip((5, 7, 9), (self.prepare[0], self.edit[0], self.read[0])):
            self.assertEqual(frames[i]['response']['response'],
                             dict(behavior='allow', updatedInput=request['request']['input']))

    def test_no_task_or_copy_before_the_entire_verified_init(self):
        for field, wrong in [('type','user'), ('subtype','changed'), ('session_id','other'),
                             ('sessionId','other'), ('cwd',CWD+'a'), ('claude_code_version','different'),
                             ('apiKeySource','environment'), ('permissionMode','auto'), ('plugins',[{}]),
                             ('skills',['extra']), ('mcp_servers',[]), ('mcp_servers',[SERVER,SERVER]),
                             ('mcp_servers',[dict(SERVER,source='local')]), ('tools',['Read']*3),
                             ('tools',[PREFIX+'prepare_copy']*3), ('tools',[{}, None, '']),
                             ('tools',startup()[-1]['tools']+['PowerShell'])] + [(k,None) for k in startup()[-1]]:
            rows = startup()
            rows[-1][field] = wrong
            with self.subTest(field=field), self.assertRaises(RecordError):
                self.drive(rows+self.prepare)
            for hidden in (GOAL, self.path.name, SHORT, *IDS.values()):
                self.assertNotIn(hidden, str(self.wire.output))
        self.fixture.driver.prepare.assert_not_called()

    def test_incomplete_or_repeated_startup_cannot_invoke_the_host(self):
        init, notice, listing, answer, inventory = startup()
        for rows in ([answer, inventory], [init, listing], [init, notice, answer, inventory],
                     [init, notice, listing, inventory], [init, init], [answer, answer],
                     startup()+[inventory], startup()[:-1], [dict(answer, response=[])],
                     [dict(answer, response=dict(answer['response'],request_id='wrong'))],
                     [dict(answer, response=dict(answer['response'],response=dict(current_permission_mode='auto')))]):
            with self.subTest(count=len(rows)), self.assertRaises(RecordError):
                self.drive(rows+self.prepare)
        self.fixture.driver.prepare.assert_not_called()

    def test_no_path_or_identity_substitution_or_unpermitted_calls(self):
        bad = [call(3, 'Read'), call(3, 'prepare_copy', part=True), call(3, 'prepare_copy', part=2),
               call(3, 'prepare_copy', file_path='../original.md'), self.edit, self.read,
               self.prepare[1:], self.prepare[:1]*2, self.prepare[:1]+self.edit[1:]]
        for key, value in IDS.items():
            bad.append(call(3, 'prepare_copy', **{key: value}))
        for rows in bad:
            with self.subTest(rows=rows), self.assertRaises(RecordError):
                self.drive(startup()+rows)
            self.assertIsNone(self.work.delivered)
        self.fixture.driver.prepare.assert_not_called()
        self.assertEqual(self.path.read_bytes(), INITIAL)

    def test_request_and_rpc_id_replay_and_invalid_types(self):
        for key, values in [('request_id', [False, 2, [], '', 'rpc-0']), ('id', [False, None, [], {}, 2]),
                            ('jsonrpc', ['1.0']), ('method', ['resources/read', None]), ('params', [[]])]:
            for value in values:
                rows = deepcopy(self.prepare)
                obj = rows[1] if key == 'request_id' else rows[1]['request']['message']
                obj[key] = value
                with self.subTest(key=key, value=value), self.assertRaises(RecordError):
                    self.drive(startup()+rows)
        self.fixture.driver.prepare.assert_not_called()

    def test_only_a_flushed_ready_response_allows_edits(self):
        with self.assertRaises(BrokenPipeError):
            self.drive(startup()+self.prepare+self.edit, fail_at=6)
        self.assertIsNone(self.work.delivered)
        self.assertEqual(self.path.read_bytes(), INITIAL)

    def test_pending_review_never_discloses_the_goal(self):
        self.fixture.driver.prepare.return_value = None
        with self.assertRaises(RecordError):
            self.drive(startup()+self.prepare+self.edit)
        self.assertEqual(payload(self.wire.output[-1]), {'status':'pending_review'})
        self.assertNotIn(GOAL, str(self.wire.output))

    def test_unsafe_goal_refused_before_delivery(self):
        self.fixture.driver.safe_for_agent = lambda text: text != GOAL
        with self.assertRaises(RecordError):
            self.drive(startup()+self.prepare)
        self.assertNotIn(GOAL, str(self.wire.output))
        self.fixture.driver.prepare.assert_not_called()

    def test_recheck_approval_between_permission_and_actual_edit(self):
        def revoke():
            self.fixture.revoked = True
            return self.edit[1]
        with self.assertRaises(RecordError):
            self.drive(startup()+self.prepare+[self.edit[0],revoke])
        self.assertEqual(self.path.read_bytes(), INITIAL)

    def test_cannot_replace_the_permission_input(self):
        self.edit[1]['request']['message']['params']['arguments']['markdown'] = 'Changed'
        with self.assertRaises(RecordError):
            self.drive(startup()+self.prepare+self.edit+self.read+[terminal()])
        self.assertEqual(self.path.read_bytes(), INITIAL)

    def test_messages_and_early_success_are_not_readback(self):
        fake = dict(type='assistant', session_id=SESSION,
                    message=dict(role='assistant',content=[dict(type='text',text='Verified.')]))
        with self.assertRaises(RecordError):
            self.drive(startup()+self.prepare+self.edit+[fake,terminal()])

    def test_result_after_a_later_edit_must_be_read_again(self):
        second = call(6, 'edit_copy', old_text='must', markdown='should',
                      before_sha256=digest(RESULT.encode()))
        with self.assertRaises(RecordError):
            self.drive(startup()+self.prepare+self.edit+self.read+second+[terminal()])
        self.assertIn('should', self.path.read_text())

    def test_missing_or_invalid_terminal_does_not_finish(self):
        for change in (dict(session_id='wrong'), dict(subtype='failure'), dict(is_error=True),
                       dict(stop_reason='max_tokens'), dict(usage=dict(output_tokens=True)),
                       dict(usage=dict(output_tokens=0)), dict(usage=None), dict(permission_denials=[{}]),
                       dict(parent_tool_use_id='outside'), dict(agent_id='other'), dict(isApiErrorMessage=True)):
            with self.subTest(change=change):
                trial = type(self)()
                self.addCleanup(trial.doCleanups)
                trial.setUp()
                with self.assertRaises(RecordError):
                    trial.drive(startup()+self.prepare+self.edit+self.read+[dict(terminal(), **change)])

    def test_readback_cannot_hide_a_handoff_change(self):
        def drift():
            self.path.write_bytes(b'Changed after readback.')
            return terminal()
        with self.assertRaises(RecordError):
            self.drive(startup()+self.prepare+self.edit+self.read+[drift])

    def test_segmented_copy_can_repeat_and_edit_without_another_task(self):
        self.fixture.driver.prepare.return_value = LONG
        receipt = self.drive(startup()+self.prepare+call(6, 'prepare_copy', part=2)+
                             call(7, 'prepare_copy', part=1)+self.edit+self.read+[terminal()])
        responses = [payload(self.wire.output[i]) for i in (6, 8, 10)]
        self.assertGreater(responses[0]['parts'], 1)
        self.assertEqual(responses[0]['markdown'], responses[2]['markdown'])
        self.assertEqual([value.get('task') for value in responses], [GOAL, None, None])
        self.assertTrue(LONG.startswith(responses[0]['markdown']+responses[1]['markdown']))
        self.assertEqual(receipt['copy_sha256'], digest(LONG.encode()))
        self.fixture.driver.prepare.assert_called_once_with()

    def prior(self, confirmed=True):
        f = self.fixture
        names = {'Person B':'홍가람'}
        source = '담당자 | 홍가람\n요금제 | 기본\n비밀번호: SyntheticValue83\n문의 alpha@example.test\n'
        prior = 'Person B 담당 문서의 요금제는 기본입니다.\n'.encode()
        self.path.write_bytes(prior)
        f.document.write_bytes(source.encode())
        grant = dict(f.grant, source_sha256=digest(source.encode()), names_sha256=digest(canonical_bytes(names)))
        body = canonical_bytes(grant)
        commitment = digest(body)
        root = f.authority/'pseudonym-work'/commitment
        f.files.create_directory(root)
        for name, raw in [('grant.json',body), (LOCATOR,canonical_bytes(str(f.document))),
                          ('source.pptx',source.encode()), ('names.json',canonical_bytes(names))]:
            f.files.create(root/name,raw)
        driver = PptxDriver(source.encode(), names, f.checkpoint, source_type='.md',
                            manual_review=True, owner_confirm=lambda d:((),d.preview()))
        copy = driver.prepare()
        plan = SimpleNamespace(ref=object(), payload=dict(f.work.plan.payload,pseudonym_grant=commitment,title=GOAL))
        service = f.work.service
        service.input_bytes = lambda _: {}
        service.requires_pseudonym_owner_review = True
        service.pseudonym_owner_review = (plan.ref, driver, (digest(prior),None,digest(copy.encode())) if confirmed else None)
        self.work = self.enterContext(open_pseudonym_work(service, plan, f.checkpoint, self.path.read_bytes, None))
        return root, driver, prior

    def test_confirmed_previous_review_and_local_restoration(self):
        root, driver, prior = self.prior()
        current = prior.decode().replace('기본입니다.', '기본으로 확인됩니다.')
        read = call(4, 'read_result', sha256=digest(prior))
        edit = call(5, 'edit_copy', old_text='기본입니다.', markdown='기본으로 확인됩니다.',
                    before_sha256=digest(prior))
        receipt = self.drive(startup()+self.prepare+read+edit+
                             call(6, 'read_result', sha256=digest(current.encode()))+[terminal()])
        ready = payload(self.wire.output[6])
        self.assertEqual(ready['markdown'], '담당자 | Person B\n요금제 | 기본\n비밀번호: 〔가림〕\n문의 〔가림〕\n')
        self.assertEqual(ready['previous_result_sha256'], digest(prior))
        self.assertEqual(payload(self.wire.output[8])['markdown'].encode(), prior)
        self.assertEqual(receipt['edit_sha256'], digest(current.encode()))
        self.assertEqual(driver.restore(current).decode(), '홍가람 담당 문서의 요금제는 기본으로 확인됩니다.\n')
        self.assertEqual(self.fixture.document.read_bytes(), (root/'source.pptx').read_bytes())
        for hidden in ('홍가람', 'SyntheticValue83', 'alpha@example.test'):
            self.assertNotIn(hidden, str(self.wire.output))

    def test_known_previous_hash_is_not_consent(self):
        _, _, prior = self.prior(False)
        with self.assertRaises(RecordError):
            self.drive(startup()+self.prepare+call(4, 'read_result', sha256=digest(prior)))
        self.assertNotIn('previous_result_sha256', payload(self.wire.output[6]))
        self.assertEqual(self.path.read_bytes(), prior)

    def test_selected_masks_rechecked_before_prior_read(self):
        root, _, prior = self.prior()
        read = call(4, 'read_result', sha256=digest(prior))
        def drift():
            self.fixture.files.create(root/REVIEW_POSITIONS, b'changed')
            return read[1]
        with self.assertRaises(RecordError):
            self.drive(startup()+self.prepare+[read[0],drift])
        self.assertEqual(self.path.read_bytes(), prior)

    def test_unknown_session_or_scope_never_gets_a_permission_reply(self):
        for session in (None, 'not-uuid', SESSION.upper(), '00000000-0000-0000-0000-000000000000'):
            with self.subTest(session=session), self.assertRaises(RecordError):
                self.drive(startup(), session=session)
            self.assertEqual(self.wire.output, [])
        for changes in (dict(agent_id='other'), dict(tool_use_id=[]), dict(session_id='other'),
                        dict(copy_id=IDS['copy_id']), dict(input=[]), dict(tool_name=123)):
            bad = deepcopy(self.prepare[0])
            bad['request'].update(changes)
            with self.subTest(changes=changes), self.assertRaises(RecordError):
                self.drive(startup()+[bad])
            self.assertEqual(len(self.wire.output), 5)

    def test_same_permission_use_cannot_be_replayed_as_an_edit(self):
        self.edit[0]['request']['tool_use_id'] = self.prepare[0]['request']['tool_use_id']
        with self.assertRaises(RecordError):
            self.drive(startup()+self.prepare+self.edit+self.read+[terminal()])
        self.assertEqual(self.path.read_bytes(), INITIAL)

    def test_source_drift_after_delivery_stops_the_edit(self):
        def change():
            self.fixture.document.write_bytes(b'Another original.')
            return self.edit[0]
        with self.assertRaises(RecordError):
            self.drive(startup()+self.prepare+[change,self.edit[1]])
        self.assertEqual(self.path.read_bytes(), INITIAL)

    def test_reviewed_hidden_value_cannot_be_inserted(self):
        _, _, prior = self.prior()
        with self.assertRaises(RecordError):
            self.drive(startup()+self.prepare+call(4, 'edit_copy', markdown='Do not print SyntheticValue83.'))
        self.assertEqual(self.path.read_bytes(), prior)

    def test_pending_or_unexpected_tool_messages_cannot_finish(self):
        for name in ('Read', PREFIX+'edit_copy'):
            fake = dict(type='assistant', session_id=SESSION, message=dict(role='assistant',content=[
                dict(type='tool_use', name=name, input={}, id='tool-late')]))
            with self.subTest(name=name):
                trial = type(self)()
                self.addCleanup(trial.doCleanups)
                trial.setUp()
                with self.assertRaises(RecordError):
                    trial.drive(startup()+self.prepare+self.edit+self.read+[fake,terminal()])

    def test_terminal_after_permission_without_call_is_not_accepted(self):
        extra = call(9, 'read_result', sha256=digest(RESULT.encode()))
        with self.assertRaises(RecordError):
            self.drive(startup()+self.prepare+self.edit+self.read+[extra[0],terminal()])
