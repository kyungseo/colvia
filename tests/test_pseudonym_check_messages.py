"""Check the approval text for installed and project-supplied checks."""
import unittest
from unittest.mock import patch

from colvia.presentation import failure, human
from colvia.pseudonym_builtin_check import (CHECK_ENV, CHECK_FILE, CONFLICT_ERROR,
                                             ERROR, PARTIAL_ERROR)


class CheckMessages(unittest.TestCase):
    def test_scope_shows_the_actual_check(self):
        for language, label, limit in [('ko', '기본 검사', '직접 검토'),
                                       ('en', 'Built-in check', 'accuracy')]:
            with self.subTest(language=language), patch('colvia.ui_language.language_status',
                                                        return_value={'language':language}):
                plan = dict(title='Work', renames={}, new_directories=[], changes={'report.md':'add'},
                            check_inputs=[], check_command=['node', CHECK_FILE],
                            check_environment=CHECK_ENV, pseudonym_grant='a'*64)
                value = dict(kind='work-start-preview', state='protected-proposed', proposal=plan)
                message = human(value)
                for item in (label, limit, '512 KiB', 'UTF-8', 'report.md'):
                    self.assertIn(item, message)
                self.assertNotIn(CHECK_FILE, message)
                plan.update(check_environment='sealed-inputs/no-network/scratch-only',
                            check_inputs=['check.cjs'], check_command=['node', 'check.cjs'])
                message = human(value)
                self.assertNotIn(label, message)
                self.assertIn('check.cjs', message)
                self.assertIn('node', message)

    def test_setup_and_integrity_errors_have_distinct_recovery(self):
        for language, phrases in [('ko', ('설치판', '모두 생략', '기존 파일')),
                                  ('en', ('installation', 'Omit both', 'Leave it in place'))]:
            with self.subTest(language=language), patch('colvia.ui_language.language_status',
                                                        return_value={'language':language}):
                for code, phrase in zip((ERROR, PARTIAL_ERROR, CONFLICT_ERROR), phrases, strict=True):
                    self.assertIn(phrase, failure(code))
