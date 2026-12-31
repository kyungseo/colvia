"""Version boundaries and agreement between ranked hits, reader and excerpts."""
import unicodedata
from unittest import TestCase
from urllib.parse import urlencode

import test_knowledge_continue as continuation
from test_knowledge_portable import accept

from colvia.codec import RecordError
from colvia.knowledge_continue import excerpt_at
from colvia.knowledge_match import Search, VERSION, passage_excerpt
from colvia.knowledge_question import DecisionQuestion
from test_knowledge_decision_question import EXAMPLES


class SearchAlignmentTests(TestCase):
    def test_query_and_body_accept_optional_version_prefix_and_stop_at_numeric_boundaries(self):
        for query in ("0.7.0", "v0.7.0", "V0.7.0.", "Why 0.7.0?", "왜 v0.7.0?"):
            search = Search(query)
            for token in ("0.7.0", "v0.7.0", "V0.7.0.", "0.7.0으로"):
                with self.subTest(query=query, token=token):
                    self.assertTrue(search.passages(token)[0])
            for token in ("10.7.01", "0.7.01", "0.7.0.1", "1.0.7.0"):
                with self.subTest(query=query, token=token):
                    self.assertFalse(search.passages(token)[0])
        self.assertNotEqual(3,Search("Use 0.7.0").score("Use 0.7.01")[0])

    def test_exact_version_must_be_inside_the_matching_phrase(self):
        self.assertFalse(Search("0.7.0"+" "*170).passages("0.7.01")[0])
        search = Search("Use 0.7.0")
        self.assertNotEqual(3,search.score("Use 0.7.01, then abandon 0.7.0.")[0])
        body = "Use 0.7.01, then "+"check "*200+"and use v0.7.0."
        hit = search.passages(body)[0][0]
        self.assertEqual("exact",hit.mode)
        self.assertIn("use v0.7.0",body[hit.start:hit.end])

    def test_partial_long_query_uses_original_offsets_after_casefold(self):
        body = "ß "*2000+" restore"
        query = "Z"*160+" restore"
        hit = Search(query).passages(body)[0][0]
        self.assertIn("restore",body[hit.start:hit.end])
        self.assertIn("restore",excerpt_at(body,None,1,query,False)[0])

    def test_decision_outranks_trial_in_either_language(self):
        for query in ("Why 0.7.0?", "왜 0.7.0?", "Why V0.7.0?", "왜 v0.7.0?"):
            for text in ("We tested 0.7.0.\n\nWe decided to use v0.7.0.",
                         "We tested v0.7.0.\n\nWe decided to use 0.7.0."):
                with self.subTest(query=query, text=text):
                    self.assertEqual(3,Search(query).passages(text)[0][0].line)

    def test_link_destination_has_no_vote_for_a_decision_about_a_version(self):
        body = ("We decided to release [latest](./history/0.7.0).\n"
                "We tested release 0.7.0.")
        hits,_ = Search("Why 0.7.0 release?").passages(body)
        self.assertEqual(2,hits[0].line)

    def test_active_line_and_pinned_copy_follow_the_ranked_sentence(self):
        sentence = "The rollback deadline is Friday."
        body = "Rollback trial. "+sentence+"\n\nAn earlier rollback window."
        query = "rollback deadline"
        marks = {}
        hits,_ = Search(query).passages(body,matching_lines=marks)
        passage = hits[0]
        self.assertEqual(["exact","paragraph","partial"],[hit.mode for hit in hits])
        pin = dict(line=passage.line,start=passage.start,end=passage.end)
        self.assertEqual(sentence, passage_excerpt(body,**pin)[0])
        self.assertEqual(sentence, marks[1])
        for line in (None,1):
            self.assertEqual((sentence,1,False),excerpt_at(body,pin,line,query,False))
        self.assertEqual(("An earlier rollback window.",3,False),excerpt_at(body,pin,3,query,False))
        with self.assertRaisesRegex(RecordError,"knowledge-continue-source-unavailable"):
            excerpt_at(body,pin,2,query,False)

    def test_chosen_line_beyond_result_limit_is_preserved(self):
        body = ("Rollback. Rollback deadline here.\n\n"*20)
        self.assertEqual(("Rollback deadline here.",39,False),
                         excerpt_at(body,None,39,"rollback deadline",False))

    def test_long_line_keeps_the_phrase_in_the_original_text_and_the_clipped_copy(self):
        for query, phrase in (("rollback deadline", "Rollback  deadline"),
                              ("복구 기한", unicodedata.normalize("NFD","복구 기한")),
                              ("0.7.0", "v0.7.0")):
            lead = {"rollback deadline":"Rollback", "복구 기한":"복구", "0.7.0":"10.7.01"}[query]
            for repeats in (200,10000):
                with self.subTest(query=query,repeats=repeats):
                    body = lead+" "+("ß x "+unicodedata.normalize("NFD","다"))*repeats+" "+phrase+"."
                    match = Search(query).passages(body)[0][0]
                    pin = dict(line=match.line,start=match.start,end=match.end)
                    shown = passage_excerpt(body,**pin)[0]
                    self.assertLessEqual(len(shown),320)
                    self.assertIn(phrase,shown)
                    for line in (None,1):
                        copied,_,omitted = excerpt_at(body,pin,line,query,False)
                        self.assertIn(phrase,copied)
                        self.assertEqual(repeats==10000,omitted)


class PortalAlignmentTests(TestCase):
    def test_existing_filename_search_finds_the_number_after_an_exact_document(self):
        case = continuation.ContinueTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        (case.fixture.docs/"CLI2.1.303.md").write_text("Setup details.\n")
        (case.fixture.docs/"CLI2.1.3031.md").write_text("Other details.\n")
        case.doc.write_text("Approved version 2.1.303.\n")
        results = case.fixture.cli("search","2.1.303")["results"]
        self.assertEqual(2,len(results))
        self.assertEqual("exact",results[0]["rows"][0]["sources"][0]["method"])
        self.assertIn("CLI2.1.303",results[1]["title"])

    def test_portal_ranks_the_exact_version_above_embedded_numbers(self):
        case = continuation.ContinueTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.doc.write_text("Release 0.7.0-rc1.\nRelease 0.7.0rc1.\nRelease v0.7.0.\n"
                            "[Previous decision](docs/0.7.0.md)\n")
        for query,expected in (("0.7",{1,2,3}),("0.7.x",{1,2,3}),("0.7.0-rc1",{1}),
                               ("0.7.0rc1",{2}),("0.7.0",{1,2,3})):
            with self.subTest(query=query):
                result = case.fixture.cli("search",query)
                sources = result["results"][0]["rows"][0]["sources"]
                self.assertEqual(expected,{source["line"] for source in sources})
                if query=="0.7.0":
                    self.assertEqual(3,sources[0]["line"])
                    self.assertEqual(["exact","paragraph","paragraph"],[s["method"] for s in sources])

    def test_reader_search_and_selected_line_preview_recheck_document_and_accepted_text(self):
        case = continuation.ContinueTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        query = "rollback deadline"
        phrases = ["The rollback deadline is "+day+"." for day in ("Friday","Saturday","Sunday")]
        case.doc.write_text("# Notes\n\nRollback trial. "+phrases[0]+"\n\nRollback trial. "+phrases[1]+"\n")
        record = accept(case.fixture,body="Rollback trial. "+phrases[2]+"\n")
        result = case.fixture.cli("search",query)
        ids = [s["id"] for item in result["results"] for row in item["rows"] for s in row["sources"]]
        document = next(key for key in ids if key.startswith("passage-"))
        work = next(key for key in ids if key.startswith("work-body-"))
        client,_ = case.open()
        code,_,html = client.request("GET","/source?"+urlencode({"id":document,"q":query}))
        self.assertEqual(200,code)
        for marker,phrase in zip(("passage","line-5"),phrases):
            self.assertIn(f'<mark id="{marker}" tabindex="-1">{phrase}</mark>',html)
        selected = {"id":document,"line":5,"query":query}
        payload = client.post("preview",{"ids":[document,selected,work]})
        self.assertEqual(phrases,[item["excerpt"] for item in payload["items"]])
        self.assertEqual(record["submission"],payload["items"][2]["submission"])
        self.assertEqual(payload["items"],client.post("confirm",{"ticket":payload["ticket"]})["items"])
        stale = client.post("preview",{"ids":[selected]})
        case.doc.write_text("# Notes\n\nRollback trial. "+phrases[0]+"\n\nRollback trial. "+phrases[2]+"\n")
        status,_,body = client.request("POST","/continue/confirm",{"ticket":stale["ticket"]})
        self.assertEqual(409,status)
        self.assertNotIn(phrases[1],body)
        self.assertNotIn(phrases[2],body)


class DottedTextTests(TestCase):
    def test_letters_belong_to_the_dotted_token(self):
        for query,other in (("0.7.0rc1","0.7.0rc2"),("1.5GB","11.5GB"),
                            ("log4j2.17.1","log4j2.16.0"),("rev0.7.0","re0.7.0")):
            with self.subTest(query=query):
                search = Search(query)
                self.assertEqual(3,search.score(query)[0])
                self.assertEqual(0,search.score(other)[0])
                self.assertEqual(3,search.passages(other+"\n\n"+query)[0][0].line)

    def test_series_queries_include_patches_and_previews_but_concrete_queries_stay_specific(self):
        versions = ("0.7.0","0.7.0-rc1","0.7.0rc1","0.7.0-rc1.beta",
                    "0.7.0+build","0.7.1","0.7.1-rc.2")
        for query in ("0.7","0.7.x",*versions):
            search = Search("Why "+query+"?")
            for token in (*versions,"0.70.0","10.7.0","0.7.0.1"):
                with self.subTest(query=query,token=token):
                    expected = (query in ("0.7","0.7.x") and token in versions) or query==token
                    related = query in ("0.7.0","0.7.1") and token in versions and token.startswith(query)
                    self.assertEqual(expected or related,bool(search.passages("v"+token+".")[0]))
                    self.assertEqual(expected or related,bool(Search(query).passages(token)[0]))
                    if query in versions:
                        self.assertEqual(expected,Search(query).literal(token))

    def test_series_in_long_questions_keep_the_version_in_the_excerpt(self):
        body = "기록 "*200+"v0.7.1-rc.2"
        for query in ("0.7","0.7.x"):
            search = Search("why "*50+query+"?")
            hits,_ = search.passages(body)
            self.assertTrue(hits)
            self.assertIn("v0.7.1-rc.2",body[hits[0].start:hits[0].end])

    def test_decision_question_and_literal_search_agree_on_trial_versions(self):
        versions = ("0.7.0","0.7.0-rc1","0.7.0rc1")
        for lang,(question,_,_) in EXAMPLES.items():
            sentence = ("보고서 내보내기를 {}에 출시하기로 결정했다." if lang=="ko" else
                        "We decided to include report export in {}.")
            for query in ("0.7","0.7.x",*versions):
                decision = DecisionQuestion.parse(question.replace("0.7",query),deadline=float("inf"))
                for token in versions:
                    with self.subTest(lang=lang,query=query,token=token):
                        body = sentence.format(token)
                        expected = query in ("0.7","0.7.x",token)
                        self.assertEqual(expected,bool(list(decision.release_passages(body))))
                        if query in versions:
                            self.assertEqual(expected,Search(query).literal(body))
                        else:
                            self.assertTrue(Search(query).passages(body)[0])

    def test_version_with_decomposed_hangul_keeps_original_position(self):
        for query_form in ("NFC","NFD"):
            for text_form in ("NFC","NFD"):
                with self.subTest(query_form=query_form,text_form=text_form):
                    text = unicodedata.normalize(text_form,"0.7.0 결정")
                    query = unicodedata.normalize(query_form,"0.7.0 결정")
                    body = ("ß "+unicodedata.normalize(text_form,"우리 "))*3500+text+"."
                    search = Search(query)
                    hit = search.passages(body)[0][0]
                    self.assertEqual("exact",hit.mode)
                    self.assertEqual(body.index(text)-66,hit.start)
                    self.assertIn(text,body[hit.start:hit.end])
                    self.assertIn(text,excerpt_at(body,None,1,query,False)[0])

    def test_relative_and_absolute_link_targets_do_not_supply_versions(self):
        for directory in ("docs/","decisions/","./","/","https://example.invalid/"):
            with self.subTest(directory=directory):
                body = "We decided to release [the notes]("+directory+"0.7.0.md)."
                self.assertFalse(Search("0.7.0").passages(body)[0])
                self.assertTrue(Search("the notes").passages(body)[0])


class TagTests(TestCase):
    def test_tags_and_filenames_match_their_own_spelling(self):
        for value in ("1.2.3.4-5","python3.12-slim","rev0.7.0-rc1",
                      "0.7.0rc1.tar.gz","0.7.0rc1-py3-none-any.whl"):
            with self.subTest(value=value):
                self.assertEqual(3,Search(value).score(value)[0])
        self.assertTrue(Search("0.7.0rc1").passages("0.7.0rc1.tar.gz")[0])
        for query,other in (("rev0.7.0","rev0.7.01"),("0.7.0-rc1","0.7.0-rc1.2")):
            self.assertFalse(Search(query).passages(other)[0])

    def test_four_component_numeric_version_preserves_v_equivalence(self):
        for query in ("1.2.3.4","v1.2.3.4"):
            for version in ("1.2.3.4","v1.2.3.4"):
                search = Search(query)
                self.assertEqual(3,search.score(version)[0])
                self.assertFalse(search.passages(version+"0")[0])

    def test_whitespace_in_parentheses_is_prose_unless_a_link_destination_or_title(self):
        label = "[주의](재시도 3회)"
        body = ("배포 "*240)+label
        hit = Search("재시도").passages(body)[0][0]
        self.assertIn(label,body[hit.start:hit.end])
        for destination in ("guide/a.md",'a.md "제목"',"<기록 0.7.0>","a.md '제목'"):
            for query in ("guide","제목","0.7.0"):
                self.assertFalse(Search(query).passages("[문서]("+destination+")")[0])
        self.assertTrue(Search("재시도").passages("]("*256+"재시도")[0])

    def test_attached_alpha_beta_trials_have_their_own_release_keys(self):
        for token in ("0.7.0a1","0.7.0b1"):
            for query in ("0.7","0.7.x",token,"0.7.0"):
                wanted = query!="0.7.0"
                self.assertTrue(Search(query).passages(token)[0])
                if not wanted:
                    self.assertFalse(Search(query).literal(token))
                q = DecisionQuestion.parse(EXAMPLES["en"][0].replace("0.7",query),deadline=float("inf"))
                self.assertEqual(wanted,bool(list(q.release_passages(
                    "We decided to include report export in "+token+"."))))

    def test_decomposed_words_in_reverse_order_have_valid_original_offsets(self):
        for form in ("NFC","NFD"):
            phrase = unicodedata.normalize(form,"횟수는 재시도 3회")
            body = ("ß "+unicodedata.normalize(form,"이전 "))*3000+phrase
            search = Search("재시도 횟수")
            hit = search.passages(body)[0][0]
            self.assertEqual("paragraph",hit.mode)
            self.assertIn(phrase,body[hit.start:hit.end])
            self.assertIn(phrase,excerpt_at(body,None,1,"재시도 횟수",False)[0])

    def test_malformed_build_chain_is_not_release_evidence(self):
        token = "1.2-"*256+"1.2+a+b"
        self.assertEqual([token],[match[0] for match in VERSION.finditer(token)])
        self.assertTrue(Search(token).literal(token))
        question = EXAMPLES["en"][0].replace("0.7","1.2")
        decision = DecisionQuestion.parse(question,deadline=float("inf"))
        self.assertFalse(list(decision.release_passages(
            "We decided to include report export in "+token+".")))

    def test_composed_tag_self_matches(self):
        for stem in ("0.7.0","0.7.0rc1","v0.7.0rc1","v0.7.0-rc1","1.2.3.4","python3.12","rev0.7.0"):
            for suffix in ("","-1","-slim","+abc","-test.whl",".tar.gz",".2",".2rc","-rc1-py3-none-any.whl"):
                value = stem+suffix
                with self.subTest(value=value):
                    self.assertEqual(3,Search(value).score(value)[0])


class EmbeddedVersionTests(TestCase):
    def test_attached_numbers_rank_below_literal_versions(self):
        for query,related in (("0.7.1","colvia-0.7.1-windows-x64.zip"),
                              ("python 3.12","python3.12-slim"),
                              ("0.6.3","0.6.3-0.7.0"),("2.1.303","CLI2.1.303"),
                              ("0.7.1","0.7.1-rc1"),("0.7.1","0.7.1rc1"),
                              ("0.7.0","av0.7.0"),("v0.7.0","0.7.0rc1.tar.gz")):
            with self.subTest(query=query,related=related):
                search = Search(query)
                self.assertFalse(search.literal(related))
                # In python3.12 the number is present, but "python" is not a separate word.
                partial = query=="python 3.12"
                self.assertEqual(1 if partial else 2,search.score(related)[0])
                hits,_ = search.passages(related+"\n\n"+query)
                self.assertEqual([3,1],[hit.line for hit in hits])
                self.assertEqual(["exact","partial" if partial else "paragraph"],[hit.mode for hit in hits])

    def test_adjacent_digits_and_other_version_components_stay_excluded(self):
        for token in ("tool10.7.0","tool0.7.01","1.0.7.0","1.0.7.0-slim","0.7.0.1",
                      "tool0.7.0.2","[notes](docs/archive-0.7.0.md)"):
            with self.subTest(token=token):
                self.assertFalse(Search("0.7.0").passages(token)[0])

    def test_clipped_row_and_selected_copy_stay_on_the_requested_number(self):
        filename = "colvia-0.7.1-windows-x64.zip"
        query = "Colvia 0.7.1"
        body = "Colvia "+"기록 "*6500+filename+" 배포"
        hit = Search(query).passages(body)[0][0]
        self.assertIn(filename,body[hit.start:hit.end])
        pin = dict(line=hit.line,start=hit.start,end=hit.end)
        for line in (None,1):
            text,_,omitted = excerpt_at(body,pin,line,query,False)
            self.assertTrue(omitted)
            self.assertIn(filename,text)

    def test_attached_number_cannot_win_a_why_question_or_prove_release(self):
        for lang,(question,_,_) in EXAMPLES.items():
            question = DecisionQuestion.parse(question.replace("0.7","0.7.0"),deadline=float("inf"))
            clause = ("보고서 내보내기를 {}에 출시하기로 결정했다." if lang=="ko" else
                      "We decided to include report export in {}.")
            for other in ("0.7.0-rc1","0.7.0rc1","CLI0.7.0","0.7.0-0.8.0"):
                wrong = clause.format(other)
                self.assertFalse(list(question.release_passages(wrong)))
                for query in ("Why 0.7.0?","왜 0.7.0?"):
                    body = wrong+"\n\nWe tested 0.7.0."
                    self.assertEqual([3,1],[hit.line for hit in Search(query).passages(body)[0]])
