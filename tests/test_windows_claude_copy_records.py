"""Synthetic installed Claude SDK records. No account, Git writes or provider processes."""
from contextlib import nullcontext
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from colvia import recorded_review as history, scoped_git_records as records
from colvia.codec import ObjectRef, RecordError, canonical_bytes
from colvia.managed_scoped_git import claude_installed_policy
from colvia.platforms import windows_claude_copy as sdk
from colvia.pseudonym_builtin_check import CHECK_BYTES, CHECK_FILE
from colvia.records import application_registry, record
from colvia.scoped_copy_retention import EDITING_COPY_PIN
from colvia.scoped_git import ScopedGitWork

TARGET = 'copy.md'
MANIFEST = 'a' * 64
OBSERVED = '2.1.353 (Claude Code)'
POLICY = 'e5351e166b7277e5fc57a7c837c7d63eeda9c0a8f848f33bc7ffab20606292e5'


def digest(data):
    return sha256(data).hexdigest()


def image(name, pin):
    return dict(path='C:/Tools/' + name, identity=[1, 2, 3], sha256=pin)


class Fixture:
    def __init__(self, arch='x64', mode='tracked', *, preview='4'*64):
        self.key = ('windows', arch, 'claude-code')
        profile, pins = history._policy('0.7.1', self.key, pseudonym=True)
        self.entry = NS(pointer={'manifest_sha256': MANIFEST}, lease=Mock())
        self.entry.lease.verified = NS(release='0.7.1', manifest_sha256=MANIFEST)
        self.admission = dict(agent='claude-code', os='windows', architecture=arch, profile=profile,
                              runtime_manifest_sha256=MANIFEST)
        self.tools = dict(agent=image('claude.exe', '1'*64), checker=image('node.exe', pins['checker']),
                          mxc=image('wxc-exec.exe', pins['mxc']))
        self.preview = preview
        self.grant = canonical_bytes(dict(work='copy', target=TARGET, project_id='project', document_id='doc',
            copy_id='copy', result_id='result', source_sha256='1'*64, names_sha256='2'*64,
            registration_sha256='3'*64, preview_sha256=preview, manual_review=True))
        self.objects = {}
        self.bodies = {}
        registration = ObjectRef('workspace.registration', 1, 0, '3'*64)
        authority = NS(root=Path('authority'), files=NS(read=lambda *_: self.grant))
        service = self.service = ScopedGitWork(Mock(project='project', instance='instance'),
            NS(root=Path('project'), workspace='workspace'), authority, runner=NS(inspect_tools=Mock()),
            tool_inspector=lambda _, role: self.tools[role])
        service.current_binding = lambda: (registration, NS(gitdir=NS(path='git')))
        service.require_work_paths = Mock()
        service.store.head.return_value = None
        service.store.import_attempt.return_value = nullcontext()
        service.admit = lambda _: self.admission
        service.installed_selection = lambda _: True
        service.approved_agent_policy = lambda _: (claude_installed_policy(), OBSERVED)
        service.head_query = lambda *_args, **kw: mode == 'tracked'
        service.planned_ancestors = lambda *_args, **kw: {}
        service.git_context = lambda *_args, **kw: (dict(base='5'*40, policy='6'*64,
            stages={TARGET: 'tracked' if mode == 'tracked' else None}), {})
        prior = None if mode == 'new' else b'Original'
        native = [1, 'a'*32, 2]
        pin = dict(root=native, native=None, metadata=None, entry=None)
        if prior:
            pin.update(native=native, metadata={}, entry=dict(path=TARGET, mode='100644',
                       kind='regular', size=len(prior), sha256=digest(prior)))
        service.port = lambda: NS(inspect_target=lambda *_: (pin['entry'], prior))
        service.observe_originals = lambda *_: {TARGET: (pin, prior)}
        service.obj = self.objects.__getitem__
        service.raw = self.bodies.__getitem__
        service.view = lambda _: self.keep(service.store.commit_heads.call_args.kwargs['objects'][-1])

    def body(self, raw):
        ref = ObjectRef('body.complete', 1, len(raw), digest(raw))
        self.bodies[ref] = raw
        return ref

    def keep(self, pair):
        obj = application_registry().inspect(*pair, required=True)
        self.objects[obj.ref] = obj
        return obj

    def plan(self, **kwargs):
        with (patch('colvia.scoped_git.guard'), patch('colvia.scoped_git.present', return_value=False),
              patch('colvia.scoped_git.ingest_body', lambda stream, *_: (self.body(stream.read()), b''))):
            return self.service.plan('op', 'copy', TARGET, 'Synthetic copy', [], [], mxc='mxc',
                agent='agent', checker='checker', pseudonym_grant=digest(self.grant), **kwargs)

    def round(self, previous=None, version=OBSERVED):
        if previous:
            plan, approval = previous['plan'], previous['approval']
            revision = self.keep(record('scoped-git.revision', dict(statement='Revise', number=2),
                dict(approval=('decision', approval.ref), previous=('provenance', previous['submission'].ref))))
        else:
            plan = self.plan()
            approval = self.keep(record('scoped-git.approval', dict(statement='Approved'),
                                        dict(previous=('decision', plan.ref))))
            revision = None
        start = self.keep(record('scoped-git.start', dict(folder='scope-'+'1'*32, identity=[1, 2],
             execution_agent=self.tools['agent']), dict(previous=('decision', (revision or approval).ref)),
             version=4 if revision else 3))
        result = b'Revision' if revision else b'Edited'
        proof = dict(grant_sha256=digest(self.grant), copy_sha256='7'*64 if revision else self.preview,
                     edit_sha256=digest(result))
        launch = dict(path=self.tools['agent']['path'], sha256='1'*64, version=version, config_sha256='5'*64)
        evidence = dict(session='88a235dd-3354-49fb-92cf-09ecc75db116', protected=True, closed=True, child='closed',
                        profile=self.admission['profile'], policy_sha256=POLICY, probe_sha256='2'*64,
                        agent_version=version, mxc_sha256=self.tools['mxc']['sha256'],
                        claude_launch=launch, pseudonym=proof)
        launch['config_sha256'] = sdk._binding(dict(plan=plan, approval=approval, start=start,
                                                   revision=revision), evidence)
        sealed = self.keep(record('scoped-git.session', dict(session=evidence), dict(previous=('decision', start.ref))))
        output = canonical_bytes(dict(stdout='ok', stderr=''))
        check = dict(exit=0, meaning='observed-exit-and-output-for-bound-inputs', output=digest(output),
                     input=digest(canonical_bytes({CHECK_FILE: digest(CHECK_BYTES), TARGET: digest(result)})))
        submission = self.keep(records.file_record('scoped-git.submission',
            dict(check=check, paths=[TARGET], pseudonym=proof),
            dict(previous=('decision', sealed.ref), output=('integrity', self.body(output))),
            'body', {TARGET: self.body(result)}, version=4))
        return records.read_work_chain(submission.ref, 'copy', self.service.obj)


class WindowsClaudeCopyRecordsTests(TestCase):
    def setUp(self):
        self.verify = self.enterContext(patch.object(sdk, 'verify_recorded_session', wraps=sdk.verify_recorded_session))
        self.native = self.enterContext(patch('colvia.platforms.windows_architecture.native_windows_architecture',
                                              return_value='x64'))

    def check(self, f, chain):
        verify = history.bind_recorded_review(f.entry, f.service, chain, f.key, True)
        self.assertIsNotNone(verify)
        verify(chain)

    def test_live_plan_start_and_recorded_review(self):
        for arch in ('x64', 'arm64'):
            self.native.return_value = arch
            for mode in ('tracked', 'new', 'untracked'):
                with self.subTest(arch=arch, mode=mode):
                    f = Fixture(arch, mode)
                    proposal = f.plan(preview=True)
                    f.service.store.commit_heads.assert_not_called()
                    self.assertEqual(proposal['agent_version_preview'], OBSERVED)
                    chain = f.round()
                    p = chain['plan']
                    self.assertEqual(p.ref.version, 6 if mode == 'tracked' else 9)
                    self.assertEqual(p.payload['approved_claude_version'], '2.1.353')
                    self.assertEqual(p.payload['agent_selection'], 'installed')
                    self.assertEqual(p.payload['admission']['profile'], f'windows-{arch}-claude-copy-sdk-v1')
                    self.assertIsNone(history.require_submit_release(f.entry, p.payload))
                    history.verify_closed(f.entry, f.service, f.key, {k: v for k,v in chain.items() if k != 'submission'})
                    self.check(f, chain)
                    self.assertEqual(set(self.verify.call_args.args[0]), {'plan','approval','start','session'})
                    self.assertEqual(f.service.reviewed_refs(p, chain['submission']).keys(), {TARGET})
                    sub = chain['submission'].ref
                    self.assertNotEqual(f.service.receipt('accept','copy',sub), f.service.receipt('revise','copy',sub))

    def test_fixed_stale_or_crossed_plan_refused(self):
        for preview in (True, False):
            for change in ('fixed', 'selection', 'version', 'profile', 'architecture'):
                with self.subTest(preview=preview, change=change):
                    f = Fixture()
                    if change == 'selection':
                        f.service.installed_selection = None
                    if change == 'version':
                        f.service.approved_agent_policy = lambda _: (claude_installed_policy(), '2.1.1 (Claude Code)')
                    if change == 'profile':
                        f.admission['profile'] = records.WINDOWS_EXPANDED_AUDITED_PROFILES['x64']
                    if change == 'architecture':
                        f.admission['architecture'] = 'arm64'
                    with self.assertRaises(RecordError):
                        f.plan(preview=preview, automatic_agent=change!='fixed')
                    f.service.store.commit_heads.assert_not_called()

    def test_unconfirmed_grant_never_reaches_the_plan(self):
        from colvia.codec import decode_canonical
        for field in ('manual_review', 'preview_sha256'):
            f = Fixture()
            grant = decode_canonical(f.grant)
            del grant[field]
            f.grant = canonical_bytes(grant)
            with self.subTest(field=field), self.assertRaises(RecordError):
                f.plan()
            f.service.store.commit_heads.assert_not_called()

    def test_only_this_combination_gets_version_fields_and_sdk_session(self):
        f = Fixture()
        chain = f.round()
        p = chain['plan']
        schema = next(s for s in records.schemas() if s.kind == p.ref.kind and s.version == 6)
        for field in ('approved_claude_version','agent_selection','pseudonym_grant'):
            payload = deepcopy(p.payload)
            del payload[field]
            with self.subTest(field=field), self.assertRaises(RecordError):
                schema.payload(payload)
        payload = deepcopy(p.payload)
        payload['admission'].update(agent='codex', profile='colvia-scoped-windows')
        payload['tools']['agent'] = f.tools['agent']
        with self.assertRaises(RecordError):
            schema.payload(payload)
        del payload['approved_claude_version']
        schema.payload(payload)
        evidence = chain['session'].payload['session']
        validate = lambda row, version=1: f.keep(record('scoped-git.session', dict(session=row),
            dict(previous=('decision',chain['start'].ref)), version=version))
        validate(dict(evidence, **{EDITING_COPY_PIN: '6'*64}))
        with self.assertRaises(RecordError):
            validate(evidence, 2)
        for name in evidence:
            with self.subTest(missing=name), self.assertRaises(RecordError):
                row = dict(evidence)
                del row[name]
                validate(row)
        for change in (dict(shell_calls={'count':0,'sha256':'0'*64}), dict(extra=True),
                       dict(claude_headless={}), dict(child='not-launched'), dict(agent_version='other'),
                       {EDITING_COPY_PIN:'invalid'}):
            with self.subTest(change=change), self.assertRaises(RecordError):
                validate(dict(evidence, **change))

    def test_release_architecture_and_original_evidence_are_mandatory(self):
        f = Fixture()
        chain = f.round()
        for release in ('0.7.1', '0.7.2'):
            f.entry.lease.verified.release = release
            self.check(f, chain)
            history.require_submit_release(f.entry, chain['plan'].payload)
        for release in ('0.7.0','0.7.3',None):
            f.entry.lease.verified.release = release
            with self.subTest(release=release), self.assertRaises(RecordError):
                self.check(f, chain)
            with self.assertRaises(RecordError):
                history.require_submit_release(f.entry, chain['plan'].payload)
        f.entry.lease.verified.release = '0.7.1'
        self.native.return_value = 'arm64'
        with self.assertRaises(RecordError):
            self.check(f, chain)
        self.native.return_value = 'x64'
        self.verify.return_value = False
        with self.assertRaises(RecordError):
            self.check(f, chain)
        self.verify.reset_mock(return_value=True)
        f.entry.pointer = {'manifest_sha256': 'c'*64}
        f.entry.home = NS(slots=NS(selection=lambda: (b'',dict(recovery=None))))
        with patch('colvia.updates.release_cleanup.completed_release_version', return_value='0.7.1'):
            self.check(f, chain)
            with self.assertRaises(RecordError):
                history.require_submit_release(f.entry, chain['plan'].payload)

    def test_mutated_seal_or_result_fails_closed(self):
        for field in ('grant', 'copy', 'image', 'checker', 'mxc', 'signer', 'check', 'output',
                      'result', 'body', 'probe_sha256', 'policy_sha256', 'config_sha256', 'title'):
            with self.subTest(field=field):
                f = Fixture()
                chain = f.round()
                plan = chain['plan'].payload
                session = chain['session'].payload['session']
                sub = chain['submission'].payload
                if field == 'grant':
                    plan['pseudonym_grant'] = '0'*64
                elif field == 'copy':
                    session['pseudonym']['copy_sha256'] = '0'*64
                    sub['pseudonym']['copy_sha256'] = '0'*64
                elif field == 'image':
                    session['claude_launch']['sha256'] = '0'*64
                elif field in ('probe_sha256', 'policy_sha256'):
                    session[field] = '0'*64
                elif field == 'config_sha256':
                    session['claude_launch']['config_sha256'] = '0'*64
                elif field == 'title':
                    plan['title'] = 'Unapproved goal'
                elif field in ('checker', 'mxc'):
                    plan['tools'][field]['sha256'] = '0'*64
                elif field == 'signer':
                    plan['tools']['agent']['authenticode_signer_sha256'] = '0'*64
                elif field == 'check':
                    sub['check']['input'] = '0'*64
                elif field == 'output':
                    sub['check']['output'] = '0'*64
                elif field == 'result':
                    sub['pseudonym']['edit_sha256'] = '0'*64
                else:
                    f.bodies[f.body(b'Edited')] = b'Other'
                with self.assertRaises(RecordError):
                    self.check(f, chain)

    def test_revision_rechecks_the_previous_proof_and_minimum_version(self):
        f = Fixture()
        first = f.round(version='2.1.355 (Claude Code)')
        second = f.round(first, '2.1.356 (Claude Code)')
        self.check(f, second)
        self.assertEqual([c.args[0]['start'].ref.version for c in self.verify.call_args_list], [4,3])
        self.assertIn('revision', self.verify.call_args_list[0].args[0])
        self.assertNotIn('revision', self.verify.call_args_list[1].args[0])
        with self.assertRaises(RecordError):
            self.check(f, f.round(first))
        self.verify.side_effect = [True, False]
        with self.assertRaises(RecordError):
            self.check(f, second)

    def pending(self):
        f = Fixture(preview=digest(b'Approved'))
        service = f.service
        chain = f.round()
        approval, plan = chain['approval'], chain['plan']
        service.get = lambda _: (approval, dict(approval=approval, plan=plan))
        service.select_start_tools = lambda *_args, **kw: f.tools
        service.runner.supports_expanded_plan = True
        service.verify_preimage = Mock()
        service.port = Mock()
        service.materialize = Mock()
        service.requires_pseudonym_owner_review = True
        driver = NS(candidate='Approved', ready=lambda:True, review_status=lambda:'confirmed')
        return f, approval, plan, driver

    def test_no_reservation_or_editing_bytes_without_current_local_approval(self):
        f, approval, plan, driver = self.pending()
        service = f.service
        service.publish = Mock()
        service.authority.files.private_directory = Mock(side_effect=RuntimeError('confirmed'))
        with patch('colvia.scoped_git.guard'), patch('colvia.scoped_git.present',return_value=False):
            for expected, review in (
                (None, (plan.ref, driver, None)), (plan.ref, (plan.ref, driver, None)),
                (approval.ref, None), (approval.ref, (approval.ref, driver, None)),
                (approval.ref, (plan.ref, driver, ('unexpected',))),
                (approval.ref, (plan.ref, NS(ready=lambda:False), None)),
                (approval.ref, (plan.ref, NS(**{**vars(driver), 'candidate':'Changed'}), None)),
            ):
                service.pseudonym_owner_review = review
                with self.subTest(expected=expected, review=review), self.assertRaisesRegex(
                        RecordError, 'pseudonym-approval-changed'):
                    service.start('run', 'copy', expected_approval=expected)
            service.authority.files.private_directory.assert_not_called()
            service.publish.assert_not_called()
            service.materialize.assert_not_called()
            service.pseudonym_owner_review = (plan.ref, driver, None)
            with self.assertRaisesRegex(RuntimeError, 'confirmed'):
                service.start('run', 'copy', expected_approval=approval.ref)

    def test_revocation_after_reservation_abandons_without_materializing(self):
        for revoked in ('driver','head'):
            with self.subTest(revoked=revoked):
                f, approval, plan, driver = self.pending()
                service = f.service
                files = service.authority.files
                files.private_directory = files.create_directory = files.create = Mock()
                files.directory_identity = lambda _: [1,2]
                service.edit_root = lambda _: Path('private')
                service.resolve_start = Mock()
                service.runner.start = Mock()
                service.pseudonym_owner_review = (plan.ref, driver, None)
                def reserve(operation, work, expected, pair, **kwargs):
                    self.assertEqual(expected, approval.ref)
                    self.assertEqual(f.keep(pair).ref.version, 3)
                    service.store.head.return_value = pair[0] if revoked == 'driver' else approval.ref
                    if revoked == 'driver':
                        service.pseudonym_owner_review = None
                service.publish = reserve
                with (patch('colvia.scoped_git.guard'), patch('colvia.scoped_git.present',return_value=False),
                      patch('colvia.scoped_git.directory_pin',return_value=[1,2]),
                      self.assertRaisesRegex(RecordError, 'session-abandoned')):
                    service.start('run', 'copy', expected_approval=approval.ref)
                service.materialize.assert_not_called()
                service.runner.start.assert_not_called()
                service.resolve_start.assert_called_once()

    def test_revision_consent_binds_previous_body_masks_and_preview(self):
        f = Fixture()
        chain = f.round(f.round())
        service = f.service
        service.requires_pseudonym_owner_review = True
        driver = NS(candidate='New', ready=lambda:True, review_status=lambda:'confirmed')
        consent = (digest(b'Edited'), b'positions', digest(b'New'))
        plan = chain['plan']
        with patch('colvia.pseudonym_intake.read_review_positions', return_value=b'positions'):
            service.pseudonym_owner_review = (plan.ref, driver, consent)
            service._require_copy_review(plan, chain['revision'], {TARGET:b'Edited'})
            for access in (None, (consent[0],), ('0'*64,*consent[1:]),
                           (consent[0],b'other',consent[2]), (*consent[:2],'0'*64)):
                service.pseudonym_owner_review = (plan.ref, driver, access)
                with self.subTest(access=access), self.assertRaises(RecordError):
                    service._require_copy_review(plan, chain['revision'], {TARGET:b'Edited'})

    def test_no_live_fallback_for_submission_or_accept_and_no_edited_byte_substitution(self):
        f = Fixture()
        chain = f.round()
        service = f.service
        sub = chain.pop('submission')
        service.get = lambda _: (sub, dict(chain, submission=sub))
        with self.assertRaisesRegex(RecordError, 'recorded-review-unproven'):
            service.apply('apply','copy',service.receipt('accept','copy',sub.ref),'Accept')
        service.get = lambda _: (chain['session'], chain)
        with self.assertRaisesRegex(RecordError, 'recorded-review-unproven'):
            service.submit('submit','copy')
        service.verify_closed_session = lambda c: history.verify_closed(f.entry,service,f.key,c)
        service.edit_binding = lambda _: (Path('private'), [1,2])
        service.verify_preimage = Mock()
        service.port = Mock()
        service.materialize = Mock()
        service.runner.check_started = Mock()
        files = service.authority.files
        files.directory_identity = lambda _: [1,2]
        files.read_under = lambda root,name,*a,**kw: (CHECK_BYTES if name.endswith(CHECK_FILE) else b'Changed')
        files.read = lambda path,*a,**kw: (f.grant if path.name == 'grant.json' else
                                            files.read_under(path.parent, path.name))
        with patch('colvia.scoped_git.guard'), self.assertRaisesRegex(RecordError,'pseudonym-copy-unproven'):
            service.submit('submit','copy')
        service.materialize.assert_not_called()
        service.runner.check_started.assert_not_called()
