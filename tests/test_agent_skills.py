"""Account-local first-connection registration and exact-plan removal."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

from colvia.agent_skills import ASSET, RECORD, AgentSkills, after_activation, render_status, verified_skill
from colvia.codec import RecordError
from colvia.connect_plan import preview_lines
from colvia.management import ManagerHome
from colvia.manager_entry import parser, run
from colvia.updates.lease import RuntimeLease

import test_complete_removal as complete
import test_foundation_installation as installation
import test_foundation_uninstall as uninstall


BODY = b'---\nname: colvia-connect\n---\nConnect a local folder.\n'


@unittest.skipUnless(sys.platform == 'darwin', 'APFS file-identity fixture')
class AgentSkillTests(unittest.TestCase):
    def setUp(self):
        sandbox = self.enterContext(TemporaryDirectory())
        self.base = Path(sandbox).resolve()
        self.profile = self.base/'profile'
        self.profile.mkdir(mode=0o700)
        self.home = ManagerHome.create(self.base/'home', os_name='macos', architecture='arm64')
        self.service = AgentSkills(self.home, profile=self.profile)
        self.left, self.right = (self.service.directory(name)/'SKILL.md' for name in ('.agents', '.claude'))

    def enable(self, body=BODY):
        return self.service.reconcile(body, choice='enabled')

    def test_status_later_and_decline_never_write_to_either_skill_home(self):
        self.assertEqual(self.service.status()['choice'], 'unset')
        self.assertEqual(self.service.reconcile(BODY)['choice'], 'unset')
        self.assertFalse((self.home.root/RECORD).exists())
        self.assertFalse(any(self.profile.iterdir()))
        self.service.reconcile(None, choice='declined')
        self.service.reconcile(BODY)
        self.assertFalse(any(self.profile.iterdir()))

    def test_retries_registration_and_upgrade_without_overwriting_edited_copy(self):
        def interrupt(*_):
            raise RuntimeError('synthetic interruption after durable intent')

        with self.assertRaises(RuntimeError):
            self.service.reconcile(BODY, choice='enabled', checkpoint=interrupt)
        self.enable()
        self.assertEqual(self.left.read_bytes(), BODY)
        self.assertEqual(self.right.read_bytes(), BODY)
        self.left.write_text('My edits.', encoding='utf-8')
        revised = BODY + b'Updated.\n'
        with self.assertRaises(RuntimeError):
            self.service.reconcile(revised, checkpoint=interrupt)
        self.service.reconcile(revised)
        self.assertEqual(self.left.read_text(), 'My edits.')
        self.assertEqual(self.right.read_bytes(), revised)

    def test_removal_checks_same_directory_and_ledger_again(self):
        self.enable()
        plan = self.service.removal_plan()
        parked = self.left.parent.with_name('user-moved')
        self.left.parent.rename(parked)
        self.left.parent.mkdir(mode=0o700)
        (parked/'SKILL.md').rename(self.left)
        self.assertEqual(self.service.remove_reviewed(plan), [str(self.left)])
        self.assertEqual(self.left.read_bytes(), BODY)
        self.assertFalse(self.right.exists())
        self.enable()
        plan = self.service.removal_plan()
        self.service.reconcile(BODY + b'New.')
        self.assertEqual(self.service.remove_reviewed(plan), [str(self.right)])
        self.assertEqual(self.right.read_bytes(), BODY + b'New.')

    def test_roll_back_before_skill_then_reapply_choice(self):
        self.enable()
        self.service.reconcile(None)
        self.assertEqual(self.service.status()['choice'], 'enabled')
        self.assertFalse(self.left.exists())
        self.assertFalse(self.right.exists())
        self.service.reconcile(BODY)
        self.assertEqual(self.left.read_bytes(), BODY)
        self.assertEqual(self.right.read_bytes(), BODY)
        self.service.reconcile(None, choice='declined')
        self.service.reconcile(BODY)
        self.assertFalse(self.left.exists())
        self.assertFalse(self.right.exists())

    def test_same_bytes_or_symlink_owned_by_user_are_preserved(self):
        outside = self.base/'outside'
        outside.mkdir()
        (self.profile/'.agents').symlink_to(outside, target_is_directory=True)
        self.right.parent.mkdir(parents=True, mode=0o700)
        self.right.write_bytes(BODY)
        before = self.right.stat().st_ino
        self.enable(BODY + b'Other.')
        self.assertFalse(any(outside.iterdir()))
        self.assertEqual(self.right.read_bytes(), BODY)
        self.assertEqual(self.right.stat().st_ino, before)
        self.assertEqual(self.service.removal_plan(), None)

    def test_explicit_enable_can_restore_a_removed_skill_directory(self):
        self.enable()
        self.left.unlink()
        self.left.parent.rmdir()
        self.service.reconcile(BODY)
        self.assertFalse(self.left.exists())
        self.enable()
        self.assertEqual(self.left.read_bytes(), BODY)

    def test_reinstall_after_removing_an_interrupted_registration(self):
        def interrupt(*_):
            raise RuntimeError('synthetic interruption')

        with self.assertRaises(RuntimeError):
            self.service.reconcile(BODY, choice='enabled', checkpoint=interrupt)
        self.assertEqual(self.service.remove_reviewed(self.service.removal_plan()), [])
        self.service.reconcile(BODY)
        self.assertEqual(self.left.read_bytes(), BODY)
        self.assertEqual(self.right.read_bytes(), BODY)


@unittest.skipUnless(sys.platform == 'darwin', 'APFS installation fixtures')
class InstalledSkillTests(unittest.TestCase):
    def fixture(self, cls):
        test = cls()
        test.setUp()
        self.addCleanup(test.doCleanups)
        self.addCleanup(test.tearDown)
        return test

    def profile(self, home):
        profile = home.root.parent/'account'
        profile.mkdir(mode=0o700)
        self.enterContext(patch('colvia.agent_skills.profile_for', return_value=profile))
        return AgentSkills(home)

    def test_verified_asset_command_noninteractive_and_copied_source(self):
        item = self.fixture(installation.InstallationTests)
        item.content[ASSET] = BODY
        item.manifest['inventory'] = sorted([*item.manifest['inventory'],
            dict(path=ASSET, kind='regular', mode='100644', size=len(BODY), sha256=sha256(BODY).hexdigest())],
            key=lambda row: row['path'])
        archive, target = item.archive()
        target['path'] = item.config['target']
        item.trust = installation.DownloadDouble(archive, target)
        item.install()
        service = self.profile(item.home)
        entry = SimpleNamespace(home=item.home, lease=RuntimeLease(item.home.slots))
        cli = parser(bound=True)
        args = cli.parse_args(['--json', 'agent-skills', 'offer'])
        self.assertEqual(run(args, entry)['choice'], 'unset')
        self.assertFalse((item.home.root/RECORD).exists())
        class Terminal(StringIO):
            def isatty(self):
                return True

        offer = cli.parse_args(['agent-skills', 'offer'])
        terminal = Terminal()
        with (patch('sys.stdin', Terminal()), redirect_stdout(terminal), patch('builtins.input', return_value=''),
              patch('colvia.ui_language.ui_language', return_value='en')):
            self.assertEqual(run(offer, entry)['choice'], 'unset')
        self.assertIn('Connect from chat (recommended)', terminal.getvalue())
        self.assertFalse((item.home.root/RECORD).exists())
        with patch('sys.stdin', Terminal()), redirect_stdout(Terminal()), patch('builtins.input', side_effect=['yes', '']) as retry:
            self.assertEqual(run(offer, entry)['choice'], 'unset')
        self.assertEqual(retry.call_count, 2)
        self.assertFalse((item.home.root/RECORD).exists())
        with patch('sys.stdin', Terminal()), redirect_stdout(Terminal()), patch('builtins.input', return_value='n'):
            self.assertEqual(run(offer, entry)['choice'], 'declined')
        with patch('sys.stdin', Terminal()), redirect_stdout(Terminal()), patch('builtins.input') as unused:
            self.assertEqual(run(offer, entry)['choice'], 'declined')
            unused.assert_not_called()
        (item.home.root/RECORD).unlink()
        with patch('sys.stdin', Terminal()), redirect_stdout(Terminal()), patch('builtins.input', return_value='y'):
            self.assertEqual(run(offer, entry)['choice'], 'enabled')
        args = cli.parse_args(['agent-skills', 'enable'])
        self.assertEqual(run(args, entry)['choice'], 'enabled')
        for target in ('.agents', '.claude'):
            self.assertEqual((service.directory(target)/'SKILL.md').read_bytes(), BODY)
        report = {}
        after_activation(item.home, report)
        self.assertEqual(report['agent_skills']['choice'], 'enabled')
        selected = entry.lease.selection['selected']
        asset = item.home.slots.root/'slots'/selected['slot']/ASSET
        asset.write_bytes(BODY + b'X')
        with self.assertRaises(RecordError):
            verified_skill(item.home, selected)

    def test_app_removal_lists_owned_skill_and_preserves_user_edit_after_review(self):
        item = self.fixture(uninstall.UninstallTests)
        service = self.profile(item.home)
        service.reconcile(BODY, choice='enabled')
        left, right = (service.directory(name)/'SKILL.md' for name in ('.agents', '.claude'))
        preview = item.removal.preview('skill-remove')
        self.assertEqual(set(preview['remove_agent_skills']), {str(left), str(right)})

        def edit_later(phase):
            if phase == 'uninstall-intent':
                left.write_bytes(b'User changed this file.')

        result = item.removal.apply('skill-remove', preview['receipt'], checkpoint=edit_later)
        self.assertEqual(result['retained_agent_skills'], [str(left)])
        self.assertEqual(left.read_bytes(), b'User changed this file.')
        self.assertFalse(right.exists())
        self.assertEqual(service.status()['choice'], 'enabled')
        self.assertTrue((item.project/'report.md').exists())

    def test_full_removal_clears_only_owned_skill_and_leaves_user_content(self):
        item = self.fixture(complete.RemovalTests)
        service = self.profile(item.home)
        service.reconcile(BODY, choice='enabled')
        left, right = (service.directory(name)/'SKILL.md' for name in ('.agents', '.claude'))
        right.write_text('My Skill.', encoding='utf-8')
        keep = left.parent/'notes.txt'
        keep.write_text('My notes.', encoding='utf-8')
        preview = item.purge.preview(True)
        self.assertEqual(preview['remove_agent_skills'], [str(left)])
        self.assertEqual(item.purge.apply(preview['receipt'], exclude=True)['state'], 'account-removed')
        self.assertFalse(left.exists())
        self.assertEqual(right.read_text(), 'My Skill.')
        self.assertEqual(keep.read_text(), 'My notes.')
        self.assertFalse(item.home.root.exists())


class SummaryTests(unittest.TestCase):
    def test_text_preview_never_prints_embedded_instructions(self):
        basis = {'root': '/한글/project name', 'locator_root': '/한글/metadata',
                 'topology': {'kind': 'git'}, 'changes': [{'before': 'PRIVATE-PROJECT-INSTRUCTIONS'}]}
        preview = {'plan': basis, 'files': ['AGENTS.md', 'CLAUDE.md'],
                   'plan_path': '/한글/plan.json', 'receipt': '0'*64, 'question': 'decision'}
        for language in ('ko', 'en'):
            with patch('colvia.ui_language.ui_language', return_value=language):
                lines = '\n'.join(preview_lines(preview))
                for value in ('project name', 'metadata', 'Git', 'AGENTS.md', 'CLAUDE.md', 'plan.json', '0'*64, 'decision'):
                    self.assertIn(value, lines)
                self.assertNotIn('PRIVATE-PROJECT-INSTRUCTIONS', lines)

    def test_later_offer_is_an_absolute_shell_command(self):
        state = {'choice': 'unset', 'locations': []}
        mac = SimpleNamespace(os_name='macos', root=Path("/Users/A B'한글/Library/Application Support/Colvia"))
        win = SimpleNamespace(os_name='windows', root=Path("C:/Users/A B'한글/AppData/Local/Colvia"))
        from shlex import split

        self.assertEqual(split(list(render_status(state, mac))[-1]),
                         [str(mac.root/'bin'/'colvia-manage'), 'agent-skills', 'offer'])
        self.assertEqual(list(render_status(state, win))[-1],
                         "& 'C:/Users/A B''한글/AppData/Local/Colvia/bin/colvia-manage.exe' agent-skills offer")
