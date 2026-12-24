"""Ordinary Work excludes incidental changes without adopting their content."""
import unittest
from unittest.mock import patch

from colvia import configuration_evidence as config
from colvia.codec import RecordError
from colvia.records import link
from colvia.work import WorkService
from test_foundation_work import WorkFixture
from test_foundation_work_git import GitWorkFixture


EDITOR = '.vscode/settings.json'
IDE = '.idea/workspace.xml'
SESSION = 'tools.code-workspace'


def mixed(size, task='run-local'):
    return ('{/* settings */ "editor.fontSize":%d,'
            '"terminal.integrated.env.windows":{"MODE":"%s"},'
            '"extension.value":"https://example.invalid/*data*/",}' % (size, task))


def project(x, task='run-local'):
    return ('<project version="4"><component name="RunManager"><configuration name="%s"/></component>'
            '<component name="WindowStateProjectService"><state key="Run" x="%d" y="42">'
            '<screen x="0" y="0" width="800" height="600"/></state></component></project>' % (task, x))


def session(size, folder='docs'):
    return ('{"folders":[{"path":"%s"}],"settings":{"[python]":{"editor.fontSize":%d},'
            '"files.autoSave":"off"}}' % (folder, size))


class ConfigurationTests(unittest.TestCase):
    def test_binding_covers_unknown_fields_types_order_and_removal(self):
        def check(text):
            return config.projection(EDITOR,text.encode())
        self.assertEqual(check(mixed(12)),check(mixed(15).replace('/* settings */','// note\n')))
        self.assertNotEqual(check(mixed(12)),check(mixed(12,'other')))
        self.assertNotEqual(check(mixed(12)),check('{"editor.fontSize":12}'))
        vals = ['0','-0','false','0.0','"0"','null','[]','{}','{"a":1,"b":2}','{"b":2,"a":1}']
        self.assertEqual(len({check('{"plugin":'+v+'}') for v in vals}),len(vals))
        self.assertNotEqual(check('{"editor.fontSize":true}'),check('{}'))
        self.assertNotEqual(check('{"run":{"editor.fontSize":14}}'),check('{"run":{}}'))
        self.assertNotEqual(check('{"files.autoSave":"off"}'),check('{}'))

    def test_unparseable_is_not_empty(self):
        for text in (r'{"key":1,"\u006bey":2}', '{,}', '{"k":[,]}', '{"k":1/*x*/2}',
                     '{"k":NaN}', '{"k":1,,}', '{"a":1} /*','[]','{"a":'+'['*102+']'*102+'}'):
            self.assertIsNone(config.projection(EDITOR,text.encode()),text)
        for xml in (b'<!DOCTYPE project><project/>', b'<project xmlns="urn:test"/>', b'<broken',
                    b'<project><?action activate?></project>', b'<project>\0</project>'):
            self.assertIsNone(config.projection(IDE,xml))
        self.assertEqual(config.projection(IDE,project(1).encode()),config.projection(IDE,project(2).encode()))
        self.assertNotEqual(config.projection(IDE,project(1).encode()),
                            config.projection(IDE,project(1).replace('x="1"','command="1"').encode()))

    def test_unknown_control_roles_and_metadata_modes(self):
        from colvia.outside_review import check_live_exclusions
        for path in ['package.json','services/build.gradle.kts','pyproject.toml','workflow/permissions/a.md',
                     'x/AGENTS.md','nested/tasks.json','.new/rules/one.md','.vscode/launch.json',
                     'tools/start.sh','foo.code-workspace'.upper(),'bin/run']:
            e = dict(path=path,mode='100755' if path=='bin/run' else '100644',kind='regular')
            with self.subTest(path=path),self.assertRaisesRegex(RecordError,'outside-scope-change'):
                check_live_exclusions(None, [], [e], [e])


class Journey:
    def setUp(self):
        super().setUp()
        from legacy_work_plans import legacy_plan
        legacy_plan(self)

    def write(self, path, body):
        p = self.root/path
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(body,encoding='utf-8')
        return p

    def accept_review(self, result):
        return self.service.accept(operation='accept',work='report',receipt=result['receipt'],
                                   statement='reviewed scope only',confirm_excluded=True)

    def test_approved_to_accepted_across_multiple_tools(self):
        paths = {IDE:project,EDITOR:mixed,SESSION:session}
        for path, sample in paths.items():
            self.write(path,sample(12))
        if isinstance(self,GitWorkFixture):
            self.command('add','--',EDITOR,SESSION)
            self.command('commit','-qm','Track settings')
        view = self.service.plan(operation='plan',work='report',title='Report',goal='Draft',
                                 scope=('report.md',),checks=['Review'])
        self.assertNotIn('run-local',str(view))
        _,head = self.service._head('report')
        plan = self.service._object(link(head,'plan'))
        self.assertEqual(plan.ref.version,3)
        self.assertNotIn('run-local',str(plan.payload))
        self.assertEqual(set(plan.payload['settings_evidence']),set(paths))
        self.service.approve(operation='approve',work='report',receipt=view['receipt'],statement='yes')
        for path, sample in paths.items():
            self.write(path,sample(14))
        self.write('~$document.docx','busy')
        self.write('.DS_Store','state')
        self.service.start(operation='start',work='report')
        self.write('report.md','approved')
        self.write('memo.txt','unrelated')
        self.service = WorkService(self.store,self.service.workspace)
        result = self.service.submit(operation='submit',work='report',summary='draft',
                                     checks=[dict(name='Review',status='passed',detail='ok')])
        self.assertEqual(result['files'],['report.md'])
        self.assertEqual(result['excluded_changes']['count'],6)
        self.assertNotIn('run-local',str(result))
        for path, sample in paths.items():
            self.write(path,sample(15,'changed'))
            with self.assertRaisesRegex(RecordError,'outside-scope-change'):
                self.accept_review(result)
            self.write(path,sample(16))
        self.assertEqual(self.accept_review(result)['state'],'completed')
        self.assertEqual((self.root/EDITOR).read_text(),mixed(16))

    def test_control_addition_and_removal_before_start(self):
        a = self.write(IDE,project(12))
        b = self.write(EDITOR,'{"editor.fontSize":12}')
        plan = self.service.plan(operation='plan',work='report',title='Report',goal='Draft',
                                 scope=('report.md',),checks=['Review'])
        self.service.approve(operation='approve',work='report',receipt=plan['receipt'],statement='go')
        original = self.store.root().ref
        for path, changed, restored in [(a,'<project/>',project(16)),(b,mixed(16),'{"editor.fontSize":16}')]:
            path.write_text(changed)
            with self.assertRaisesRegex(RecordError,'plan-baseline-changed'):
                self.service.start(operation='start',work='report')
            self.assertEqual(self.store.root().ref,original)
            path.write_text(restored)
        self.service.start(operation='start',work='report')

    def test_removing_or_replacing_controls_never_authorizes_them(self):
        p = self.write(EDITOR,mixed(14))
        self.start()
        self.write('report.md','ok')
        for text in ['{}','{"editor.fontSize":14}',mixed(14,'other'),'{',None]:
            if text is None:
                p.unlink()
            else:
                p.write_text(text)
            head = self.store.root().ref
            with self.assertRaisesRegex(RecordError,'outside-scope-change'):
                self.submit()
            self.assertEqual(self.store.root().ref,head)
        p.write_text(mixed(15))
        self.assertEqual(self.submit()['files'],['report.md'])


class PlainTests(Journey,WorkFixture,unittest.TestCase):
    def test_legacy_and_unreadable_evidence_stay_strict(self):
        p = self.write(EDITOR,mixed(14))
        with patch.object(config,'capture',return_value={}):
            self.start()
        self.write('report.md','draft')
        p.write_text('{}')
        with self.assertRaisesRegex(RecordError,'outside-scope-change'):
            self.submit()
        p.write_text(mixed(14))
        self.assertEqual(self.submit()['files'],['report.md'])

    def test_resume_and_revise_use_same_check(self):
        p = self.write(EDITOR,mixed(14))
        self.start()
        self.write('report.md','draft')
        result = self.submit()
        self.service.revise(operation='revise',work='report',receipt=result['receipt'],statement='improve')
        p.write_text('{}')
        self.assertEqual(self.service.view('report')['rework']['submission_check']['error'],'outside-scope-change')
        with self.assertRaisesRegex(RecordError,'outside-scope-change'):
            self.submit(operation='submit2')
        p.write_text(mixed(17))
        self.assertEqual(self.service.view('report')['rework']['submission_check']['status'],'scope-checked')
        self.assertEqual(self.submit(operation='submit3')['revision'],2)

    def test_no_approval_of_settings_created_after_snapshot(self):
        self.start()
        self.write('report.md','ok')
        p = self.write(EDITOR,'{"editor.fontSize":16}')
        result = self.submit()
        p.write_text(mixed(16))
        with self.assertRaisesRegex(RecordError,'outside-scope-change'):
            self.accept_review(result)

    def test_before_start_never_adopts_an_unclassified_source_or_a_target(self):
        view = self.plan()
        self.service.approve(operation='approve',work='report',receipt=view['receipt'],statement='yes')
        self.write('.DS_Store','metadata')
        for path in ('report.md','source.csv','new.txt','.client/private.dat','AGENTS.md'):
            file = self.root/path
            original = file.read_bytes() if file.exists() else None
            self.write(path,'new bytes')
            with self.subTest(path=path), self.assertRaisesRegex(RecordError,'plan-baseline-changed'):
                self.service.start(operation='start',work='report')
            if original is None:
                file.unlink()
            else:
                file.write_bytes(original)
        self.service.start(operation='start',work='report')

    def test_settings_rechecked_during_accept(self):
        p = self.write(EDITOR,mixed(12))
        self.start()
        self.write('report.md','draft')
        result = self.submit()
        publish = self.service._publish
        def replace_before_publish(*args,**kwargs):
            p.write_text(mixed(14,'changed'))
            return publish(*args,**kwargs)
        with patch.object(self.service,'_publish',side_effect=replace_before_publish), \
                self.assertRaisesRegex(RecordError,'outside-scope-change'):
            self.accept_review(result)
        self.assertEqual(self.service.view('report')['state'],'review')


class GitTests(Journey,GitWorkFixture,unittest.TestCase):
    def test_ignored_is_not_captured(self):
        self.write('.gitignore',EDITOR+'\n')
        self.write(EDITOR,mixed(13))
        self.start()
        _,head = self.service._head('report')
        self.assertEqual(link(head,'plan').version,2)
        self.write(EDITOR,mixed(16))
        self.write('report.md','draft')
        self.assertNotIn('excluded_changes',self.submit())
