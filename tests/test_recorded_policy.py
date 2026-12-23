"""The historical reader is independent of the live launch catalog."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from colvia.codec import RecordError
from colvia import recorded_review as history


class RecordedPolicyTests(TestCase):
    def test_notice_diagnostics_are_bounded_and_do_not_hide_first_failure(self):
        from pathlib import Path
        from colvia.codec import canonical_bytes
        from colvia.scoped_git_interruption import _read_first, claude_diagnostics
        names = ['system.'+'n'*61+str(i).zfill(2)+'.'+'f'*25 for i in range(16)]
        item = dict(claude_notice_names=names, stderr_categories=['auth','file-access','protocol'],
                    last_passed_step='claude-terminal-verified')
        self.assertEqual(claude_diagnostics(item), item)
        for invalid in (names + ['system.more'], ['not a name'], [None], ['system.x.'+'a'*90]):
            self.assertEqual(claude_diagnostics(dict(claude_notice_names=invalid)), {})
        record = dict(item, anchor='a'*64, action='start', stage='edit',
                      first_failure='x'*126, first_failure_step='claude-managed-policy',
                      first_failure_diagnostic=dict(frame='system-status', reason='unexpected'))
        raw = canonical_bytes(record)
        self.assertGreater(len(raw), 2048)
        head = SimpleNamespace(ref=SimpleNamespace(sha256=record['anchor']))
        def read(path, limit):
            self.assertLessEqual(len(raw), limit)
            return raw
        service = SimpleNamespace(authority=SimpleNamespace(root=Path('.'), files=SimpleNamespace(read=read)))
        self.assertEqual(_read_first(service, head), record)

    def test_no_downgrade_of_execution_proof_across_revisions(self):
        from colvia import scoped_git_records as records
        class Ref:
            def __init__(self, kind, version=1, **edges):
                self.kind = 'scoped-git.' + kind
                self.version = version
                self.ref = self
                self.payload = dict(work='probe')
                self.edges = edges
        plan = Ref('plan')
        approved = Ref('approval', previous=plan)
        sealed = Ref('session', previous=Ref('start', 3))
        revision = Ref('revision', previous=Ref('submission', previous=sealed), approval=approved)
        head = Ref('start', 2, previous=revision)
        with patch.object(records, 'link', lambda obj, name: obj.edges[name]):
            with self.assertRaisesRegex(RecordError, 'agent-launch-unproven'):
                records.read_work_chain(head,'probe',lambda obj:obj)
            sealed.edges['previous'].version = 1
            self.assertIs(records.read_work_chain(head, 'probe', lambda obj:obj)['plan'], plan)
            plan.payload['agent_selection'] = 'installed'
            with self.assertRaisesRegex(RecordError, 'agent-launch-unproven'):
                records.read_work_chain(head,'probe',lambda obj:obj)

    def test_historical_policy_is_independent_of_new_launch_requirements(self):
        import json
        from hashlib import sha256
        # Freeze the reader itself. Do not derive these expectations from
        # whatever agent versions are qualified for a new Work.
        expected = {
            ('macos','arm64','claude-code'): '914e6ffaf325eb4068a6f71d7c6f8d84b20eab1e8dec8e88490562028c609b9b',
            ('windows','arm64','claude-code'): 'cfcff10804105e5810dadca0b1dda3edd4ce383e48b471a7b2c6a6ef7307ca71',
            ('windows','arm64','codex'): 'f0c9c0cc531e52ee0c74fc4a550f816167c1c2be4009c723e4096ce97a9e4dd6',
            ('windows','x64','claude-code'): '68b5f904048580c236fed449715987ca65add8b3ec522521b67b4c3910cb7f1b',
            ('windows','x64','codex'): '0e7fd4ec373ff3804e0dfb7a8a9e4ec23d8738ff5950ffc153ef85d05cd7f4a0',
        }
        for key, digest in expected.items():
            data=json.dumps(history._policy('0.7.0',key),sort_keys=True).encode()
            self.assertEqual(sha256(data).hexdigest(),digest)
        with self.assertRaises(RecordError):
            history._policy('unknown',history._MAC)
        with self.assertRaises(RecordError):
            history._policy('0.7.0',('macos','arm64','codex'))

    def test_subdirectories_are_rejected_before_any_pseudonym_work_is_planned(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from colvia.scoped_git import ScopedGitWork
        with TemporaryDirectory() as root:
            (Path(root)/'existing').mkdir()
            service=ScopedGitWork(Mock(),SimpleNamespace(root=Path(root)),Mock(),runner=Mock())
            service.admit=Mock()
            for name in ('existing/file.md','missing/file.md'):
                with self.subTest(name=name), self.assertRaisesRegex(RecordError,'unsupported-filename'):
                    service.plan('op','work',[name],'Title',['check.cjs'],['check.cjs'],
                                 mxc='x',agent='y',checker='z',pseudonym_grant='a'*64)
            service.admit.assert_not_called()
            service.store.commit_heads.assert_not_called()

    def test_history_resolves_only_verified_manifests(self):
        slots=Mock()
        def release(digest):
            return SimpleNamespace(manifest_sha256=digest,release='0.7.0')
        entry=SimpleNamespace(pointer={'manifest_sha256':'a'*64},
                              lease=SimpleNamespace(verified=release('a'*64)),
                              home=SimpleNamespace(slots=slots))
        self.assertEqual(history._release(entry,'a'*64),'0.7.0')
        slots.selection.assert_not_called()
        entry.lease.verified=release('b'*64)
        with self.assertRaises(RecordError):
            history._release(entry,'a'*64)
        recovery={'manifest_sha256':'b'*64,'slot':'older'}
        slots.selection.return_value=(b'',{'recovery':recovery})
        slots.verify.return_value=release('b'*64)
        self.assertEqual(history._release(entry,'b'*64),'0.7.0')
        slots.verify.assert_called_once_with(recovery)
        with patch('colvia.updates.release_cleanup.completed_release_version',return_value=None) as read:
            with self.assertRaises(RecordError):
                history._policy(history._release(entry,'c'*64),history._MAC)
            read.assert_called_once_with(entry.home,'c'*64)
            read.return_value='0.7.0'
            self.assertEqual(history._release(entry,'c'*64),'0.7.0')
        slots.verify.side_effect=RecordError('changed-recovery')
        with self.assertRaisesRegex(RecordError,'changed-recovery'):
            history._release(entry,'b'*64)
