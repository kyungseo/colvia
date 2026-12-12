from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
import re
import unittest
from unittest.mock import patch

from colvia.codec import RecordError
from colvia.platforms import windows_codex_first_work as work
from colvia.platforms import windows_codex_native_observer as native
from colvia.platforms.windows_codex_sealed_check import _CodexChecker, _PROBE_OK
from colvia.platforms.windows_job import JobMemberIdentity, JobSnapshot, PrimaryTokenObservation
from colvia.storage.files import PosixFiles

A, B, C, D, E = (character * 64 for character in 'abcde')


class V5NativeBridgeTests(unittest.TestCase):
    def exercise(self, fault=None, *, code_mode=False):
        startup = SimpleNamespace()
        handles, proof_marker = object(), object()
        shell = JobMemberIdentity(4101, 51, A)
        helper = JobMemberIdentity(4102, 52, B)
        token = PrimaryTokenObservation(False, True, True, True, (4, 1, 4))
        member = SimpleNamespace(identity=shell, observed_token=token, observed_command_sha256=C,
                                 exited=lambda: fault != 'live-after-cleanup')
        helper_token = (None if fault == 'missing-helper-token' else token)
        helper_member = SimpleNamespace(identity=helper, observed_token=helper_token,
                                        exited=lambda: fault != 'helper-live-after-cleanup')
        proof = SimpleNamespace(suspended=proof_marker, thread_id='thread',
                                configuration_sha256=A, scope_sha256=B)
        approval = work.WorkAuthorization(A, B, C, D)
        effects = {E: A}
        claims = (('commandExecution', D), ('fileChange', E))
        policy_calls = []

        @contextmanager
        def before_resume(received, launch):
            self.assertIs(received, handles)
            yield proof_marker

        @contextmanager
        def attach(received, launch):
            self.assertIs(received, handles)
            yield SimpleNamespace(applied_tool_policy=applied, closed_tool_outcome=closed)

        def applied(dispatch, role, item, live):
            policy_calls.append(role)
            is_shell = role == 'shell'
            row = native.AppliedToolPolicy(dispatch, shell if is_shell else helper, role, 'mxc',
                                           B, A, A, C if is_shell else None)
            if fault == 'missing' and is_shell:
                return None
            if fault == 'fallback':
                return replace(row, backend='elevated')
            if fault == 'changed-policy':
                return replace(row, applied_policy_sha256=B)
            if fault == 'wrong-scope':
                return replace(row, approved_scope_sha256=A)
            if fault == 'wrong-command' and is_shell:
                return replace(row, expected_command_sha256=A)
            return row

        def closed(policy):
            effect = B if policy.role == 'file-helper' and fault == 'wrong-file-effect' else A
            return native.NativeToolOutcome(policy.dispatch_sha256, policy.child, effect,
                                            fault != 'missing-closure')

        startup.before_resume = before_resume
        observer = native.NativeToolObserver(startup, SimpleNamespace(before_resume=attach))
        with observer.before_resume(handles, SimpleNamespace(code_mode_host=code_mode)), observer.watch_turn(proof, approval, 'challenge') as watcher:
            event = {'id': 'shell', 'type': 'commandExecution', 'aggregatedOutput': 'untrusted marker'}
            self.assertEqual(watcher.bind_tool_claim('thread', 'turn', 'item/started', event,
                () if fault == 'unowned' else (member,), D), shell)
            watcher.bind_tool_claim('thread', 'turn', 'item/completed', event, (), D)
            event = {'id': 'edit', 'type': 'fileChange'}
            helper_live = (helper_member,) if code_mode and fault != 'unretained-helper' else ()
            watcher.bind_tool_claim('thread', 'turn', 'item/started', event, helper_live, E)
            watcher.bind_tool_claim('thread', 'turn', 'item/completed', event, (), E)
            members = (shell,) if fault == 'missing-file-helper' else (shell, helper)
            def verify(binding, raw):
                if code_mode:
                    records = json.loads(raw)['native_tools']
                    self.assertEqual([item['role'] for item in records], ['shell', 'file-helper'])
                    self.assertEqual(records[1]['primary_token'], token.record())
                    self.assertEqual(records[1]['child'], helper.record())
                    self.assertEqual(records[1]['effect'], effects[E])
                return observer.verify_turn(binding, raw)
            digest = work._verify_finished_turn(watcher, verify, proof, approval, 'challenge',
                'thread', 'turn', JobSnapshot(3, 0, True), members, members, claims, {shell: token},
                {shell: C}, effects, {})
            self.assertEqual(policy_calls, ['shell', 'file-helper'])
            self.assertFalse(observer.verify_turn(digest, b'forged'))
            return digest

    def test_native_shell_and_file_effect_reach_v5_consumer(self):
        self.assertRegex(self.exercise(), r'^[a-f0-9]{64}$')

    def test_unproven_dispatch_or_outcome_is_blocked(self):
        for fault in ('fallback', 'changed-policy', 'wrong-scope', 'wrong-command', 'missing', 'unowned',
                      'missing-file-helper', 'wrong-file-effect', 'live-after-cleanup', 'missing-closure'):
            with self.subTest(fault=fault), self.assertRaises(RecordError):
                self.exercise(fault)


    def test_code_mode_requires_retained_file_helper_token_and_exit(self):
        self.assertRegex(self.exercise(code_mode=True), r'^[a-f0-9]{64}$')
        for fault in ('unretained-helper','missing-helper-token','helper-live-after-cleanup',
                      'changed-policy','missing-file-helper','wrong-file-effect','missing-closure'):
            with self.subTest(fault=fault), self.assertRaises(RecordError):
                self.exercise(fault, code_mode=True)
