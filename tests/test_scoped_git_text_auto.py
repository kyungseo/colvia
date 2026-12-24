"""Actual Git LF object and CRLF filesystem cases for scoped Git Work."""
from contextlib import closing
import unittest
from unittest.mock import patch

from colvia.effects import PENDING
from colvia.scoped_git_records import PREFIX
from test_scoped_git_candidate import ScopedGitTests

ORIGINAL_LF = b'export const answer = 42;\n'
ORIGINAL_CRLF = b'export const answer = 42;\r\n'
REVIEWED_CRLF = b'export const answer = 43;\r\n'
KNOWN_GIT_BLOB = '64a32fd291e405a963aacf964a021809dd206c46'
OLD_ATTR_ERROR = 'scoped-git-attribute-or-ignore-unsupported'
CHECKER_LF = (
    b"const fs = require('node:fs');\n"
    b"const crypto = require('node:crypto');\n"
    b"const expected = Buffer.from('export const answer = 43;\\r\\n');\n"
    b"const value = fs.readFileSync('value.ts');\n"
    b"if (!value.equals(expected)) process.exit(23);\n"
    b"console.log('COLVIA_TEXT_AUTO_CRLF_OK ' + crypto.createHash('sha256').update(value).digest('hex'));\n"
)


class TextAutoCases(ScopedGitTests):
    def test_accept_across_unrelated_commit_and_stage(self):
        self.add_eol_fixture()
        revision = self.submitted()
        notes = self.root/'notes.md'
        notes.write_bytes(b'committed')
        self.command('add','notes.md')
        self.command('commit','-qm','Independent change')
        notes.write_bytes(b'staged')
        self.command('add','notes.md')
        self.accept(revision)
        self.assertEqual(self.command('show','HEAD:notes.md'),b'committed')
        self.assertEqual(self.command('show',':notes.md'),b'staged')

    def test_identical_commit_on_other_branch_still_stops(self):
        self.add_eol_fixture()
        revision = self.submitted()
        self.command('switch','-qc','different')
        self.accept(revision,error='scoped-git-context-changed')
        self.assertEqual(self.target.read_bytes(),ORIGINAL_CRLF)

    def add_eol_fixture(self):
        self.command('config','core.autocrlf','true')
        self.attributes = self.root/'.gitattributes'
        self.attributes.write_bytes(b'* text=auto\n')
        self.target.write_bytes(ORIGINAL_LF)
        self.checker.write_bytes(CHECKER_LF)
        files = ('.gitattributes','value.ts','check.ts')
        self.command('add','--',*files)
        self.command('commit','-qm','Synthetic text-auto checkout','--',*files)
        for name in files:
            # Force physical checkout rather than reusing Git's clean stat entry.
            (self.root/name).unlink()
        self.command('checkout-index','--force','--',*files)
        self.index = (self.root/'.git/index').read_bytes()
        self.head_git = self.command('rev-parse','HEAD')
        self.git_blob = self.command('rev-parse','HEAD:value.ts').strip().decode('ascii')
        self.assertEqual(self.git_blob, KNOWN_GIT_BLOB)
        self.assertEqual(self.command('cat-file','blob',self.git_blob), ORIGINAL_LF)
        self.assertEqual(self.target.read_bytes(), ORIGINAL_CRLF)
        self.assertEqual(self.checker.read_bytes(), CHECKER_LF.replace(b'\n',b'\r\n'))
        self.assertIn(b'i/lf    w/crlf  attr/text=auto',self.command('ls-files','--eol','--','value.ts'))

    def test_protected_crlf_commit(self):
        from hashlib import sha256
        self.add_eol_fixture()
        self.accept(self.submitted())
        index = (self.root/'.git/index').read_bytes()
        old = self.command('rev-parse','HEAD')
        before = self.stored_acceptances()
        candidate = self.git_candidate()
        from dataclasses import replace
        from colvia.codec import RecordError, encode_envelope
        from colvia.git_integration import key
        from colvia.records import application_registry, link
        registry = application_registry()
        with closing(self.authority.store(readonly=True)) as store:
            state = store.head(key('commit-review'))
            ref = link(registry.inspect(state,store.load(state),required=True),'plan')
            plan = registry.inspect(ref,store.load(ref),required=True)
            self.assertEqual(ref.version,3)
            edges = list(plan.edges)
            i, = plan.payload['links']['accepted']
            edges[i] = replace(edges[i],ref=replace(edges[i].ref,kind='work.head'))
            with self.assertRaisesRegex(RecordError,'git-acceptance-kind-mismatch'):
                registry.inspect(*encode_envelope(ref.kind,3,plan.payload,tuple(edges)),required=True)
        row = candidate['line_endings']['value.ts']
        lf = REVIEWED_CRLF.replace(b'\r\n', b'\n')
        self.assertEqual(row['accepted_sha256'], sha256(REVIEWED_CRLF).hexdigest())
        self.assertEqual(row['git_sha256'], sha256(lf).hexdigest())
        self.assertEqual(row['crlf_count'], 1)
        self.assertEqual(self.git_candidate('show')['line_endings'], candidate['line_endings'])
        self.assertEqual(self.command('show',candidate['commit']+':value.ts'), lf)
        self.git_candidate('apply', receipt='0'*64, error='git-integration-review-changed')
        self.assertEqual(old,self.command('rev-parse','HEAD'))
        self.assertEqual(index,(self.root/'.git/index').read_bytes())
        self.git_candidate('apply',receipt=candidate['receipt'])
        self.assertEqual(self.command('show','HEAD:value.ts'),lf)
        self.assertEqual(self.command('show',':value.ts'),lf)
        self.assertEqual(self.target.read_bytes(),REVIEWED_CRLF)
        self.assertEqual(self.command('diff','--cached','--name-only'),b'report.md\n')
        self.assertEqual(self.command('show',':report.md'),b'Peer staged content\n')
        self.assertEqual(self.stored_acceptances(), before)

    def call_plan(self, error=None):
        git = str(self.git.executable)
        return self.cli('plan','--synthetic-opt-in','--target','value.ts','--title','Change synthetic answer',
                        '--input','check.ts','--arg','check.ts','--mxc',git,'--agent',git,'--checker',git,error=error)

    def approve_plan(self):
        plan = self.call_plan()
        return self.cli('approve','--receipt',plan['receipt'],'--statement','Approve the exact paths')

    def scope_head(self):
        with closing(self.authority.store(readonly=True)) as store:
            return store.root().ref,store.head(PREFIX+self.work_name),store.head(PENDING)

    def run_fake_agent(self, directory, plan):
        self.runner.starts += 1
        self.assertEqual(plan['target'],'value.ts')
        editing = directory/'editing'
        self.assertEqual({entry.name for entry in editing.iterdir()},{'check.ts','value.ts'})
        self.assertEqual((editing/'check.ts').read_bytes(),CHECKER_LF)
        target = editing/'value.ts'
        self.assertEqual(target.read_bytes(),ORIGINAL_CRLF)
        target.write_bytes(REVIEWED_CRLF)
        return {'protected':True,'closed':True,'child':'closed','probe_sha256':'a'*64}

    def check_sealed(self,sealed,scratch,plan,inputs):
        self.runner.checks += 1
        self.assertEqual(set(inputs),{'value.ts','check.ts'})
        self.assertEqual(inputs['check.ts'],CHECKER_LF)
        self.assertEqual(inputs['value.ts'],REVIEWED_CRLF)
        self.assertEqual((sealed/'value.ts').read_bytes(),REVIEWED_CRLF)
        self.assertFalse((sealed/'.gitattributes').exists())
        return {'exit':0,'stdout':'byte-checked CRLF','stderr':''}

    def submitted(self):
        self.approve_plan()
        with patch.object(self.runner,'start',self.run_fake_agent),patch.object(self.runner,'check',self.check_sealed):
            self.cli('start')
            return self.cli('submit')

    def test_history_and_prerequisite_reuse_the_protected_work_record(self):
        from colvia.work_dependencies import _outcome, history as dependency_history, show
        from colvia.work_history import history

        self.add_eol_fixture()
        submitted = self.submitted()
        index = (self.root/'.git/index').read_bytes()
        with closing(self.authority.store(readonly=True)) as store:
            pending = _outcome(self.work_name, store.root().heads, store.load)
            self.assertEqual((pending['state'], pending['status']), ('submission', 'waiting'))
            self.assertEqual(show(store, self.work_name)['items'], [])
            self.assertEqual(dependency_history(store, self.work_name)['items'], [])
            self.assertEqual(history(store, self.work_name)['items'][0]['kind'], 'submit')
        self.accept(submitted)
        with closing(self.authority.store(readonly=True)) as store:
            result = _outcome(self.work_name, store.root().heads, store.load)
            self.assertEqual((result['state'], result['status']), ('acceptance', 'accepted'))
            page = history(store, self.work_name)
            self.assertFalse(page['partial'], page)
            self.assertEqual([item['kind'] for item in page['items']],
                             ['accept', 'effect', 'submit', 'session', 'start', 'approve', 'plan'])
            self.assertTrue(all(item['view_command'] == 'scoped-git view ' + self.work_name
                                for item in page['items']))
        self.assertEqual((self.root/'.git/index').read_bytes(), index)

    def test_git_checkout_preserves_physical_crlf_and_canonical_inputs_through_accept(self):
        self.add_eol_fixture()
        revision = self.submitted()
        self.assertEqual(revision['reviewed'].encode(), REVIEWED_CRLF)
        self.assertEqual(revision['check_output']['stdout'],'byte-checked CRLF')
        self.projection().write_bytes(b'Later LF editing; must not replace reviewed bytes\n')
        self.assertEqual(self.accept(revision)['state'],'acceptance')
        self.assertEqual(self.target.read_bytes(),REVIEWED_CRLF)
        self.assertEqual(self.command('rev-parse','HEAD'),self.head_git)
        self.assertEqual(self.command('cat-file','blob',self.git_blob),ORIGINAL_LF)
        self.original_and_index()
        self.assertEqual(self.stored_acceptances(),1)

    def test_same_scope_revision_keeps_crlf_and_earlier_check(self):
        self.add_eol_fixture()
        first = self.submitted()
        self.cli('revise','--receipt',first['revise_receipt'],
                 '--statement','Update the approved answer once more')
        self.accept(first,error='scoped-git-receipt-changed')
        revised_crlf = b'export const answer = 44;\r\n'

        def edit(directory, plan):
            target = directory/'editing'/plan['target']
            self.assertEqual(target.read_bytes(),REVIEWED_CRLF)
            target.write_bytes(revised_crlf)
            return {'protected':True,'closed':True,'child':'closed','probe_sha256':'b'*64}

        def check(sealed, scratch, plan, inputs):
            self.assertEqual(inputs,{'value.ts':revised_crlf,'check.ts':CHECKER_LF})
            self.assertEqual((sealed/'value.ts').read_bytes(),revised_crlf)
            return {'exit':0,'stdout':'second sealed check','stderr':''}

        with patch.object(self.runner,'start',side_effect=edit), patch.object(self.runner,'check',side_effect=check):
            self.cli('start')
            second = self.cli('submit')
        older = self.cli('view','--revision','1')
        self.assertEqual(older['reviewed'].encode(),REVIEWED_CRLF)
        self.assertEqual(older['check'],first['check'])
        self.assertNotEqual(second['check']['input'],first['check']['input'])
        self.assertEqual(self.target.read_bytes(),ORIGINAL_CRLF)
        self.assertEqual(self.accept(second)['state'],'acceptance')
        self.assertEqual(self.target.read_bytes(),revised_crlf)
        self.assertEqual(self.command('cat-file','blob',self.git_blob),ORIGINAL_LF)
        self.assertEqual(self.stored_acceptances(),1)
        self.original_and_index()

    def test_all_other_effective_attributes_are_refused(self):
        self.add_eol_fixture()
        before = self.scope_head()
        for other in (b'filter=fixture',b'working-tree-encoding=UTF-16',b'ident',b'eol=lf',b'-text'):
            with self.subTest(other=other):
                self.attributes.write_bytes(b'* text=auto\nvalue.ts '+other+b'\n')
                self.call_plan(error=OLD_ATTR_ERROR)
                self.assertEqual(self.scope_head(),before)
                self.assertEqual(self.target.read_bytes(),ORIGINAL_CRLF)
                self.original_and_index()

    def test_worktree_attribute_edit_with_same_effect_refuses_existing_approval(self):
        self.add_eol_fixture()
        self.approve_plan()
        before = self.scope_head()
        self.attributes.write_bytes(self.attributes.read_bytes()+b'# late worktree policy edit\r\n')
        self.cli('start',error='scoped-git-context-changed')
        self.assertEqual(self.scope_head(),before)
        self.assertEqual(self.runner.starts,0)
        self.assertFalse(list(self.authority.root.glob('scope-*')))

    def test_staged_only_attribute_edit_with_same_effect_refuses_existing_approval(self):
        self.add_eol_fixture()
        self.approve_plan()
        before = self.scope_head()
        original = self.attributes.read_bytes()
        self.attributes.write_bytes(original+b'# late index policy edit\r\n')
        self.command('add','--','.gitattributes')
        self.attributes.write_bytes(original)
        new_index = (self.root/'.git/index').read_bytes()
        self.assertNotEqual(new_index,self.index)
        self.cli('start',error='scoped-git-context-changed')
        self.assertEqual(self.scope_head(),before)
        self.assertEqual(self.attributes.read_bytes(),original)
        self.assertEqual((self.root/'.git/index').read_bytes(),new_index)

    def test_autocrlf_change_before_accept_preserves_review_and_original(self):
        self.add_eol_fixture()
        revision = self.submitted()
        before = self.scope_head()
        self.command('config','core.autocrlf','false')
        self.accept(revision,error='scoped-git-context-changed')
        self.assertEqual(self.scope_head(),before)
        self.assertEqual(self.target.read_bytes(),ORIGINAL_CRLF)
        self.assertEqual(self.cli('view')['reviewed'].encode(),REVIEWED_CRLF)
        self.original_and_index()
        self.assertEqual(self.stored_acceptances(),0)

    def test_nested_selected_policy_is_bound_to_an_expanded_plan(self):
        self.add_eol_fixture()
        under=self.root/'src'
        under.mkdir()
        local=under/'.gitattributes'
        local.write_bytes(b'*.ts text=auto\n')
        target=under/'value.ts'
        target.write_bytes(ORIGINAL_LF)
        paths=('src/.gitattributes','src/value.ts')
        self.command('add','--',*paths)
        self.command('commit','-qm','Nested synthetic attributes','--',*paths)
        local.unlink()
        target.unlink()
        self.command('checkout-index','--force','--',*paths)
        self.assertEqual(target.read_bytes(),ORIGINAL_CRLF)
        executable=str(self.git.executable)
        planned=self.cli('plan','--synthetic-opt-in','--target','src/value.ts','--title','Nested scope',
            '--input','check.ts','--arg','check.ts','--mxc',executable,'--agent',executable,'--checker',executable)
        self.assertEqual(planned['targets'],['src/value.ts'])
        self.cli('approve','--receipt',planned['receipt'],'--statement','Approve nested path')
        before=self.scope_head()
        local.write_bytes(local.read_bytes()+b'# late policy edit\r\n')
        self.cli('start',error='scoped-git-context-changed')
        self.assertEqual(self.scope_head(),before)
        self.assertEqual(target.read_bytes(),ORIGINAL_CRLF)

    def set_fixture_rule(self, rule):
        self.attributes.write_bytes(b'value.ts '+rule+b'\n')
        self.command('add','--','.gitattributes')
        self.command('commit','-qm','Synthetic explicit attribute rule','--','.gitattributes')
        self.target.unlink()
        self.command('checkout-index','--force','--','value.ts')
        self.index = (self.root/'.git/index').read_bytes()

    def test_explicit_lf_overrides_checkout_settings_and_preserves_the_reviewed_bytes(self):
        self.add_eol_fixture()
        self.command('config','core.eol','crlf')
        self.set_fixture_rule(b'text=set eol=lf linguist-language=TypeScript')
        self.command('config','core.safecrlf','true')
        self.assertEqual(self.target.read_bytes(),ORIGINAL_LF)
        self.approve_plan()

        reviewed = b'export const answer = 43;\n'
        def edit(directory, plan):
            target = directory/'editing'/plan['target']
            self.assertEqual(target.read_bytes(),ORIGINAL_LF)
            target.write_bytes(reviewed)
            return {'protected':True,'closed':True,'child':'closed','probe_sha256':'a'*64}

        def check(sealed,scratch,plan,inputs):
            self.assertEqual((sealed/'value.ts').read_bytes(),reviewed)
            return {'exit':0,'stdout':'byte-checked LF','stderr':''}

        with patch.object(self.runner,'start',side_effect=edit),patch.object(self.runner,'check',side_effect=check):
            self.cli('start')
            submission = self.cli('submit')
        self.assertEqual(submission['reviewed'].encode(),reviewed)
        self.assertEqual(self.accept(submission)['state'],'acceptance')
        self.assertEqual(self.target.read_bytes(),reviewed)
        self.original_and_index()

    def test_explicit_eol_rejects_mismatched_mixed_bare_cr_and_binary_before_check(self):
        self.add_eol_fixture()
        self.set_fixture_rule(b'text=auto eol=crlf linguist-generated')
        self.approve_plan()
        with patch.object(self.runner,'start',self.run_fake_agent):
            self.cli('start')
        work_head = self.scope_head()
        for bad in (b'LF\n', b'Mixed\nCRLF\r\n', b'BareCR\r', b'Binary\0\r\n'):
            with self.subTest(bad=bad):
                self.projection().write_bytes(bad)
                error = 'scoped-git-eol-text-required' if b'\0' in bad else 'scoped-git-eol-mismatch'
                result = self.cli('submit',error=error)
                self.assertEqual((result['path'],result['attribute'],result['expected_eol']),('value.ts','eol','crlf'))
                self.assertIn('멈춘 단계 · 봉인',result['message'])
                self.assertIn('원본 반영 · 미반영',result['message'])
                self.assertIn('./colvia scoped-git view fixture',result['message'])
                self.assertEqual(self.runner.checks,0)
                self.assertEqual(self.scope_head(),work_head)
                self.assertEqual(self.projection().read_bytes(),bad)
                self.assertEqual(self.target.read_bytes(),ORIGINAL_CRLF)
                self.original_and_index()
        self.projection().write_bytes(REVIEWED_CRLF)
        with patch.object(self.runner,'check',self.check_sealed):
            submission = self.cli('submit')
        self.assertEqual(self.accept(submission)['state'],'acceptance')

    def test_staged_explicit_attribute_override_refuses_before_approval(self):
        self.add_eol_fixture()
        self.set_fixture_rule(b'text eol=crlf')
        self.attributes.write_bytes(b'value.ts text eol=lf\n')
        self.command('add','--','.gitattributes')
        self.attributes.write_bytes(b'value.ts text eol=crlf\n')
        staged = (self.root/'.git/index').read_bytes()
        before = self.scope_head()
        self.call_plan(error=OLD_ATTR_ERROR)
        self.assertEqual(self.scope_head(),before)
        self.assertEqual((self.root/'.git/index').read_bytes(),staged)

    def test_direct_attribute_refusal_reports_setting_without_switching_modes(self):
        self.add_eol_fixture()
        for value, name in ((b'-text','text'),(b'text=unset','text'),(b'text=set','text'),
                            (b'text','text'),(b'text=input','text'),(b'crlf','crlf'),
                            (b'diff=example','diff'),(b'merge=example','merge'),(b'filter=example','filter'),
                            (b'ident','ident'),(b'working-tree-encoding=UTF-16','working-tree-encoding'),
                            (b'eol=native','eol'),(b'linguist-unrecognized=example','linguist-unrecognized')):
            with self.subTest(value=value):
                self.attributes.write_bytes(b'value.ts '+value+b'\n')
                result = self.call_plan(error=OLD_ATTR_ERROR)
                self.assertEqual(result['attribute'],name)
                self.assertEqual(result['path'],'value.ts')
                self.assertIn('Git 속성',result['message'])
                self.assertNotIn('일반 Work',result['message'])

    def test_nested_add_delete_and_rename_bind_destination_line_endings(self):
        self.add_eol_fixture()
        nested = self.root/'src'
        nested.mkdir()
        (nested/'.gitattributes').write_bytes(
            b'*.ts text=auto eol=crlf linguist-vendored\nreplacement.ts text=auto eol=lf\n')
        (nested/'remove.ts').write_bytes(b'Delete me\n')
        (nested/'rename.ts').write_bytes(b'Rename me\n')
        paths = ('src/.gitattributes','src/remove.ts','src/rename.ts')
        self.command('add','--',*paths)
        self.command('commit','-qm','Synthetic nested paths','--',*paths)
        for name in paths:
            (self.root/name).unlink()
        self.command('checkout-index','--force','--',*paths)
        self.index = (self.root/'.git/index').read_bytes()
        executable = str(self.git.executable)
        plan = self.cli('plan','--synthetic-opt-in','--add','src/add.ts','--delete','src/remove.ts',
            '--rename','src/rename.ts','src/replacement.ts','--title','Change nested scoped files',
            '--input','check.ts','--arg','check.ts','--mxc',executable,'--agent',executable,
            '--checker',executable)
        self.cli('approve','--receipt',plan['receipt'],'--statement','Approve nested scoped files')

        edited = {}
        def edit(directory, _plan):
            root = directory/'editing'/'src'
            self.assertEqual((root/'replacement.ts').read_bytes(),b'Rename me\r\n')
            (root/'add.ts').write_bytes(b'Added\r\n')
            edited['root'] = root
            return {'protected':True,'closed':True,'child':'closed','probe_sha256':'a'*64}

        def check(sealed,_scratch,_plan,_inputs):
            self.assertEqual((sealed/'src/replacement.ts').read_bytes(),b'Renamed\n')
            self.assertEqual((sealed/'src/add.ts').read_bytes(),b'Added\r\n')
            return {'exit':0,'stdout':'byte-checked nested files','stderr':''}

        with patch.object(self.runner,'start',side_effect=edit),patch.object(self.runner,'check',side_effect=check):
            self.cli('start')
            rejected = self.cli('submit',error='scoped-git-eol-mismatch')
            self.assertEqual((rejected['path'],rejected['expected_eol']),('src/replacement.ts','lf'))
            (edited['root']/'replacement.ts').write_bytes(b'Renamed\n')
            review = self.cli('submit')
        self.assertEqual(self.accept(review)['state'],'acceptance')
        self.assertFalse((nested/'rename.ts').exists())
        self.assertFalse((nested/'remove.ts').exists())
        self.assertEqual((nested/'replacement.ts').read_bytes(),b'Renamed\n')
        self.assertEqual((nested/'add.ts').read_bytes(),b'Added\r\n')
        self.original_and_index()

    def test_policy_filename_and_case_alias_are_rejected_as_targets(self):
        self.add_eol_fixture()
        executable = str(self.git.executable)
        plan = ('--synthetic-opt-in','--title','Synthetic policy target','--input','check.ts',
                '--arg','check.ts','--mxc',executable,'--agent',executable,'--checker',executable)
        before = self.scope_head()
        requests = (('--target','src/.gitattributes'),('--add','src/.GITATTRIBUTES'),
                    ('--delete','src/.gitattributes'),('--rename','value.ts','src/.GITATTRIBUTES'))
        for change in requests:
            with self.subTest(change=change):
                self.cli('plan',*plan,*change,error='scoped-git-unsupported-filename')
                self.assertEqual(self.scope_head(),before)

    def test_explicit_eol_preimage_mismatch_stops_an_unapproved_whole_file_rewrite(self):
        self.add_eol_fixture()
        self.set_fixture_rule(b'text=auto eol=lf')
        self.target.write_bytes(ORIGINAL_CRLF)
        initial = self.scope_head()
        failure = self.call_plan(error='scoped-git-eol-preimage-mismatch')
        self.assertEqual((failure['path'],failure['expected_eol']),('value.ts','lf'))
        self.assertEqual(self.target.read_bytes(),ORIGINAL_CRLF)
        self.assertEqual(self.scope_head(),initial)
        self.original_and_index()

    def test_apply_rechecks_the_stored_explicit_eol_bytes_before_effect_reservation(self):
        self.add_eol_fixture()
        self.set_fixture_rule(b'text=auto eol=crlf')
        self.approve_plan()
        with patch.object(self.runner,'start',self.run_fake_agent):
            self.cli('start')
        altered = b'Legacy unchecked LF\n'
        self.projection().write_bytes(altered)

        def check(sealed,_scratch,_plan,_inputs):
            self.assertEqual((sealed/'value.ts').read_bytes(),altered)
            return {'exit':0,'stdout':'sealed invalid legacy fixture','stderr':''}

        with patch('colvia.scoped_git.require_line_endings',return_value=None), \
             patch.object(self.runner,'check',side_effect=check):
            submission = self.cli('submit')
        previous = self.scope_head()
        self.accept(submission,error='scoped-git-eol-mismatch')
        self.assertEqual(self.scope_head(),previous)
        self.assertEqual(self.target.read_bytes(),ORIGINAL_CRLF)
        self.assertEqual(self.stored_acceptances(),0)
        self.original_and_index()

    def test_external_linguist_only_policy_cannot_extend_the_approved_tree(self):
        self.add_eol_fixture()
        self.set_fixture_rule(b'text=auto eol=lf')
        external=(self.root.parent/'untrusted-attrs')
        external.write_bytes(b'value.ts linguist-generated\n')
        self.command('config','core.attributesFile',str(external))
        result = self.call_plan(error=OLD_ATTR_ERROR)
        self.assertEqual((result['path'],result['attribute']),('value.ts','linguist-generated'))

    def test_explicit_text_accepts_git_printable_controls_and_an_unterminated_line(self):
        from colvia.scoped_git_attributes import require_line_endings

        for ending, body in (('lf',b'a\x0cb\x1bc\x08d\t\nline'),('crlf',b'line without a terminator')):
            with self.subTest(ending=ending):
                require_line_endings({'value.ts':body},{'value.ts':ending})

    def test_staged_only_eol_preserves_legacy_text_auto_observation(self):
        self.add_eol_fixture()
        actual = self.attributes.read_bytes()
        self.attributes.write_bytes(b'* text=auto eol=lf\n')
        self.command('add','--','.gitattributes')
        self.attributes.write_bytes(actual)
        self.approve_plan()
        self.attributes.write_bytes(b'* text=auto eol=lf\n')
        self.cli('start',error=OLD_ATTR_ERROR)
        self.assertEqual(self.runner.starts,0)

    def test_local_override_cannot_grant_text_auto(self):
        before = self.scope_head()
        info = self.root/'.git/info/attributes'
        info.write_bytes(b'* text=auto\n')
        self.call_plan(error=OLD_ATTR_ERROR)
        self.assertEqual(self.scope_head(),before)
        info.unlink()
        (self.root/'.gitattributes').write_bytes(b'* text=auto\n')
        self.call_plan(error=OLD_ATTR_ERROR)
        self.assertEqual(self.scope_head(),before)


def load_tests(loader, _standard_tests, _pattern):
    # The shared fixture has its own suite. Run only the subclasses' new cases.
    return unittest.TestSuite(TextAutoCases(name) for name in loader.getTestCaseNames(TextAutoCases)
                              if name in vars(TextAutoCases))
