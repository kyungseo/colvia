"""Local copy review uses the same person rules across supported layouts."""
from io import BytesIO
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from colvia import presentation
from colvia.platforms.pptx_pseudonym_driver import PptxDriver
from colvia.pseudonym_review_session import Review


def prepared(text, kind='.txt', mapping=None):
    source = text.encode() if isinstance(text, str) else text
    driver = PptxDriver(source, mapping or {}, lambda: None, source_type=kind,
                        manual_review=True, csv_headings=kind=='.csv',
                        owner_confirm=lambda d: ((), d.preview()))
    driver.prepare()
    return driver


def table_slide():
    base = 'http://schemas.openxmlformats.org/'
    rel = base+'officeDocument/2006/relationships'
    def link(kind, path):
        return (f'<Relationships xmlns="{base}package/2006/relationships">'
                f'<Relationship Id="r1" Type="{rel}/{kind}" Target="{path}"/></Relationships>')
    def row(*columns):
        return '<a:tr>'+''.join(
            f'<a:tc><a:txBody><a:p><a:r><a:t>{s}</a:t></a:r></a:p></a:txBody></a:tc>'
            for s in columns)+'</a:tr>'
    p = base+'presentationml/2006/main'
    raw = BytesIO()
    with ZipFile(raw, 'w') as z:
        z.writestr('[Content_Types].xml', '<Types/>')
        z.writestr('_rels/.rels', link('officeDocument','ppt/presentation.xml'))
        z.writestr('ppt/presentation.xml',
                   f'<p:presentation xmlns:p="{p}" xmlns:r="{rel}"><p:sldIdLst>'
                   '<p:sldId r:id="r1"/></p:sldIdLst><p:sldSz cx="100" cy="100"/></p:presentation>')
        z.writestr('ppt/_rels/presentation.xml.rels', link('slide','slides/slide1.xml'))
        z.writestr('ppt/slides/slide1.xml',
                   f'<p:sld xmlns:p="{p}" xmlns:a="{base}drawingml/2006/main">'
                   '<p:cSld><p:spTree><p:graphicFrame><p:xfrm><a:off x="0" y="0"/>'
                   '<a:ext cx="80" cy="80"/></p:xfrm><a:graphic><a:graphicData><a:tbl>'+
                   row('Project manager','Amount')+row('Alex Example Smith.','450')+
                   '</a:tbl></a:graphicData></a:graphic></p:graphicFrame></p:spTree></p:cSld></p:sld>')
    return raw.getvalue()


class PersonReviewTests(unittest.TestCase):
    def test_label_and_terminator_are_independent(self):
        for label in ('Contact','Approver','Notify only','PROJECT MANAGER','Project  lead',
                      '프로젝트 관리자','프로젝트 담당자','프로젝트 책임자','담당자명','승인자','통보대상'):
            for stop in ('', '.', '。', '!', '？'):
                name = '김가람' if not label.isascii() else 'Alex Example Smith'
                text = f'{label}： {name}{stop}\nContact: person@example.invalid.'
                with self.subTest(label=label, stop=stop):
                    d = prepared(text)
                    self.assertEqual(d.candidate, text.replace(name, '〔가림〕').replace('person@example.invalid','〔가림〕'))
                    self.assertFalse(d.safe_for_result('Report by '+name))
                    self.assertFalse(d.safe_for_result(text.splitlines()[0]))
        self.assertEqual(prepared('담당자: 김민수 과장.').candidate, '담당자: 〔가림〕 과장.')
        self.assertEqual(prepared('Project manager: jane doe.\njane doe').candidate.count('〔가림〕'),2)

    def test_tables_and_repeated_values(self):
        name = 'Alex Example Smith'
        for kind, data in (
            ('.csv','Project manager,Amount\r\n"Alex Example Smith.",450\r\n'),
            ('.md','| Project manager | Amount |\n|---|---|\n| Alex Example Smith. | 450 |\n'),
            ('.pptx',table_slide()),
            ('.txt','Project manager | Alex Example Smith.\nAmount | 450'),
        ):
            with self.subTest(kind=kind):
                d=prepared(data, kind)
                self.assertNotIn(name,d.candidate)
                self.assertIn('〔가림〕.',d.candidate)
                self.assertIn('450',d.candidate)
        mixed='| Project manager | Notes |\n|---|---|\n| Alex Smith. | Needs review |'
        self.assertEqual(prepared(mixed,'.md').candidate,mixed.replace('Alex Smith','〔가림〕'))
        d=prepared('프로젝트 담당자,금액\r\n한가람.,550\r\n','.csv')
        self.assertEqual(d.candidate,'프로젝트 담당자,금액\r\n〔가림〕.,550\r\n')
        d=prepared('Project lead: Alex Example Smith.\nSigned by Alex Example Smith.')
        self.assertEqual(d.candidate.count('〔가림〕'),2)

    def test_roles_departments_and_identifiers_are_not_people(self):
        for value in ('Not assigned.', 'Pending review.', 'Senior Manager.', 'Sales Team.',
                      '구매팀.', '미정.', 'Alex Smith.example.com', 'Jane Doe.pdf', '450.00'):
            line = 'Project manager: '+value
            with self.subTest(value=value):
                self.assertEqual(prepared(line).candidate,line)
        self.assertIn('〔가림〕', prepared('담당자: 미정').candidate)
        line='| Contact | Notes |\n|---|---|\n| Alex Smith. | Project manager |\n| Jane Doe. | Open ticket |'
        self.assertEqual(prepared(line,'.md').candidate,line.replace('Alex Smith','〔가림〕').replace('Jane Doe','〔가림〕'))

    def test_each_row_can_supply_its_own_role(self):
        for role in ('Contact', 'Project manager'):
            text=f'| {role} | Alex Smith |\n| Approver | Jane Doe |'
            self.assertEqual(prepared(text,'.md').candidate,
                             text.replace('Alex Smith','〔가림〕').replace('Jane Doe','〔가림〕'))

    def test_new_roles_cannot_change_the_layout_of_other_fields(self):
        text='| Contact | Amount |\n|---|---|\n| Amount | Approver |\n| 2200 | Alex Smith |'
        self.assertEqual(prepared(text,'.md').candidate,text.replace('Alex Smith','〔가림〕'))
        data='| Account | Notes |\n|---|---|\n| Project manager | Deadline |\n| 1234567890 | Open |'
        self.assertEqual(prepared(data,'.md').candidate,data.replace('1234567890','〔가림〕'))

    def test_headings_and_row_keys_remain_visible(self):
        for text, kind in (
            ('Project manager,Due date\nAlex Smith,2026','.csv'),
            ('Report,2026\nProject manager,Due date\nAlex Smith,2026','.csv'),
            ('Project manager | Due date\nAlex Smith | 450','.txt'),
            ('| Project manager | Due date |\n|---|---|\n| Alex Smith | 450 |','.md'),
            ('| 담당자 | Alex Smith |\n| 일정 | 3월 |','.md'),
            ('| 담당자 | Alex Smith |\n| 승인자 | 김가람 |','.md'),
            ('| 프로젝트 책임자 | 김가람 |\n| 일정 | 금요일 |','.md'),
        ):
            with self.subTest(kind=kind,text=text):
                self.assertEqual(prepared(text,kind).candidate,
                                 text.replace('Alex Smith','〔가림〕').replace('김가람','〔가림〕'))

    def test_two_roles_cannot_cancel_a_mask(self):
        text='Vendor: Alex Smith\nProject manager: Alex Smith.\nAlex Smith'
        self.assertEqual(prepared(text).candidate, text.replace('Alex Smith', '〔가림〕'))
        d=prepared(text,mapping={'Organization A':'Alex Smith'})
        self.assertEqual(d.candidate,text.replace('Alex Smith','Organization A'))
        self.assertEqual(d.restore(d.candidate),text.encode())

    def test_aliases_take_priority_and_only_registered_names_restore(self):
        name='Alex Example Smith'
        text='Project manager: '+name+'.\nContact: person@example.invalid.'
        d=prepared(text,mapping={'Person B':name})
        self.assertEqual(d.candidate,'Project manager: Person B.\nContact: 〔가림〕.')
        self.assertFalse(d.safe_for_result(name))
        self.assertTrue(d.safe_for_result(d.candidate))
        self.assertEqual(d.restore(d.candidate),text.replace('person@example.invalid','〔가림〕').encode())
        self.assertEqual(d.source,text.encode())
        self.assertEqual(prepared(text).candidate, 'Project manager: 〔가림〕.\nContact: 〔가림〕.')

    def test_preview_explains_visible_names_and_cancellation(self):
        for lang in ('ko','en'):
            with patch('colvia.ui_language.language_status',return_value={'language':lang}):
                for editable in (True,False):
                    for text in ('Contact: person@example.invalid.', 'A memo'):
                        frames=[]
                        def ask(frame):
                            frames.append(frame)
                            return dict(action='cancel',values=(),selected=())
                        review=Review(text.encode(),'.txt',{},None,ask,scope='result.md',
                                      editable_names=editable,reused=True)
                        self.assertIsNone(review.finish())
                        self.assertEqual(len(frames),1)
                        frame=frames[0]
                        self.assertIn('이름' if lang=='ko' else 'names',frame['hint'].casefold())
                        self.assertIn('그대로' if lang=='ko' else 'visible',frame['hint'])
                        self.assertEqual('names' in dict(frame['actions']),editable)
                        self.assertFalse(frame['requireEnd'])
                message=presentation.failure('scoped-git-pseudonym-preview-changed')
                self.assertIn('새 Work' if lang=='ko' else 'new Work',message)
                self.assertTrue(presentation.known_failure('scoped-git-pseudonym-preview-changed'))
