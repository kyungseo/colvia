"""CSV header masking and the shared scope of a managed pseudonym picker."""

from contextlib import nullcontext
from pathlib import Path
from shutil import rmtree
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from colvia import managed_entry
from colvia.codec import canonical_bytes
from colvia.platforms.pptx_pseudonym_driver import PptxDriver
from colvia.pseudonym_intake import request_copy


class PseudonymIngressTests(unittest.TestCase):
    def test_project_original_reopens_work_picker_with_fixed_hint_and_no_file_access(self):
        from colvia.pseudonym_owner_selection import choose_work_source, project_source_hint
        root = Path.cwd()
        inside = [str(root / 'private.txt'), {}, True]
        outside = [str(root.parent / 'original.txt'), {}, True]
        for outcome in (None, outside):
            with patch('colvia.pseudonym_owner_selection.choose_source', side_effect=[inside, inside, outcome]) as pick:
                result = choose_work_source(root, 'example', 'result.md', None, initial_directory=str(root))
                self.assertIs(result, outcome)
                self.assertEqual(len(pick.call_args_list), 3)
                self.assertEqual(pick.call_args.args[1], project_source_hint())
                self.assertIsNone(pick.call_args.kwargs['initial_directory'])
                self.assertNotIn('private.txt', str(pick.call_args_list))

    def test_csv_header_context_checks_contacts_and_preserves_business_values(self):
        source=(
            '담당자,견적 번호,금액,납기\r\n'
            '가상윤,010-1111-2222,"128,450,000원",45일\r\n'
            '운영팀,RFQ-17,"120,000원",30일\r\n'
        ).encode()
        legacy=PptxDriver(source,{},lambda:None,source_type='.csv',manual_review=True)
        legacy._render()
        self.assertIn('가상윤',legacy.preview())
        new=PptxDriver(source,{},lambda:None,source_type='.csv',manual_review=True,csv_headings=True)
        new._render()
        self.assertEqual(new.preview().encode(),source.decode().replace('가상윤','〔가림〕').encode())

    def test_original_picker_checks_entire_managed_home_before_reading(self):
        root=Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(rmtree,root)
        home,project=root/'colvia-home',root/'current-project'
        project.mkdir()
        project_id='c4226102-6ddd-4d66-b40d-8be755fb4abc'
        authority_root=home/'authorities'/project_id
        other=home/'authorities'/'other-project'/'pseudonym-work'
        authority_root.mkdir(parents=True)
        other.mkdir(parents=True)
        pointer=canonical_bytes(dict(version=1,project=project_id,instance='instance',generation='generation'))
        def read(path,_limit=None):
            if path == authority_root/'active.json':
                return pointer
            raise FileNotFoundError
        files=SimpleNamespace(read=read,private_directory=lambda _path:None,
                              create_directory=lambda path:path.mkdir(mode=0o700),
                              empty_lock=lambda _path:nullcontext())
        entry=SimpleNamespace(home=SimpleNamespace(root=home,files=files,slots=None),pointer=None)
        authority=managed_entry.authority_for_project(entry,project_id)
        binding=SimpleNamespace(sha256='a'*64)
        service=SimpleNamespace(authority=authority,
                                current_binding=lambda:(binding,SimpleNamespace(root=SimpleNamespace(path=project))))
        for name in ('source.pptx','v4-saved.md'):
            original=other/name
            original.write_bytes(b'synthetic')
            with self.subTest(path=name),patch('colvia.pseudonym_intake.read_file',
                    side_effect=AssertionError('Protected file was opened')):
                result=request_copy(service,'requirements','requirements.md',select=lambda *_:[str(original),{},True])
                self.assertEqual(result,{'kind':'pseudonym-request','status':'limit','reason':'source-location'})
