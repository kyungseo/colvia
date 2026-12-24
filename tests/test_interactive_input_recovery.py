import io
import unittest
from unittest.mock import MagicMock, Mock, patch

from colvia import agent_skills, group_owner_console


class InteractiveInputTests(unittest.TestCase):
    def test_invalid_offer_is_correctable_in_both_languages(self):
        for language, message in (('ko','영문 키보드'), ('en','English keyboard')):
            with self.subTest(language=language):
                entry=MagicMock()
                service=Mock()
                service.status.return_value={'choice':'unset','locations':[]}
                args=Mock(action='offer',json=False)
                with (patch('colvia.ui_language.ui_language',return_value=language),
                      patch.object(agent_skills,'AgentSkills',return_value=service),
                      patch.object(agent_skills,'verified_skill',return_value=b'signed Skill'),
                      patch('sys.stdin',Mock(isatty=Mock(return_value=True))),
                      patch('sys.stdout',Mock(isatty=Mock(return_value=True))),
                      patch('builtins.input',side_effect=['ㅛ','y']) as answer,
                      patch('builtins.print') as printed):
                    agent_skills.manage(entry,args)
                self.assertEqual(answer.call_count,2)
                self.assertTrue(any(message in str(item) for item in printed.call_args_list))
                self.assertFalse(any('ㅛ' in str(item) for item in printed.call_args_list))
                service.reconcile.assert_called_once_with(b'signed Skill',choice='enabled')

    def test_empty_eof_cancel_and_noninteractive_leave_offer_pending(self):
        for answers in ([''], [EOFError], [KeyboardInterrupt], ['invalid','']):
            with self.subTest(answers=answers):
                service=Mock()
                service.status.return_value={'choice':'unset','locations':[]}
                with (patch.object(agent_skills,'AgentSkills',return_value=service),
                      patch('sys.stdin',Mock(isatty=Mock(return_value=True))),
                      patch('sys.stdout',Mock(isatty=Mock(return_value=True))),
                      patch('builtins.input',side_effect=answers),
                      patch('builtins.print')):
                    state=agent_skills.manage(Mock(),Mock(action='offer',json=False))
                self.assertEqual(state['choice'],'unset')
                self.assertTrue(state['offered'])
                service.reconcile.assert_not_called()
        with (patch.object(agent_skills,'AgentSkills',return_value=service),
              patch('sys.stdin',io.StringIO()), patch('builtins.input') as answer):
            self.assertEqual(agent_skills.manage(Mock(),Mock(action='offer',json=False))['choice'],'unset')
        answer.assert_not_called()

    def test_invalid_group_number_keeps_current_choices_visible(self):
        for language, message in (('ko','표시된 번호'), ('en','number shown on this page')):
            with self.subTest(language=language):
                console=Mock()
                console.ask.side_effect=['２','3','1']
                row=dict(kind='work-group',destination='here',member_count=2,
                         work_group='first',title='Grouped fixture',state='planned')
                with (patch('colvia.ui_language.ui_language',return_value=language),
                      patch.object(group_owner_console,'project_status',
                                   return_value={'items':[row],'next':None}) as page):
                    result=group_owner_console.select_group(Mock(),'here',console)
                self.assertEqual(result,'first')
                page.assert_called_once()
                self.assertEqual(console.ask.call_count,3)
                self.assertTrue(any(message in str(item) for item in console.show.call_args_list))
                self.assertFalse(any('２' in str(item) for item in console.show.call_args_list))

    def test_bad_group_code_is_never_reused_or_echoed(self):
        for language, message in (('ko','일치하지 않습니다'), ('en','did not match')):
            with self.subTest(language=language):
                console=Mock()
                console.ask.return_value='untrusted-secret'
                with patch('colvia.ui_language.ui_language',return_value=language):
                    self.assertFalse(group_owner_console.confirmed(console,'START',dict(head='first')))
                prompt = console.ask.call_args.args[0]
                if language == 'ko':
                    self.assertRegex(prompt, r'^확인 코드 START-[0-9a-f]{8} 입력 후 Enter를 누르세요\.')
                else:
                    self.assertRegex(prompt, r'^Type START-[0-9a-f]{8} to confirm\.')
                self.assertTrue(any(message in str(item) for item in console.show.call_args_list))
                self.assertFalse(any('untrusted-secret' in str(item) for item in console.show.call_args_list))
