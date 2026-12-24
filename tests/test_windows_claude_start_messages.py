"""The startup reason must be useful on either Windows path."""
import unittest
from unittest.mock import patch

from colvia.presentation import failure, human_group_workers


class WindowsStartupMessages(unittest.TestCase):
    def test_catalog_and_live_init_are_distinct(self):
        for language, catalog, skills, action in [('ko','실행 전에','스킬','권한은 그대로'),
                                                   ('en','before starting','skill','Keep permissions')]:
            with self.subTest(language=language), patch('colvia.ui_language.language_status',
                                                        return_value={'language':language}):
                prefix = 'scoped-git-windows-claude-'
                self.assertIn(catalog, failure(prefix+'catalog-duplicate'))
                for item in ('skills','plugins'):
                    missing = failure(prefix+'init-'+item+'-missing')
                    active = failure(prefix+'init-'+item+'-active')
                    self.assertNotEqual(missing, active)
                    for message in (missing, active):
                        self.assertNotIn(catalog, message)
                        self.assertIn(action, message)
                reason = prefix+'init-skills-missing'
                value = dict(group='g', workers={'a':dict(reason=reason)},
                             worker_outcomes={'a':dict(new_review=False, next_action='inspect-work')})
                rendered = human_group_workers(value)
                self.assertIn(reason, rendered)
                self.assertIn(skills, rendered)
                self.assertIn(action, rendered)

    def test_each_product_reason_survives_drafting_without_user_data(self):
        from colvia.platforms.claude_extensions import WINDOWS_CATALOG_ERRORS
        from colvia.platforms.windows_claude_events import INIT_ERRORS
        from colvia.work_support import report

        for language in ('ko', 'en'):
            with patch('colvia.ui_language.language_status', return_value={'language':language}):
                for code in WINDOWS_CATALOG_ERRORS | INIT_ERRORS:
                    with self.subTest(code=code, language=language):
                        message = failure(code)
                        self.assertIn('Claude Code', message)
                        self.assertNotIn('work report-draft', message)
                        stopped = dict(stage='start', first_failure=code, detail='private fixture')
                        draft = report(dict(state='abandoned', interruption=stopped),
                                       mode='protected', channel='bug', language=language)
                        self.assertEqual(draft['diagnosis']['first_failure'], code)
                        self.assertNotIn('private fixture', str(draft))
