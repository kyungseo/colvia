"""A shared recorded format does not authorize another launch or a different checker."""
from hashlib import sha256
import os
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from colvia import recorded_review as history
from colvia.codec import RecordError, canonical_bytes
from colvia.release_protected_tools import BUNDLED_MXC_PATH, BUNDLED_NODE_PATH, INVENTORY_PATH
from colvia.updates.slots import pointer


class RecordedReview071Tests(TestCase):
    def test_reading_a_windows_codex_review_without_a_verdict_never_implies_approval(self):
        from colvia.scoped_git import ScopedGitWork

        view = Mock()
        view.reviewed_refs.return_value = {}
        view.raw.return_value = b'{}'
        submitted = NS(ref=NS(sha256='c'*64,version=4),
                       payload=dict(check={},links={'output':[0],'previous':[1]}),
                       edges=[NS(ref='output'),NS(ref='session')])
        for arch in ('arm64','x64'):
            session = {'closed':True,'protected':True,'profile':'colvia-scoped-windows'}
            view.obj.return_value = NS(payload={'session':session})
            admission = dict(os='windows',architecture=arch,agent='codex')
            plan = NS(ref=NS(version=6),payload={'admission':admission})
            with self.subTest(architecture=arch):
                for revision in (None,1):
                    shown = ScopedGitWork.submission_view(view,plan,submitted,revision)
                    self.assertEqual(shown.get('provider_policy_status'),'unconfirmed')
                    self.assertNotIn('provider_policy_status',session)
                admission['agent'] = 'claude-code'
                self.assertNotIn('provider_policy_status',ScopedGitWork.submission_view(view,plan,submitted))
                plan.payload = {}
                self.assertNotIn('provider_policy_status',ScopedGitWork.submission_view(view,plan,submitted))

    def test_only_the_existing_record_formats_are_reused(self):
        # test_recorded_policy fixes the independent 0.7.0 profile and pin digests.
        keys = [('macos', 'arm64', 'claude-code')]
        keys.extend(('windows', arch, agent) for arch in ('arm64', 'x64')
                    for agent in ('codex', 'claude-code'))
        for key in keys:
            with self.subTest(key=key):
                old = history._policy('0.7.0', key)
                current = history._policy('0.7.1', key)
                self.assertEqual(current, old)
                self.assertEqual(history._policy('0.7.2', key), current)
                self.assertIsNot(current[1], old[1])
                for release in ('0.6.4', '0.7.1-dev', '0.7.3', '0.7.10', None):
                    with self.assertRaisesRegex(RecordError, 'recorded-review-unproven'):
                        history._policy(release, key)
        for key in (('macos', 'arm64', 'codex'), ('macos', 'x64', 'claude-code'),
                    ('windows', 'x86', 'codex'), ('windows', 'arm64', 'unknown')):
            with self.subTest(key=key), self.assertRaises(RecordError):
                history._policy('0.7.1', key)

    def test_mac_policy_and_initial_and_revision_goals_match_the_recorded_format(self):
        if os.name != 'posix':
            self.skipTest('Mac launch code requires POSIX')
        from colvia.platforms.darwin_claude_pptx import EDITOR_POLICY, approved_pseudonym_goal_v1
        from colvia.platforms.darwin_scoped_goal import approved_work_goal_v1
        from colvia.pseudonym_limits import PSEUDONYM_RESULT_LIMIT

        _, pins = history._policy('0.7.1', history._MAC)
        self.assertEqual(EDITOR_POLICY.policy_sha256, pins['policy_sha256'])
        self.assertEqual(PSEUDONYM_RESULT_LIMIT, pins['result_limit'])
        for revision, statement, expected in (
            (None, None, '20b0dcd6ea91d171a4b21c8bc778b644827cb206754cae536db10a79ec89e148'),
            ('3'*64, 'Revise one section', 'c9d55deb6a75702115198148341882b499b6fbeb2837107c9c2b41ef51c9609b'),
        ):
            base = approved_work_goal_v1('1'*64, '2'*64, revision, 'Synthetic task', statement)
            goal = approved_pseudonym_goal_v1(base, 'review.md', result_limit=pins['result_limit'])
            self.assertEqual(goal.digest(), expected)

    def test_previous_execution_needs_the_original_recovery_and_matching_inventory(self):
        key = ('windows', 'x64', 'claude-code')
        profile, pins = history._policy('0.7.0', key)
        root = Path('synthetic-runtime')
        prior_root = root / 'slots' / 'prior'
        modules = 'lib/colvia/platforms/windows_scoped_git.py'
        roles = {'checker': BUNDLED_NODE_PATH, 'mxc': BUNDLED_MXC_PATH}
        inventory = {path: pins[role] for role, path in roles.items()}
        inventory.update({INVENTORY_PATH: 'a'*64, modules: 'b'*64})
        manifests = {}

        def slot(name, version, seq, entries):
            raw = canonical_bytes(dict(sequence=seq, inventory=[
                dict(path=path, sha256=digest) for path, digest in entries.items()]))
            manifests[root / 'slots' / name / 'manifest.json'] = raw
            return NS(slot=name, manifest_sha256=sha256(raw).hexdigest(), release=version, sequence=seq)

        prior = slot('prior', '0.7.0', 1, inventory)
        admission = dict(os=key[0], architecture=key[1], agent=key[2], profile=profile,
                         runtime_manifest_sha256=prior.manifest_sha256)
        plan = dict(admission=admission, tools={
            role: dict(path=str(prior_root / path), sha256=pins[role]) for role, path in roles.items()})
        for changed in (None, INVENTORY_PATH, modules, BUNDLED_NODE_PATH, BUNDLED_MXC_PATH):
            with self.subTest(changed=changed):
                contents = dict(inventory)
                if changed:
                    contents[changed] = 'c'*64
                active = slot('active', '0.7.1', 2, contents)
                state = dict(selected=pointer(active), recovery=pointer(prior))
                slots = NS(root=root, selection=lambda: (b'', state), verify=Mock(return_value=prior))
                home = NS(slots=slots, os_name=key[0], architecture=key[1],
                          files=NS(read=lambda path, limit: manifests[path]))
                entry = NS(home=home, pointer=pointer(active), lease=NS(verified=active, check=Mock()))
                if changed:
                    with self.assertRaisesRegex(RecordError, 'release-approval-changed'):
                        history.require_submit_release(entry, plan)
                else:
                    self.assertEqual(history.require_submit_release(entry, plan), prior_root)
                    state['recovery'] = None
                    with self.assertRaisesRegex(RecordError, 'release-approval-changed'):
                        history.require_submit_release(entry, plan)

    def test_existing_submission_uses_its_authenticated_release_and_sealed_inputs(self):
        from test_windows_codex_execution_continuity import fixture, item, sealed

        key, _, _, entry, service, chain, _, inputs, fixed, target = fixture('arm64', True)
        output = canonical_bytes({'stdout': 'sealed', 'stderr': ''})
        result = NS(sha256='6'*64)
        check = dict(exit=0, output=sha256(output).hexdigest(), input=sealed.sealed_input_digest(inputs))
        chain['submission'] = item('submission', 4, '5', dict(check=check), previous=chain['session'],
                                   output=NS(ref=NS(sha256='0'*64)))
        service.reviewed_refs = lambda *_: {target: result}
        service.projection_bytes = lambda _: {target: b'prior'}
        service.raw = lambda ref: inputs[target] if ref == result else output
        service.input_bytes = lambda _: fixed
        prior = entry.lease.verified
        entry.pointer = {'manifest_sha256': '9'*64}
        entry.lease.verified = NS(release='0.7.1', **entry.pointer)
        state = {'recovery': {'manifest_sha256': prior.manifest_sha256}}
        entry.home.slots = NS(selection=lambda: (b'', state), verify=Mock(return_value=prior))
        with patch('colvia.platforms.windows_architecture.native_windows_architecture', return_value='arm64'):
            verify = history.bind_recorded_review(entry, service, chain, key, pseudonym=True)
            verify(chain)
            entry.home.slots.verify.assert_called_once_with(state['recovery'])
            check['input'] = '0'*64
            with self.assertRaises(RecordError):
                verify(chain)
