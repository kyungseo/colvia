"""Cross-check native admission, approved file reads and plan confirmation."""
from dataclasses import replace
from itertools import combinations
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from colvia.codec import RecordError
from colvia.platforms import windows_codex_scoped_startup as scope
from colvia.platforms.windows_codex_edit_calls import FileEditCalls
from colvia.platforms.windows_codex_file_editor import EDIT_TOOL, NAMESPACE_TOOL, NamespacePlanReceipt
from colvia.platforms.windows_codex_namespace_plan import NamespacePlan, NamespacePlanCalls
from colvia.platforms.windows_codex_native_observer import AppliedToolPolicy, NativeToolOutcome
from colvia.platforms.windows_codex_owned_check import ApprovedCheck, OwnedCheckCalls, TOOL
from colvia.platforms.windows_codex_reference_calls import ReferenceReadCalls

from test_protected_host_integration import configured_scope
import test_windows_codex_arm64_file_worker as fx

CHECK = {'check_id': 'probe'}
REFERENCE = {'file_id': 'approved-reference-1'}
PLAN = {'plan_id': 'd' * 64}


class CheckOrderTests(TestCase):
    def setup_calls(self, *, plan=False, owned=True, with_reference=True):
        self.sent = {}
        self.channel = SimpleNamespace(work_progress={}, thread_id=fx.THREAD, work_turn_id=fx.TURN,
            _send=lambda frame: self.sent.update({frame['id']: frame['result']['contentItems']}))
        root = Path('editing')
        self.launch = launch = SimpleNamespace(edit=root, writes=(root/'target.md',), file_worker=True,
            pseudonym=False, tool_namespace=None if owned else 'colvia', work_sha256='a'*64,
            manifest_sha256='b'*64, namespace_plan_sha256=PLAN['plan_id'], digest=lambda:'c'*64)
        self.read = Mock(return_value=fx.INITIAL)
        digest = fx.digest(fx.INITIAL)
        if plan:
            self.proof = SimpleNamespace(launch=launch, marker=root/'marker', initial=b'pending',
                verify_projection=lambda:'e'*64, current_marker=Mock(), postimages={'target.md':digest})

            def confirm(before, body, *, authorize_input, binding):
                authorize_input()
                return NamespacePlanReceipt(before, fx.digest(body), 'f'*64, fx.CHILD, fx.TOKEN, binding.digest())

            edits = NamespacePlanCalls(self.channel, fx.THREAD, self.proof, SimpleNamespace(apply=confirm),
                                       tool_namespace=launch.tool_namespace)
        else:
            edits = FileEditCalls(self.channel, fx.THREAD, launch.writes[0], self.read, None,
                                  namespace=launch.tool_namespace, preimage_sha256=digest)
        if with_reference:
            refs = {REFERENCE['file_id']: (root/'reference.md', digest)}
            edits = ReferenceReadCalls(self.channel, fx.THREAD, launch, refs, self.read, edits)
        if owned:
            def execute(channel, dispatch):
                policy = AppliedToolPolicy(dispatch, fx.CHILD, 'owned-shell', 'mxc', '1'*64, 'f'*64, 'f'*64, 'e'*64)
                return policy, NativeToolOutcome(dispatch, fx.CHILD, '2'*64, True), object()

            self.watch = Mock()
            self.check = ApprovedCheck('probe', launch.work_sha256, launch.manifest_sha256,
                                       'e'*64, 'f'*64, Mock(side_effect=execute))
            edits = OwnedCheckCalls(self.channel, fx.THREAD, launch, '4'*64, self.check, edits, self.watch)
        self.calls = edits

    def step(self, phase, tool, call, args, request=None):
        frame = fx.request(tool, call, args)
        if request is not None:
            frame['id'] = request
        frame['params']['namespace'] = self.launch.tool_namespace
        if phase == 1:
            return self.calls.request(frame, fx.TURN)
        done = phase == 2
        result = self.sent[frame['id']] if done else None
        item = fx.notification(tool, call, args, done=done, result=result)
        item['namespace'] = self.launch.tool_namespace
        self.calls.notification('item/completed' if done else 'item/started', item)

    def finish(self, *args):
        for phase in range(3):
            self.step(phase, *args)

    def test_all_check_read_interleavings(self):
        for positions in combinations(range(6), 3):
            for args, refs in ((REFERENCE, True), (fx.INPUT, False), (fx.INPUT, True)):
                with self.subTest(check=positions, file=args, references=refs):
                    self.setup_calls(with_reference=refs)
                    phases = iter(range(3)), iter(range(3))
                    for index in range(6):
                        operation = int(index not in positions)
                        self.step(next(phases[operation]), *((TOOL, 'check', CHECK),
                                                            (fx.READ, 'read', args))[operation])
                    self.assertFalse(self.calls.pending)
                    self.assertEqual(len(self.calls.claims()), 1)
                    self.watch.bind_owned_check.assert_called_once()
                    self.assertEqual(self.sent['read-request'][-1]['text'], fx.INITIAL.decode())
                    self.read.assert_called_once_with(self.launch.edit/(
                        'reference.md' if args == REFERENCE else 'target.md'))

    def test_call_and_request_collisions_in_both_orders(self):
        for first, second in (((TOOL, CHECK), (fx.READ, REFERENCE)), ((fx.READ, REFERENCE), (TOOL, CHECK))):
            for request in (0, 'zero'):
                self.setup_calls()
                self.finish(first[0], 'first', first[1], request)
                with self.assertRaises(RecordError):
                    self.step(0, second[0], 'first', second[1])
                self.step(0, second[0], 'second', second[1])
                with self.assertRaises(RecordError):
                    self.step(1, second[0], 'second', second[1], request)
                self.assertEqual(list(self.sent), [request])
        self.setup_calls()
        self.finish(fx.READ, 'read', REFERENCE, 1)
        self.finish(TOOL, 'check', CHECK, '1')
        self.assertEqual(len(self.sent), 2)

    def test_wrong_hash_and_unapproved_read_never_send_content(self):
        for args in (REFERENCE, fx.INPUT):
            self.setup_calls()
            self.step(0, fx.READ, 'read', args)
            self.read.return_value = fx.CHANGED
            with self.assertRaises(RecordError):
                self.step(1, fx.READ, 'read', args)
            self.assertFalse(self.sent)
        self.setup_calls()
        with self.assertRaises(RecordError):
            self.step(0, fx.READ, 'read', {'file_id':'unapproved'})
        self.read.assert_not_called()

    def test_bad_check_or_late_read_never_supplies_completion_evidence(self):
        self.setup_calls()
        self.finish(fx.READ, 'read', REFERENCE)
        self.step(0, TOOL, 'check', CHECK)
        self.check.execute.side_effect = lambda *_: (None, None, None)
        with self.assertRaises(RecordError):
            self.step(1, TOOL, 'check', CHECK)
        self.watch.bind_owned_check.assert_not_called()
        self.assertNotIn('check-request', self.sent)
        with self.assertRaises(RecordError):
            self.calls.postimages()
        self.setup_calls()
        self.step(0, fx.READ, 'read', fx.INPUT)
        self.step(1, fx.READ, 'read', fx.INPUT)
        self.finish(TOOL, 'check', CHECK)
        with self.assertRaises(RecordError):
            self.calls.postimages()
        self.assertEqual(self.channel.work_check, 'approved-file-turn-pending')
        self.sent['read-request'] = self.sent['check-request']
        with self.assertRaises(RecordError):
            self.step(2, fx.READ, 'read', fx.INPUT)

    def test_only_approved_reads_before_check_completion(self):
        for tool, args in ((EDIT_TOOL, fx.INPUT), ('prepare_copy', {}), ('read_result', {}),
                           (NAMESPACE_TOOL, PLAN), (EDIT_TOOL, REFERENCE)):
            for count in range(3):
                self.setup_calls(plan=tool == NAMESPACE_TOOL)
                for phase in range(count):
                    self.step(phase, TOOL, 'check', CHECK)
                for phase in (0, 1):
                    with self.assertRaisesRegex(RecordError, 'owned-check-unproven'):
                        self.step(phase, tool, 'other', args)
                with self.assertRaises(RecordError):
                    self.calls.claims()

    def test_no_seal_without_confirmed_check_or_with_pending_read(self):
        self.setup_calls()
        self.calls.edits = Mock(pending=False)
        for count in range(4):
            if count == 3:
                self.calls.edits.pending = True
            with self.assertRaises(RecordError):
                self.calls.closed_digest(())
            with self.assertRaises(RecordError):
                self.calls.postimages()
            if count < 3:
                self.step(count, TOOL, 'check', CHECK)
        self.calls.edits.closed_digest.assert_not_called()
        self.calls.edits.postimages.assert_not_called()

    def test_plan_excludes_an_active_read_and_the_reverse(self):
        for owned in (True, False):
            for first, second in (((fx.READ, 'read', REFERENCE), (NAMESPACE_TOOL, 'plan', PLAN)),
                                  ((NAMESPACE_TOOL, 'plan', PLAN), (fx.READ, 'read', REFERENCE))):
                self.setup_calls(plan=True, owned=owned)
                if owned:
                    self.finish(TOOL, 'check', CHECK)
                self.step(0, *first)
                for phase in (0, 1):
                    with self.assertRaises(RecordError):
                        self.step(phase, *second)
                with self.assertRaises(RecordError):
                    self.calls.closed_digest((fx.CHILD,))

    def test_reference_with_plan_through_native_receipt_and_close(self):
        for owned in (True, False):
            for read_first in (True, False):
                self.setup_calls(plan=True, owned=owned)
                if read_first:
                    self.finish(fx.READ, 'read', REFERENCE)
                if owned:
                    self.finish(TOOL, 'check', CHECK)
                self.finish(NAMESPACE_TOOL, 'plan', PLAN)
                if not read_first:
                    self.finish(fx.READ, 'read', REFERENCE)
                self.assertEqual(self.calls.postimages(), self.proof.postimages)
                self.assertEqual(len(self.calls.closed_digest((fx.CHILD,))), 64)
                with self.assertRaises(RecordError):
                    self.calls.closed_digest(())

    def test_namespace_startup_advertises_only_approved_tools(self):
        for arch in ('x64', 'arm64'):
            for refs in (None, {REFERENCE['file_id']:'reference.md'}):
                launch = replace(configured_scope(), code_mode_host=True, file_worker=True,
                    architecture=arch, expanded_file_worker=True, namespace_plan_sha256=PLAN['plan_id'],
                    namespace_probe='probe')
                plan = NamespacePlan.__new__(NamespacePlan)
                plan.launch = launch
                responses = {'initialize': {'platformOs':'windows','platformFamily':'windows',
                             'codexHome':str(launch.home)}, 'account/read':{'account':{'type':'chatgpt'}},
                             'windowsSandbox/readiness':{'status':'ready'}}
                def call(method, params):
                    if method == 'thread/start':
                        self.start = params
                        raise RecordError('captured')
                    return responses.get(method, {})
                channel = SimpleNamespace(call=call, notify=Mock(), protected_host=object())
                check = SimpleNamespace(check_id='probe') if arch == 'x64' else None
                with (patch.object(scope,'read_requirements'), patch.object(scope,'_config_admitted'),
                      patch.object(scope,'_empty_mcp'), self.assertRaisesRegex(RecordError, 'captured')):
                    scope.inspect_startup(channel, launch, owned_check=check, namespace_plan=plan,
                                          approved_references=refs)
                tools = self.start['dynamicTools']
                if arch == 'arm64':
                    tools = tools[0]['tools']
                ids = {tool['name']:tool['inputSchema']['properties'] for tool in tools}
                expected = {NAMESPACE_TOOL} | ({TOOL} if check else set())
                self.assertEqual(set(ids), expected | ({fx.READ} if refs else set()))
                text = self.start['developerInstructions']
                self.assertIn(NAMESPACE_TOOL, text)
                if refs:
                    self.assertEqual(ids[fx.READ]['file_id']['enum'], list(refs))
                    self.assertIn(fx.READ, text)
                    self.assertNotIn('or call other tools', text)
                    self.assertIn('before confirming', text)
                else:
                    self.assertNotIn(fx.READ, text)
