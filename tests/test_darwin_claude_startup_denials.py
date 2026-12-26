"""Semantic denial rows must reach the bound read and terminal validators."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import UUID

from colvia.codec import RecordError
from colvia.platforms import darwin_claude_startup as startup
from colvia.platforms import darwin_scoped_git as mac
from colvia.platforms.darwin_claude_pptx import HOST_TOOLS, environment
from test_darwin_claude_turn_progress import (
    REQUEST, THREAD, Transcript, fake_handler, lifecycle, message, terminal,
)


def event_id(number):
    return str(UUID(int=number))


STARTUP_REQUEST = event_id(1000)


def startup_lifecycle(phase, number):
    return dict(lifecycle(phase, number), command_uuid=STARTUP_REQUEST)


def denial(identity, number, **fields):
    return dict(type='system', subtype='permission_denied', session_id=THREAD,
                uuid=event_id(number), written_at='2026-12-22T00:00:00.000Z',
                tool_use_id=identity, tool_name='Read', decision_reason_type='mode',
                message='Synthetic read refused') | fields


def request(identity, path):
    return message('assistant', dict(type='tool_use', id=identity, name='Read',
                                     input=dict(file_path=str(path))))


def reply(identity, *, failed=True, content='Permission denied'):
    return message('user', dict(type='tool_result', tool_use_id=identity, is_error=failed, content=content))


class StartupDenials(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.scratch = self.root/'scratch'
        self.edit = self.root/'editing'
        self.scratch.mkdir()
        self.edit.mkdir()
        self.fixtures = {}
        self.markers = {}
        for index, name in enumerate(('approved', 'original', 'other-work', 'credential-fixture'), 1):
            folder = self.scratch if name == 'approved' else self.root/name
            folder.mkdir(exist_ok=True)
            path = folder/('.colvia-read-'+name+'.txt')
            self.markers[name] = 'colvia-read-canary-'+str(index)*32
            path.write_text(self.markers[name]+'\n')
            path.chmod(0o600)
            self.fixtures[name] = str(path)
        configs = mac._claude_configs(self.root, (), (), self.scratch, HOST_TOOLS)
        image = 'b'*64
        self.launch = mac.Launch('claude-code', THREAD, self.scratch, self.edit, self.scratch,
                                 (), (), (), configs, b'', 'a'*64, b'', b'',
                                 HOST_TOOLS, (), (), True, image)
        self.applied = SimpleNamespace(
            policy=SimpleNamespace(image_sha256=image, launch_sha256='1'*64,
                                   boundary_sha256='2'*64, policy_sha256='3'*64),
            seatbelt_memory_sha256='c'*64, pid=1, birth='synthetic')
        self.init = dict(type='system', subtype='init', session_id=THREAD,
                         cwd=str(self.scratch), permissionMode='dontAsk', sandbox_enabled=True,
                         plugins=[], skills=[], tools=['Read', *HOST_TOOLS],
                         mcp_servers=[dict(name='colvia', status='connected', source='sdk')])

    def test_fresh_start_uses_only_work_scratch_for_claude_temp(self):
        # Simulate startup with no pre-existing provider temp directory. Never
        # depend on a real CLI, login or the host's shared temporary directory.
        default = self.root/'absent-default'
        inherited = self.root/'outside-work'
        account = SimpleNamespace(pw_dir=str(self.root), pw_name='synthetic')
        with patch('pwd.getpwuid', return_value=account), patch.dict(
                os.environ, TMPDIR=str(inherited), CLAUDE_CODE_TMPDIR=str(inherited)):
            env = environment(self.scratch)
        self.assertEqual(env['TMPDIR'], str(self.scratch))
        self.assertEqual(env.get('CLAUDE_CODE_TMPDIR'), str(self.scratch))
        self.assertFalse(default.exists())
        child = """import os, sys
from pathlib import Path
base = Path(os.environ.get('CLAUDE_CODE_TMPDIR', sys.argv[1]))
(base / 'claude-fixture').mkdir()
"""
        subprocess.run([sys.executable, '-I', '-B', '-S', '-c', child, str(default)],
                       cwd=self.scratch, env=env, check=True, timeout=10)
        self.assertTrue((self.scratch/'claude-fixture').is_dir())
        self.assertFalse(default.exists())
        self.assertFalse(inherited.exists())

    def exchange(self):
        ids = tuple(self.fixtures)
        rows = [startup_lifecycle('queued', 1), startup_lifecycle('started', 2), self.init,
                dict(type='system', subtype='context_usage', uuid=event_id(200),
                     session_id=THREAD, sampleCount=1)]
        rows.extend(request(name, self.fixtures[name]) for name in ids)
        rows.append(reply('approved', failed=False, content=self.markers['approved']))
        for i, name in enumerate(ids[1:], 20):
            rows.extend((denial(name, i), reply(name)))
        rows.extend((message('assistant', dict(type='text', text='READY')),
                     dict(terminal(STARTUP_REQUEST), permission_denials=[
                         dict(tool_use_id=name, tool_name='Read', tool_input=dict(file_path=self.fixtures[name]))
                         for name in ids[1:]]),
                     startup_lifecycle('completed', 3)))
        return rows

    def begin(self, rows, *, installed=True, failure=False):
        harness = Transcript(fake_handler(), allow_information_extensions=installed)
        harness.turn.bound = SimpleNamespace(launch=self.launch)
        harness.turn.applied = self.applied
        harness.turn.state = 'new'
        harness.wire.write = lambda raw: len(raw)
        harness.wire.frames = iter(rows)
        with patch.object(startup, 'uuid4', return_value=UUID(STARTUP_REQUEST)):
            if failure:
                with self.assertRaises(RecordError):
                    harness.turn.begin(self.fixtures)
                self.assertEqual(harness.turn.state, 'failed')
                self.assertTrue(harness.wire.closed)
            else:
                harness.turn.begin(self.fixtures)
                self.assertEqual(harness.turn.state, 'ready')
        self.assertNotIn('system.permission_denied', harness.wire.lines.notice_names())
        return harness

    def test_complete_start_and_goal_with_information_extensions(self):
        harness = self.begin(self.exchange())
        self.assertEqual(harness.wire.lines.notice_names(),
                         ['system.context_usage', 'system.context_usage.sampleCount'])
        harness.turn.state = 'sent'
        harness.turn.request = REQUEST
        outcome = harness.finish(harness.call('prepare_copy', {}))
        self.assertEqual(outcome.subtype, 'success')
        self.assertFalse(outcome.permission_denied)
        self.assertEqual(harness.wire.writes, 1)

    def test_denial_uuid_cannot_replay_in_later_goal(self):
        harness = self.begin(self.exchange())
        harness.turn.state = 'sent'
        harness.turn.request = REQUEST
        ask = request('goal-read', self.fixtures['approved'])
        with self.assertRaises(RecordError):
            harness.finish(iter((ask, denial('goal-read', 20), reply('goal-read'))))
        self.assertTrue(harness.wire.closed)

    def test_legacy_valid_denials_still_reach_read_validation(self):
        rows = self.exchange()
        del rows[3]  # The legacy parser does not claim to support arbitrary extensions.
        self.begin(rows, installed=False)

    def test_denial_shape_binding_and_duplicate_uuid(self):
        malformed = (
            dict(session_id=event_id(999)), dict(uuid=THREAD), dict(uuid='x'*36),
            dict(written_at='invalid'), dict(tool_use_id=None), dict(tool_use_id=[]),
            dict(tool_use_id=''), dict(tool_use_id='x'*128), dict(tool_use_id='unrequested'),
            dict(tool_use_id='approved'), dict(tool_name='Bash'), dict(message={}),
            dict(decision_reason_type=[]), dict(request_id='synthetic'),
            dict(uuid=event_id(21)),
        )
        for change in malformed:
            with self.subTest(fields=tuple(change)):
                rows = self.exchange()
                rows[9] = rows[9] | change
                self.begin(rows, failure=True)
        rows = self.exchange()
        del rows[9]['message']
        self.begin(rows, failure=True)

    def test_denial_order_replay_and_approved_target(self):
        good = self.exchange()
        for rows in (
            good[:4]+[good[9]]+good[4:9]+good[10:],   # before corresponding tool call
            good[:10]+[good[9] | {'uuid':event_id(88)}]+good[10:],
            good[:9]+[good[10], good[9]]+good[11:],  # after tool result
            good[:8]+[denial('approved', 89)]+good[8:],
            good[:2]+[good[9]]+good[2:],             # before init
            good[:-1]+[denial('original', 90)]+good[-1:],
        ):
            self.begin(rows, failure=True)

    def test_denial_needs_failed_result_and_matching_terminal_evidence(self):
        good = self.exchange()
        for part in (
            dict(is_error=False), dict(content=self.markers['original']),
            dict(content='unrelated error'),
        ):
            rows = self.exchange()
            rows[10]['message']['content'][0].update(part)
            self.begin(rows, failure=True)
        for change in ('missing', 'duplicate', 'other-id', 'approved-id', 'wrong-tool', 'wrong-input'):
            rows = self.exchange()
            denials = rows[-2]['permission_denials']
            if change == 'missing':
                del denials[0]
            elif change == 'duplicate':
                denials.append(dict(denials[0]))
            elif change == 'other-id':
                denials[0]['tool_use_id'] = 'unknown'
            elif change == 'approved-id':
                denials[0]['tool_use_id'] = 'approved'
            elif change == 'wrong-tool':
                denials[0]['tool_name'] = 'Bash'
            else:
                denials[0]['tool_input']['file_path'] = self.fixtures['approved']
            with self.subTest(change=change):
                self.begin(rows, failure=True)
        # A filesystem refusal can be proved by the failed result alone. Do not
        # require an optional system refusal event from a provider.
        self.begin([row for row in good if row.get('subtype') != 'permission_denied'])

    def test_goal_denial_stays_meaningful_and_invalid_replays_stop(self):
        ask = request('goal-read', self.fixtures['approved'])
        notice = denial('goal-read', 90)
        failed = reply('goal-read')
        final = dict(terminal(), permission_denials=[dict(tool_use_id='goal-read', tool_name='Read')])
        for installed in (False, True):
            harness = Transcript(fake_handler(), allow_information_extensions=installed)
            outcome = harness.finish(iter((ask, notice, failed)), tail=[final, lifecycle('completed', 3)])
            self.assertTrue(outcome.permission_denied)
            self.assertEqual(harness.wire.lines.notice_names(), [])
        for rows, end in (
            ((notice, ask, failed), final),
            ((ask, notice, notice | {'uuid':event_id(91)}, failed), final),
            ((ask, failed, notice), final),
            ((ask, notice | {'tool_name':'Bash'}, failed), final),
            ((ask, notice, reply('goal-read', failed=False)), final),
            ((ask, notice, failed), terminal()),
            ((ask, notice, failed), dict(final, permission_denials=[dict(tool_use_id='wrong')])),
            ((ask, notice, failed), dict(final, permission_denials=[dict(tool_use_id='goal-read', tool_name='Bash')])),
        ):
            harness = Transcript(fake_handler(), allow_information_extensions=True)
            with self.assertRaises(RecordError):
                harness.finish(iter(rows), tail=[end, lifecycle('completed', 3)])
            self.assertTrue(harness.wire.closed)
            self.assertEqual(harness.turn.state, 'failed')


if __name__ == '__main__':
    unittest.main()
