"""Synthetic English name clue and owner-confirmation cases."""

from collections import Counter
from unittest import TestCase
from unittest.mock import patch

from colvia.pseudonym_detection import detect
from colvia.pseudonym_document import Document
from colvia.pseudonym_intake import encode_review_positions
from colvia.pseudonym_limits import COPY_LIMIT
from colvia.pseudonym_name_clues import english_name_clues
from colvia.pseudonym_review_checks import ReviewChecks
from colvia.pseudonym_review_session import Review
from colvia.pseudonym_review_window import _review_frame
from colvia.pseudonym_work_recommendations import suggested_names


MEETING = (
    '# Equipment meeting\n'
    'Tessa Valegrove, Recording Coordinator, opened the meeting.\n'
    'Tessa Valegrove closed it.\n'
    'Jonas Elmwatch sent the packet.\n'
    'Send comments to jonas.elmwatch+notes@mail.waxholly.example.invalid.\n'
    'Waxholly Audio Guild booked the room.\n'
    'Waxholly Audio Guild confirmed.\n'
    'Sky Sedgecairn raised a point, which remains open.\n'
    'Quality Metrics, Executive Committee, and the monthly agenda are linked below.\n'
    'Release Notes, Senior Engineer, and the version history are menu labels.\n'
)
CONTRACT = (
    '# Carriage agreement\n'
    'The parties chose Glassfen Transit Cooperative for carriage.\n'
    'Glassfen Transit Cooperative will provide the equipment.\n'
    'Send notices to receipts@glassfen.test.\n'
    'Dorian Pinehush, Head of Contract Services, will receive the notice.\n'
    'Send a copy to Dorian Pinehush.\n'
    'See North Wold Books LLC for the schedule.\n'
    'Use billing@northwold.co.uk only for invoices.\n'
    'The North Wold Bookshelf is a product.\n'
    'Gmail Customer Tools requires mailbox@gmail.com.\n'
    'Public Schedule, Appendix Three, and the cover may be shared.\n'
)
NEGATIVE = (
    'Plain words remain visible: Hazel Sedgefen and Paper Birch Access Group.\n'
    'The tool sends alerts from shared@paperbirch.invalid.\n'
    'Generated label: Paper Birch Access Menu.\n'
    'Operator alias h.sedgefen@example.invalid is an abbreviated address.\n'
    'Example terms: General Schedule, Regional Committee.\n'
    'Annual Report, Project Manager, and the instructions are labels.\n'
    'Sales Team handled incoming calls. Write to sales.team@quartzfern.test.\n'
    'Accounts Payable reconciles the invoice. Write to accounts.payable@example.invalid.\n'
    'The place name Cedar Hill refers to the delivery area.\n'
    '\n'
    '\x60\x60\x60text\n'
    'Hazel Sedgefen, Recording Coordinator, is sample input.\n'
    'Someone set hazel.sedgefen@example.invalid in the sample.\n'
    '\x60\x60\x60\n'
    'Literal example: \x60Hazel Sedgefen, Recording Coordinator\x60.\n'
    'A [link](https://example.invalid/Hazel-Sedgefen) is public.\n'
    'Routing host mail@longbranch.example.invalid.\n'
    'Longbranch Blue Display is the name of a panel.\n'
)
MEETING_EXPECTED = Counter({('Tessa Valegrove', 'person'): 2, ('Jonas Elmwatch', 'person'): 1,
                            ('Waxholly Audio Guild', 'organization'): 2})
CONTRACT_EXPECTED = Counter({('Glassfen Transit Cooperative', 'organization'): 2,
                             ('Dorian Pinehush', 'person'): 2,
                             ('North Wold Books LLC', 'organization'): 1})


class EnglishNameClueTests(TestCase):
    def test_independent_meeting_and_contract_locations(self):
        for source, expected, prior_edits, prior_repeats in (
                (MEETING, MEETING_EXPECTED, set(), set()),
                (CONTRACT, CONTRACT_EXPECTED, {'Glassfen Transit Cooperative', 'See North Wold Books LLC'},
                 {'Glassfen Transit Cooperative'})):
            with self.subTest(source=source.splitlines()[0]):
                clues = tuple(english_name_clues(source, kind='md'))
                self.assertEqual(expected, Counter((source[start:end], kind) for start, end, kind in clues))
                doc = Document.extract(source.encode(), '.md', 'en', allow_disclosure=True)
                checks = ReviewChecks(doc)
                automatic = {(hit.start, hit.end) for hit in detect(source, language='en', kind='md')}
                edits = {(item.start, item.end) for item in doc.edits}
                clue_edits = {span for span in edits if any(span[0] < end and start < span[1]
                                                            for start, end, _ in clues)}
                self.assertEqual(prior_edits, {source[start:end] for start, end in clue_edits})
                self.assertLessEqual(clue_edits, automatic)
                self.assertEqual(prior_repeats, {source[start:end] for (start, end), kind in checks.pending.items()
                                                 if kind == 'repeat'})
                for start, end, _ in clues:
                    if not any(left < end and start < right for left, right in clue_edits):
                        self.assertIn(checks.pending.get((start, end)), ('possible-name', 'repeat'))

    def test_negative_controls_and_single_clue_seeds(self):
        self.assertEqual([('Paper Birch Access Group', 'organization')],
                         [(NEGATIVE[start:end], kind)
                          for start, end, kind in english_name_clues(NEGATIVE, kind='md')])
        source = ('Petra Wickmere is a candidate.\n'
                  'Send mail to petra.wickmere@example.invalid.\n'
                  'Call Leona Marshwick, Program Registrar, to countersign.\n'
                  'leona marshwick may countersign.\n'
                  'Do not use \x60Leona Marshwick\x60 in examples.\n'
                  'A spelling split across a line stays a manual check: Leona\nMarshwick.\n')
        self.assertEqual(['Petra Wickmere', 'Leona Marshwick', 'leona marshwick'],
                         [source[start:end] for start, end, _ in english_name_clues(source, kind='md')])

    def test_finds_a_real_clue_at_the_end_of_a_long_title_case_run(self):
        suffix = '\nPerri Mosegrove, Engineering Manager, opened the meeting.\n'
        prefix = 'Title Case Phrase '
        source = (prefix * ((COPY_LIMIT // len(prefix)) + 1))[:COPY_LIMIT-len(suffix)] + suffix
        self.assertEqual(['Perri Mosegrove'],
                         [source[start:end] for start, end, _ in english_name_clues(source, kind='md')])

    def test_work_choices_start_checked_and_change_only_selected_locations(self):
        actions = iter(['names', 'suggest-names', 'apply', 'apply', 'accept'])
        visited = []

        def ask(raw):
            frame = _review_frame(raw)
            action = next(actions)
            self.assertIn(action, dict(frame['actions']))
            selected = []
            if frame['heading'] == 'Pseudonym copy preview':
                visited.append(frame['body'])
            if frame['heading'] == 'Review suggested names':
                rows = frame['rows']
                self.assertEqual([True, True, True], [row[1] for row in rows])
                self.assertEqual('Add 3 selected names', dict(frame['actions'])['apply'])
                self.assertEqual({'Tessa Valegrove', 'Jonas Elmwatch', 'Waxholly Audio Guild'},
                                 {row[0].split(' → ')[0] for row in rows})
                selected = [row[0].startswith('Tessa Valegrove → Person A') for row in rows]
                self.assertEqual(1, sum(selected))
            return {'action': action, 'selected': selected,
                    'values': [value[1] for value in frame['inputs']]}

        with patch('colvia.ui_language.language_status', return_value={'language': 'en'}):
            review = Review(MEETING.encode(), '.md', {}, None, ask, scope='Local synthetic review',
                            editable_names=True)
            initial = review.driver.preview()
            result = review.finish()

        self.assertEqual([], list(actions))
        self.assertEqual(initial, visited[0])
        self.assertEqual({'Person A': 'Tessa Valegrove'}, result.names)
        self.assertEqual(initial.replace('Tessa Valegrove', 'Person A'), result.preview)
        self.assertEqual(result.preview, visited[1])

    def test_work_omits_identity_when_one_occurrence_partly_masked(self):
        first = MEETING.index('Tessa Valegrove')
        with patch('colvia.ui_language.language_status', return_value={'language': 'en'}):
            initial = Review(MEETING.encode(), '.md', {}, None, None, scope='Local synthetic review',
                             editable_names=True)
            positions = encode_review_positions(initial.driver.document.source, ((first, first + 5),))
            review = Review(MEETING.encode(), '.md', {}, positions, None, scope='Local synthetic review',
                            editable_names=True)
            groups = review._recommendation_data()[2]
            visible = tuple(suggested_names({}, groups, review.driver.mask_ranges(review.positions), ()))
        self.assertEqual({'Jonas Elmwatch', 'Waxholly Audio Guild'}, {item.original for item in visible})
