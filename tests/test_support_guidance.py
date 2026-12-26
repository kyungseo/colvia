"""Check the installed guide routes and parse their examples without running any action."""
from pathlib import Path
import unittest

from colvia import cli, manager_entry
from colvia.guide_topics import GUIDE_FILES


def guide(topic=None):
    root = Path(__file__).resolve().parents[1] / 'adapters' / 'foundation-work'
    return (root / GUIDE_FILES[topic]).read_text(encoding='utf-8')


class SupportGuidanceTests(unittest.TestCase):
    def test_general_check_starts_with_the_installed_manager(self):
        entry = guide()
        request = 'Colvia 좀 점검해 줘'
        route, = [line for line in entry.splitlines() if request in line]
        self.assertIn('`guide recovery`', route)
        self.assertIn('`--json doctor`', route)
        self.assertLess(entry.index(route), entry.index('manage update-check'))
        recovery = guide('recovery')
        opening = recovery.split('\n\n')[1]
        for item in (request, 'installed', 'read-only', '`--json doctor`'):
            self.assertIn(item, opening)
        self.assertIn('0.7.0', recovery)
        self.assertIn('0.7.1', recovery)
        for command in ('--json ordinary view WORK_ID', '--json scoped-git view WORK_ID',
                        'update-status OPERATION_ID'):
            self.assertIn(command, recovery)

    def test_local_report_and_issue_draft_use_distinct_entry_points(self):
        recovery = guide('recovery')
        self.assertIn('`--json failure-report`', recovery)
        self.assertIn('`guide management`', recovery)
        draft, = [code for code in recovery.split('`')[1::2] if code.startswith('--json work report-draft ')]
        args = cli.parser(managed=True).parse_args(draft.split())
        self.assertEqual((args.group, args.action, args.work, args.channel),
                         ('work', 'report-draft', 'WORK_ID', 'bug'))
        self.assertIn('--channel security', recovery)
        management = guide('management').split('## Check status and save a local report')[1].split('## ')[0]
        self.assertIn('approval', management)
        self.assertLess(management.index('approval'), management.index('--save RECEIPT'))
        commands = {part.split()[0]: part.split() for part in management.split('`')[1::2]
                    if part.startswith('--') and not part.startswith('--json')}
        doctor, report = [part.split() for part in management.split('`')[1::2]
                          if part.startswith('--json ')]
        self.assertIn('colvia-support.json', management)
        self.assertIn('Never attach or upload', management)
        parser = manager_entry.parser(bound=True)
        root = commands['--project-root']
        for selector in ([], root, root + commands['--work'], commands['--update']):
            check = parser.parse_args(doctor + selector)
            cmd = report + selector + commands['--output-dir']
            preview = parser.parse_args(cmd)
            saved = parser.parse_args(cmd + commands['--save'])
            self.assertEqual((check.command, saved.command), ('doctor', 'failure-report'))
            self.assertTrue(check.json and preview.json and saved.json)
            self.assertIsNone(preview.save)
            self.assertEqual(saved.save, 'RECEIPT')
