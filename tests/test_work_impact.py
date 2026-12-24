"""Cross-check permitted ambient changes against denial cases."""
import unittest
from colvia.codec import RecordError
from colvia.presentation import human
from test_foundation_work import WorkFixture
from test_foundation_git_integration import IntegrationFixture, AUTHOR


class Ambient:
    def put(self, path, data):
        p = self.root/path
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(data)

    def accept(self,view,**options):
        return self.service.accept(operation='owner',work='report',receipt=view['receipt'],
                                   statement='accept report only',confirm_excluded=True,**options)

    def test_mixed_project(self):
        before = '<!-- colvia:managed:start -->\nmanaged\n<!-- colvia:managed:end -->\n'
        self.put('AGENTS.md',before)
        self.start()
        for path in ['src/hooks/filter.js','Makefile','.github/workflows/check.yml','.env',
                     '.idea/workspace.xml','.vscode/settings.json','.claude/settings.local.json',
                     'docs/rules/report.md','other.cfg']:
            self.put(path,'never-print-me')
            if hasattr(self,'command'):
                self.command('add','-f','--',path)
        self.put('AGENTS.md','user rules\n'+before)
        self.put('report.md','ok')
        view = self.submit()
        self.assertEqual(view['files'],['report.md'])
        items = view['excluded_changes']['items']
        self.assertEqual(len(items),10)
        self.assertEqual([row.get('attention') for row in items[:3]],
                         ['instructions','instructions','sensitive'])
        self.assertNotIn('never-print-me',str(view)+human(view))
        with self.assertRaisesRegex(RecordError,'confirm-excluded-instructions'):
            self.accept(view)
        self.put('AGENTS.md','user rules\n')
        with self.assertRaisesRegex(RecordError,'outside-scope-change'):
            self.accept(view,confirm_instructions=True)
        self.put('AGENTS.md','user rules\n'+before)
        self.assertEqual(self.accept(view,confirm_instructions=True)['state'],'completed')

    def test_review_rechecks_destination(self):
        self.start()
        self.put('report.md','verified')
        self.put('Makefile','other')
        view = self.submit()
        self.put('report.md','raced')
        with self.assertRaisesRegex(RecordError,'reviewed-files-changed'):
            self.accept(view)

    def test_managed_paths(self):
        self.start()
        self.put('report.md','verified')
        for name in ('colvia','colvia.cmd','.colvia-link.json'):
            with self.subTest(name=name):
                self.put(name,'other')
                error = ('workspace-connection-kind-changed' if name == '.colvia-link.json'
                         and hasattr(self,'command') else 'outside-scope-change')
                with self.assertRaisesRegex(RecordError,error):
                    self.submit()
                (self.root/name).unlink()


class Plain(Ambient,WorkFixture,unittest.TestCase):
    pass


class Repo(Ambient,IntegrationFixture,unittest.TestCase):
    def test_downgrade_unknown_reader_and_origin_privacy(self):
        from colvia.records import link
        from colvia.codec import encode_envelope
        from colvia.graph import Registry
        self.command('remote','add','origin','https://test:synthetic-value@example.invalid/project')
        self.start()
        ref = link(self.service._head('report')[1],'plan')
        raw = self.store.load(ref)
        self.assertNotIn(b'synthetic-value',raw)
        self.assertNotIn('synthetic-value',str(self.service.view('report')))
        registry = self.service.registry
        obj = registry.inspect(ref,raw,required=True)
        self.assertEqual(ref.version,4)
        older = Registry(schema for (kind,version),schema in registry._schemas.items()
                         if (kind,version) != ('work.plan',4))
        with self.assertRaisesRegex(RecordError,'unknown-required-kind'):
            older.inspect(ref,raw,required=True)
        for version in (1,2,3,5):
            with self.subTest(version=version), self.assertRaises(RecordError):
                registry.inspect(*encode_envelope(ref.kind,version,obj.payload,obj.edges),required=True)

    def test_stage_flag_still_matters(self):
        self.start()
        self.put('report.md','verified')
        self.command('update-index','--skip-worktree','report.md')
        with self.assertRaises(RecordError):
            self.submit()

    def test_stale_preview_cannot_replace_more_recent_commit(self):
        preview=self.prepare()
        self.command('commit','--allow-empty','-qm','Intervening commit')
        head=self.command('rev-parse','HEAD')
        with self.assertRaises(RecordError):
            self.integration.apply('integrate',receipt=preview['receipt'],statement='Approve')
        self.assertEqual(head,self.command('rev-parse','HEAD'))

    def test_intervening_commit_and_index_are_preserved(self):
        self.start()
        self.put('report.md','verified')
        self.put('memo.md','independent')
        self.command('add','memo.md')
        self.command('commit','-qm','Independent change')
        head = self.command('rev-parse','HEAD')
        self.put('memo.md','second')
        self.command('add','memo.md')
        self.accept(self.submit())
        preview=self.integration.prepare(operation='prepare',works=['report'],message='Report',identity=AUTHOR)
        self.integration.apply('prepare',receipt=preview['receipt'],statement='Approve')
        self.assertEqual(self.command('rev-parse','HEAD^'),head)
        self.assertEqual(self.command('show','HEAD:memo.md'),b'independent')
        self.assertEqual(self.command('show',':memo.md'),b'second')

    def test_changed_attribute_or_visibility(self):
        self.start()
        self.put('report.md','verified')
        for name, rule in [('.gitattributes','report.md text\n'),('.gitignore','report.md\n')]:
            self.put(name,rule)
            with self.assertRaisesRegex(RecordError,'ordinary-git-basis-changed'):
                self.submit()
            (self.root/name).unlink()

    def test_approved_head_bytes_cannot_change_even_if_index_restored(self):
        self.start()
        self.put('report.md','unreviewed')
        self.command('add','report.md')
        self.command('commit','-qm','Conflicting edit')
        self.command('restore','--source=HEAD^','--staged','report.md')
        self.put('report.md','verified')
        with self.assertRaisesRegex(RecordError,'ordinary-git-basis-changed'):
            self.submit()
