"""Round trips for the plain-text copy shown to the reviewer."""

from io import BytesIO
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from colvia._copydesk.engine.copy_docx import TrackedReadingRequired
from colvia._copydesk.engine.copy_names import PreviewError
from colvia._copydesk.engine.copy_office import ExtractedTextLimit, extract_bytes
from colvia._copydesk.engine.copy_ooxml import BASE, RT, W
from colvia._copydesk.text_render import MarkdownStructureError, render
from colvia.platforms.pptx_pseudonym_driver import PptxDriver


def word(document, *, styles="", numbering="", effects=""):
    """Create only the package parts needed by these synthetic examples."""
    result = BytesIO()
    namespace = 'xmlns:w="' + W[1:-1] + '"'
    rels = f'<Relationships xmlns="{BASE}package/2006/relationships">'
    with ZipFile(result, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("_rels/.rels", rels + f'<Relationship Id="main" Type="{RT}officeDocument" '
                         'Target="word/document.xml"/></Relationships>')
        archive.writestr("word/document.xml",
                         f'<w:document {namespace}><w:body>{document}</w:body></w:document>')
        for name, data in (("styles", styles), ("numbering", numbering), ("stylesWithEffects", effects)):
            if not data:
                continue
            typ = RT + name
            tag = name
            if name == "stylesWithEffects":
                typ = "http://schemas.microsoft.com/office/2007/relationships/stylesWithEffects"
                tag = "styles"
            archive.writestr("word/" + name + ".xml", f'<w:{tag} {namespace}>{data}</w:{tag}>')
            rels += f'<Relationship Id="{name}" Type="{typ}" Target="{name}.xml"/>'
        archive.writestr("word/_rels/document.xml.rels", rels + "</Relationships>")
    return result.getvalue()


def paragraph(text, properties=""):
    return f"<w:p><w:pPr>{properties}</w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>"


def cell(text, properties=""):
    return f"<w:tc><w:tcPr>{properties}</w:tcPr>{paragraph(text)}</w:tc>"


def row(*cells):
    return "<w:tr>" + "".join(cells) + "</w:tr>"


def table(*rows):
    return "<w:tbl><w:tblGrid><w:gridCol/><w:gridCol/></w:tblGrid>" + "".join(rows) + "</w:tbl>"


def extract(data, lang="ko"):
    def no_confirmation(message):
        raise AssertionError("Unexpected request during extraction")
    return extract_bytes(data, ".docx", lang, no_confirmation)


def driver(data, kind, language="ko"):
    result = PptxDriver(data, {}, None, source_type=kind, manual_review=True, language=language)
    result._render()
    return result


class MarkdownSourceTests(unittest.TestCase):
    def test_literal_syntax_spaces_links_comments_and_crlf(self):
        syntax = ("---\r\nid: A\r\n---\r\n# [Report]\r\n  * `a < b`  \r\n"
                  "[label](https://example.invalid/a?q=1#d) ![alt](https://example.invalid/image)\r\n"
                  "<!-- retained -->\r\n<script>literal</script>\r\n~~~\r\n| a | b |\r\n~~~\r\n")
        with patch("socket.socket", side_effect=AssertionError("unexpected network access")):
            actual = driver(syntax.encode(), ".md")
            self.assertEqual(actual.document.source, syntax)
            self.assertEqual(render(syntax, "read", [], set(), kind="md")[1], syntax)

    def test_bracketed_sources_and_comments_are_reviewable(self):
        value = "reader@example.invalid"
        for line in (f"[{value}]", f"[mail](mailto:{value})", f"<!-- {value} -->",
                     f"〔원본 3쪽 · {value}〕", f"[Original page 2 · {value}]"):
            with self.subTest(line=line):
                text = "가나다\r\n" + line + "\r\n"
                reviewed = driver(text.encode(), ".md")
                self.assertEqual(reviewed.document.source, text)
                self.assertIn((text.index(value), text.index(value) + len(value)),
                              [(hit.start, hit.end) for hit in reviewed.hits])

    def test_unsupported_control_still_rejected(self):
        for value in ("\x00", "\x1b", "\u202e", "\ufeff"):
            with self.subTest(value=value), self.assertRaises(MarkdownStructureError):
                render("[label](https://example.invalid/" + value + ")", "read", [], set(), kind="md")

    def test_replacement_locations_follow_visible_source_only(self):
        text = "[업무팀](https://example.invalid/문서)\r\n<!-- 업무팀 -->"
        edits = []
        _, result, _, _ = render(text, "read", [("업무팀", "Department A")], set(),
                                 kind="md", replacements=edits)
        self.assertEqual(result, text.replace("업무팀", "Department A"))
        self.assertEqual(len(edits), 2)
        for first, last, label, original in edits:
            self.assertEqual((result[first:last], label, original), ("Department A", "Department A", "업무팀"))


class WordGridTests(unittest.TestCase):
    def test_distinct_empty_coordinates_and_section_offsets(self):
        source = word(paragraph("Start") + table(
            row(cell("A"), cell("B")), row(cell("2"), cell("")), row(cell(""), cell("2")),
            row(cell(""), cell("")), row(cell(" 2"), cell("4 "))) + paragraph("End"))
        text, counts = extract(source)
        self.assertEqual(text, "Start\n| A | B |\n| 2 |  |\n|  | 2 |\n|  |  |\n|  2 | 4  |\nEnd\n")
        self.assertEqual(counts.section_lines, {
            1: ("word-paragraph", 1), 2: ("table", 1), 7: ("word-paragraph", 2)})
        reviewed = driver(source, ".docx")
        self.assertEqual(reviewed.document.source, text)
        self.assertEqual(reviewed.source_sections[-1], (text.index("End"), "word-paragraph", 2))

    def test_multiline_cells_and_literal_separators(self):
        multiline = ("<w:tc>" + paragraph("one|two") + "<w:p/>"
                     "<w:p><w:r><w:t>more</w:t><w:br/><w:t>end</w:t></w:r></w:p></w:tc>")
        data = word(table(row(multiline, cell("x\\y↵z"))))
        self.assertEqual(extract(data)[0], "| one\\|two↵↵more↵end | x\\\\y\\↵z |\n")

    def test_merged_cells_preserve_width_and_suppress_covered_text(self):
        grid = table(row(cell("Main", '<w:gridSpan w:val="2"/><w:vMerge w:val="restart"/>')),
                     row(cell("Hidden", '<w:gridSpan w:val="2"/><w:vMerge/>')),
                     row(cell("Left", '<w:hMerge w:val="restart"/>'), cell("Hidden", "<w:hMerge/>")))
        text, counts = extract(word(grid))
        self.assertEqual(text, "| Main | 〔왼쪽과 병합〕 |\n| 〔위와 병합〕 | 〔왼쪽과 병합〕 |\n"
                         "| Left | 〔왼쪽과 병합〕 |\n")
        self.assertEqual(counts["merged_covered"], 2)
        self.assertIn("[Merged above]", extract(word(grid), "en")[0])

    def test_skipped_grid_positions_differ_from_empty_cells(self):
        grid = table(row('<w:trPr><w:gridBefore w:val="1"/></w:trPr>', cell("Y")),
                     row('<w:trPr><w:gridAfter w:val="1"/></w:trPr>', cell("Z")))
        self.assertEqual(extract(word(grid))[0], "| 〔셀 없음〕 | Y |\n| Z | 〔셀 없음〕 |\n")

    def test_ambiguous_grid_has_no_fabricated_columns(self):
        for malformed in (row(cell("Count")), row(cell("Count", '<w:gridSpan w:val="9999999999"/>')),
                          row(cell("Count"), cell("Hidden", "<w:vMerge/>"))):
            source = word(paragraph("Before") + table(row(cell("A"), cell("B")), malformed) + paragraph("After"))
            text = extract(source)[0]
            self.assertEqual(text, "Before\n〔표 · 열 구분 미확인〕\nA\nB\nCount\nAfter\n")
            self.assertIn("[Table · column boundaries unclear]", extract(source, "en")[0])
            self.assertEqual(driver(source, ".docx").document.source, text)

    def test_cell_boundaries_still_mask_secrets_without_shifting_columns(self):
        source = word(table(row(cell("Field"), cell("Value")), row(cell("Email"), cell("r@example.invalid"))))
        reviewed = driver(source, ".docx")
        ranges = [(hit.start, hit.end) for hit in reviewed.hits]
        self.assertEqual(reviewed.document.preview(ranges), "| Field | Value |\n| Email | 〔가림〕 |\n")


class WordParagraphTests(unittest.TestCase):
    def test_hanging_indent_preserves_manual_bullet_depth(self):
        text = (paragraph("• Main", '<w:ind w:left="320" w:hanging="320"/>')
                + paragraph("• Child", '<w:ind w:start="639" w:hanging="320"/>')
                + paragraph("• Flat", '<w:ind w:left="500" w:hanging="320"/>'))
        self.assertEqual(extract(word(text))[0], "• Main\n  • Child\n• Flat\n")

    def test_inherited_heading_and_linked_levels_with_restart(self):
        styles = ('<w:style w:styleId="Head"><w:pPr><w:outlineLvl w:val="0"/>'
                  '<w:numPr><w:numId w:val="1"/></w:numPr></w:pPr></w:style>'
                  '<w:style w:styleId="Sub"><w:basedOn w:val="Head"/>'
                  '<w:pPr><w:outlineLvl w:val="1"/></w:pPr></w:style>')
        numbering = ('<w:abstractNum w:abstractNumId="5">'
                     '<w:lvl w:ilvl="0"><w:pStyle w:val="Head"/><w:start w:val="1"/>'
                     '<w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/><w:suff w:val="space"/></w:lvl>'
                     '<w:lvl w:ilvl="1"><w:pStyle w:val="Sub"/><w:start w:val="1"/>'
                     '<w:numFmt w:val="upperLetter"/><w:lvlText w:val="%1.%2)"/></w:lvl>'
                     '</w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="5"/>'
                     '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="7"/></w:lvlOverride></w:num>')
        text = "".join(paragraph(label, f'<w:pStyle w:val="{style}"/>')
                       for label, style in (("One", "Head"), ("Two", "Sub"), ("Three", "Sub"),
                                            ("Four", "Head"), ("Five", "Sub")))
        source = word(text, styles=styles, numbering=numbering)
        self.assertEqual(extract(source)[0],
                         "# 7. One\n##   7.A)\tTwo\n##   7.B)\tThree\n# 8. Four\n##   8.A)\tFive\n")

    def test_direct_numbers_and_style_link_do_not_share_counters(self):
        styles = ('<w:style w:styleId="Linked"><w:pPr><w:numPr><w:numId w:val="2"/>'
                  '</w:numPr></w:pPr></w:style>')
        numbering = ('<w:abstractNum w:abstractNumId="3"><w:numStyleLink w:val="Linked"/></w:abstractNum>'
                     '<w:abstractNum w:abstractNumId="4">'
                     '<w:lvl w:ilvl="0"><w:start w:val="4"/><w:numFmt w:val="lowerRoman"/>'
                     '<w:lvlText w:val="%1."/><w:suff w:val="space"/></w:lvl>'
                     '<w:lvl w:ilvl="1"><w:numFmt w:val="bullet"/><w:lvlText w:val="•"/></w:lvl>'
                     '</w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="3"/></w:num>'
                     '<w:num w:numId="2"><w:abstractNumId w:val="4"/></w:num>')
        text = "".join(paragraph("Body", f'<w:numPr><w:ilvl w:val="{i}"/><w:numId w:val="{n}"/></w:numPr>')
                       for n, i in ((1, 0), (1, 1), (2, 0), (1, 0), (0, 0)))
        self.assertEqual(extract(word(text, styles=styles, numbering=numbering))[0],
                         "iv. Body\n  •\tBody\niv. Body\nv. Body\nBody\n")

    def test_unknown_custom_format_does_not_guess_a_number_or_emit_metadata(self):
        numbering = ('<w:abstractNum w:abstractNumId="4">'
                     '<w:lvl w:ilvl="0"><w:numFmt w:val="custom"/>'
                     '<w:lvlText w:val="Hidden%1"/></w:lvl></w:abstractNum>'
                     '<w:num w:numId="1"><w:abstractNumId w:val="4"/></w:num>')
        data = word(paragraph("Statement", '<w:numPr><w:numId w:val="1"/></w:numPr>'), numbering=numbering)
        self.assertEqual(extract(data)[0], "〔목록 · 번호 미확인〕 Statement\n")
        self.assertEqual(extract(data, "en")[0], "[List · numbering unclear] Statement\n")

    def test_images_are_inline_without_extracting_hidden_text_or_alt_metadata(self):
        data = word('<w:p><w:r><w:t>First</w:t><w:drawing><x descr="Hidden"/></w:drawing>'
                    '<w:t>Last</w:t></w:r><w:r><w:rPr><w:vanish/></w:rPr><w:drawing/>'
                    '<w:t>Hidden</w:t></w:r></w:p>')
        for lang, marker in (("ko", "〔그림 · 텍스트 미추출〕"), ("en", "[Image · text not extracted]")):
            text, counts = extract(data, lang)
            self.assertEqual(text, "First" + marker + "Last\n")
            self.assertEqual((counts["objects"], counts["alt"], counts["hidden_text"]), (1, 1, 1))
            self.assertEqual(driver(data, ".docx", lang).document.source, text)

    def test_non_image_omissions_keep_their_general_warning(self):
        data = word('<w:p><w:r><w:t>Body</w:t><w:drawing/></w:r></w:p>',
                    effects='<w:style><w:t>Extra</w:t></w:style>')
        for lang, label in (("ko", "원본 확인 필요"), ("en", "Check the original.")):
            actual = driver(data, ".docx", lang).document.source
            self.assertTrue(actual.startswith(extract(data, lang)[0]))
            self.assertIn(label, actual)
            self.assertNotIn("Extra", actual)

    def test_style_effects_are_not_unread_tables(self):
        data = word(paragraph("Only"), effects='<w:style w:styleId="Heading1"/>')
        self.assertEqual(driver(data, ".docx").document.source, "Only\n")
        data = word(paragraph("Only"), effects='<w:style><w:t>Extra</w:t></w:style>')
        self.assertEqual(extract(data)[1]["other"], 1)
        self.assertNotIn("Extra", extract(data)[0])

    def test_images_alone_unknown_styles_tracks_and_oversized_text_still_refused(self):
        with self.assertRaises(PreviewError):
            extract(word("<w:p><w:r><w:drawing/></w:r></w:p>"))
        with self.assertRaises(PreviewError):
            extract(word(paragraph("Body", '<w:pStyle w:val="Missing"/>')))
        with self.assertRaises(TrackedReadingRequired):
            extract_bytes(word("<w:ins>" + paragraph("Added") + "</w:ins>"), ".docx", "ko", lambda _: "n")
        with self.assertRaises(ExtractedTextLimit):
            extract(word(paragraph("a" * (1024**2))))
