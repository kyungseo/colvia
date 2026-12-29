"""Preserve Markdown structure and apply the same field rules as plain text."""
import unittest

from colvia import pseudonym_detection as detection
from colvia.pseudonym_chat import prepare_question, restored
from colvia.pseudonym_document import Document, units


class MarkdownFields(unittest.TestCase):
    def test_values_marked_and_labels_marked(self):
        labels = {
            'ko': (('성명','송미래','person','field'), ('기관명','초록도시','organization','field'),
                   ('시스템명','바람기록시스템','system','field'), ('생년월일','1987-02-03','number','birth-date'),
                   ('문서번호','DOC-2027-07','document','field'), ('계약번호','CX-912','document','field'),
                   ('사업자등록번호','000-00-00000','number','number'), ('사번','E-95123','number','number')),
            'en': (('Full Name','Alex Rivers','person','field'), ('Company Name','Sable Harbor','organization','field'),
                   ('System Name','Pine Orchard','system','field'), ('Date of Birth','1987-02-03','number','birth-date'),
                   ('Document ID','DOC-2027-07','document','field'), ('Contract number','CX-912','document','field'),
                   ('Business registration number','000-00-00000','number','number'),
                   ('Employee ID','E-95123','number','number')),
        }
        shapes = ('**{label}:** {v}', '**{label}**: {v}', '{label}: `{v}`',
                  '{label}: **{v}**', '__{label}:__ {v}', '{label}: __{v}__',
                  '{label}: ``{v}``', '{label}: ` {v} `', '{label}: **`{v}`**')
        for lang, entries in labels.items():
            for label,value,kind,rule in entries:
                for shape in shapes:
                    with self.subTest(lang=lang,kind=kind,shape=shape):
                        text = '🧪 삽입\n' + shape.format(label=label,v=value) + '\n\n✅'
                        self.check(text,value,lang,kind,rule)

    def test_partial_production_key_is_not_an_alias_or_plain_text(self):
        for lang, label in [('ko', 'API 운영키'), ('en', 'Production API key')]:
            raw = 'synthetic_value_1...'
            text = label + '(\x60' + raw + '\x60)'
            copy = Document.extract(text.encode(), '.md', lang, allow_disclosure=True)
            self.assertEqual(text.replace(raw, copy.mask), copy.text)
            self.assertNotIn(raw, copy.mapping.values())
            self.assertTrue(copy.detections[text.index(raw), text.index(raw)+len(raw)].locked)
        for text in ('운영키 교체는 필수입니다.', 'Production key: required', 'API live key (rotation)'):
            self.assertEqual(text, Document(text, 'en').text)

    def check(self, text, value, lang, kind, rule):
        document=Document.extract(text.encode(),'.md',lang,allow_disclosure=True)
        self.assertEqual(text,document.original)
        start=text.index(value)
        end=start+len(value)
        hit=document.detections.get((start,end))
        self.assertIsNotNone(hit)
        self.assertEqual((kind,rule),(hit.kind,hit.rule))
        self.assertEqual(kind=='number',hit.locked)
        self.assertEqual(rule=='birth-date',hit.exception_allowed)
        edit=next(e for e in document.edits if (e.start,e.end)==(start,end))
        self.assertEqual(text[:start]+edit.replacement+text[end:],document.text)
        shown, _, count, _ = restored(document.text,document.mapping,lang,hidden=document.masked_values())
        self.assertEqual(0,count)
        self.assertEqual(document.text if kind=='number' else text,shown)
        self.assertEqual(text[:start]+document.mask+text[end:],
                         prepare_question(text, {}, lang, hidden=document.masked_values()))
        if kind == 'number':
            reply, marks, _, warnings = restored(text, {}, lang, hidden=document.masked_values())
            self.assertEqual(text, reply)
            self.assertEqual(1, warnings)
            self.assertEqual([[units(text[:start]), units(text[:end]), 'warning']], marks)

    def test_table_columns_and_pairs(self):
        for lang, cols in {
            'ko': ('성명','기관명','시스템명','생년월일'),
            'en': ('Full Name','Company Name','System Name','Date of Birth'),
        }.items():
            vals=('송미래','초록도시','바람기록시스템','1987-02-03') if lang=='ko' else (
                  'Alex Rivers','Sable Harbor','Pine Orchard','1987-02-03')
            rules=('column','column','column','birth-date')
            kinds=('person','organization','system','number')
            for shape in ('**{}**','__{}__','`{}`'):
                top='| '+' | '.join(shape.format(h) for h in cols)+' |\n'
                divider='|---|---|---|---|\n'
                bottom='| '+' | '.join(shape.format(v) for v in vals)+' |\n'
                text=top+divider+bottom
                result = detection.detect(text,language=lang)
                self.assertEqual([(v,k,r) for v,k,r in zip(vals,kinds,rules)],
                                 [(text[h.start:h.end],h.kind,h.rule) for h in result])
                for label,value,kind,rule in zip(cols,vals,kinds,rules):
                    self.check('| '+shape.format(label)+': | '+shape.format(value)+' |\n',value,
                               lang,kind,'field' if rule=='column' else rule)

    def test_protection_and_literal_code(self):
        for lang in ('ko','en'):
            text='Date of Birth: `1987-02-03`'
            start=text.index('1987')
            locked=detection.detect(text,language=lang,protected=((start,start+10),))
            self.assertEqual([(start,start+10,True)],[(h.start,h.end,h.locked) for h in locked])
            markup='**Full Name:** Alex Rivers'
            self.assertEqual((),detection.detect(markup,language=lang,kind='txt'))
            self.assertEqual((),detection.detect(markup,language=lang,protected=((0,len(markup)),)))
            for control in ('일정: `1987-02-03`','`1987-02-03`','Alex Rivers (`1987-02-03`)',
                            'release__employee_id__stable', 'CI/CD: `release__candidate__v4`',
                            '생년월일: `1987-02-03', '**Full Name: Alex Rivers',
                            'release__name__: Alex Rivers', '\\**Full Name:** Alex Rivers',
                            '```sh\n**Full Name:** Alex Rivers\n```', '`Full Name: Alex Rivers`', '`` **Full Name:** Alex Rivers `example` ``',
                            '사업자번호: `99-55-1123`'):
                # An unmatched opening marker does not change the legacy
                # plain-field detection or introduce an extra match.
                expected = [(13, 24, 'person')] if control == '**Full Name: Alex Rivers' else []
                self.assertEqual(expected, [(x.start, x.end, x.kind)
                                            for x in detection.detect(control, language=lang)])
