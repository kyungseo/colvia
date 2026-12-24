"""Windows startup refusals retain the specific stage without retaining provider data."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from colvia.codec import RecordError
from colvia.platforms.claude_extensions import catalog, windows_inventory, windows_feature_environment
from colvia.platforms.windows_claude_events import PRINT_START_ERROR, verify_init
from colvia.platforms.windows_claude_worker import ClaudeWorkerFailure, run
from colvia.platforms.windows_scoped_git import ScopedRunner, _closed_print_failure


class StartupDiagnosticTests(unittest.TestCase):
    def test_catalog_refusals(self):
        for code, raw, kind in (
            (1,b'[]','exit'), (0,b' '*262145,'limit'), (0,b'private text','json'),
            (0,b'{"plugins":[]}', 'wrapped'), (0,b'null','shape'), (0,b'[{}]','id'),
            (0,b'[{"id":"private@external"}]','id'),
            (0,b'[{"id":"same@builtin"},{"id":"same@builtin"}]','duplicate'),
        ):
            with self.subTest(kind=kind), self.assertRaises(RecordError) as caught:
                catalog(SimpleNamespace(code=code,stdout=raw))
            self.assertEqual(caught.exception.code,'scoped-git-windows-claude-catalog-'+kind)
            outcome=ScopedRunner._preflight_failure(caught.exception)
            self.assertEqual(outcome['start_issue'],'scoped-git-claude-extension-inventory-unproven')
            self.assertEqual(outcome['first_failure'],caught.exception.code)
            self.assertEqual(outcome['child'],'not-launched')

    def test_catalog_transport_and_reused_profile_fail_before_job(self):
        from colvia.platforms import windows_process
        environment=dict(os.environ,SYSTEMROOT='C:/Windows')
        with patch.dict(os.environ,environment,clear=True):
            for issue, ending in (
                ('process-timeout','catalog-timeout'),
                ('process-output-limit','catalog-limit'),
                ('windows-child-closure-unknown','closure-unknown'),
                ('process-cancelled','process-cancelled'),
            ):
                with TemporaryDirectory() as root, patch.object(
                    windows_process,'run',side_effect=RecordError(issue)
                ) as transport, self.assertRaisesRegex(RecordError,ending):
                    windows_inventory(Path(root)/'claude.exe',root)
                transport.assert_called_once()
            with TemporaryDirectory() as root, patch.object(windows_process,'run') as transport:
                (Path(root)/'claude-catalog').mkdir()
                with self.assertRaisesRegex(RecordError,'catalog-profile'):
                    windows_inventory(Path(root)/'claude.exe',root)
                transport.assert_not_called()

    def test_anonymous_catalog_and_launch_preserve_existing_paths_same_feature_flags(self):
        from colvia.platforms import windows_process
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            login=root/'existing-login'
            login.mkdir()
            source=dict(USERPROFILE=str(root/'real-user'),CLAUDE_CONFIG_DIR=str(login),PATH='system',
                        LOCALAPPDATA='existing-local',APPDATA='existing-roaming')
            context=windows_feature_environment(source)
            self.assertTrue(all(context[k]==v for k,v in source.items()))
            self.assertNotIn('CLAUDE_CODE_DISABLE_FEATURE_FLAGS',source)
            with patch.dict(os.environ,{'SYSTEMROOT':tmp,'CLAUDE_CONFIG_DIR':str(login)},clear=True), patch.object(
                    windows_process,'run',return_value=SimpleNamespace(code=0,stdout=b'[{"id":"dynamic@builtin"}]')) as transport:
                self.assertEqual(windows_inventory('claude',root),('dynamic@builtin',))
            discovery=transport.call_args.kwargs
            self.assertEqual(discovery['env']['CLAUDE_CONFIG_DIR'],str(root/'claude-catalog'))
            self.assertNotEqual(discovery['env']['CLAUDE_CONFIG_DIR'],context['CLAUDE_CONFIG_DIR'])
            for name in ('CLAUDE_CODE_DISABLE_FEATURE_FLAGS','CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC','DISABLE_TELEMETRY'):
                self.assertEqual(discovery['env'][name],context[name])
            self.assertEqual(discovery['cwd'],root/'claude-catalog')
            self.assertIn('--safe-mode',transport.call_args.args[0])

    def test_both_live_init_paths_share_specific_strict_refusals(self):
        for route_error, permission in ((PRINT_START_ERROR,'dontAsk'),
                                        ('group-worker-claude-inventory-mismatch','manual')):
            baseline=dict(plugins=[],skills=[],tools=['Read'],permissionMode=permission,mcp_servers=[])
            def check(row, cwd=True):
                return verify_init(row,cwd_matches=cwd,tools={'Read'},
                                   permissions=(permission,),error=route_error)
            check(baseline)
            for field in ('plugins','skills'):
                for kind, value in (('missing',None),('invalid',{}),('active',['private-entry'])):
                    row=dict(baseline)
                    if kind=='missing':
                        del row[field]
                    else:
                        row[field]=value
                    with self.assertRaises(RecordError) as caught:
                        check(row)
                    code='scoped-git-windows-claude-init-'+field+'-'+kind
                    self.assertEqual(caught.exception.code,code)
                    self.assertEqual(_closed_print_failure(caught.exception,True)['first_failure'],code)
                    self.assertNotIn('private-entry',str(caught.exception))
            for field, value in (('tools',['Read','Read']),('permissionMode','other'),('mcp_servers',None)):
                with self.assertRaises(RecordError) as caught:
                    check(dict(baseline,**{field:value}))
                self.assertTrue(caught.exception.code.startswith('scoped-git-windows-claude-init-'))
            with self.assertRaisesRegex(RecordError,'init-cwd'):
                check(baseline,False)

    def test_parallel_catalog_refusal_retains_stage_and_closure(self):
        for code, state in (('scoped-git-windows-claude-catalog-exit','not-started'),
                            ('windows-pipe-closure-unknown','unknown')):
            with (
                patch('colvia.platforms.claude_extensions.windows_inventory',side_effect=RecordError(code)),
                patch('colvia.platforms.windows_job.JobAPI') as job,
                self.assertRaises(ClaudeWorkerFailure) as caught,
            ):
                run('cli',os.getcwd(),[],'s',{'TEMP':os.getcwd()},'synthetic',
                    cancelled=Event(),startup_seconds=1)
            self.assertEqual(caught.exception.code,code)
            self.assertEqual(caught.exception.diagnostics['first_failed'],'extension-inventory')
            self.assertEqual(caught.exception.diagnostics['execution'],state)
            job.assert_not_called()
