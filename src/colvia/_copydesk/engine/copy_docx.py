"""Extract the accepted reading of selected Word stories with conservative hiding."""
from dataclasses import dataclass
from xml.etree.ElementTree import ParseError

from .copy_ooxml import A, W, R, RT, OfficeResourceLimit, on, unsupported
from .copy_docx_structure import Paragraphs, table
from .copy_names import PreviewError, validate_text


_MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
_VML_TEXTPATH = "{urn:schemas-microsoft-com:vml}textpath"
_COMMENT_METADATA = {
    "http://schemas.microsoft.com/office/2011/relationships/commentsExtended":
        ("{http://schemas.microsoft.com/office/word/2012/wordml}", "commentsEx", "commentEx"),
    "http://schemas.microsoft.com/office/2016/09/relationships/commentsIds":
        ("{http://schemas.microsoft.com/office/word/2016/wordml/cid}", "commentsIds", "commentId"),
}


def _drawing_has_text(node):
    return (any((item.text or "").strip() for item in node.iter(A+"t"))
            or any((item.text or "").strip()
                   for box in node.iter(W+"txbxContent") for item in box.iter(W+"t"))
            or any(item.get("string", "").strip() for item in node.iter(_VML_TEXTPATH)))


def _standard_note_separator(note):
    kind = note.get(W+"type")
    if kind not in ("separator", "continuationSeparator") or any(t.strip() for t in note.itertext()):
        return False
    return all(paragraph.tag == W+"p" and all(
        item.tag == W+"pPr" or (item.tag == W+"r" and all(
            child.tag in (W+"rPr", W+kind) for child in item
        )) for item in paragraph
    ) for paragraph in note)


class TrackedReadingRequired(PreviewError):
    pass


@dataclass
class Field:
    show_result: bool = False
    checkbox: str = ""
    instruction: str = ""
    hidden: bool = False


def checkbox_mark(field):
    box = field.find("./"+W+"ffData/"+W+"checkBox")
    if box is None:
        return ""
    state = box.find(W+"checked")
    if state is None:
        state = box.find(W+"default")
    value = state.get(W+"val", "1") if state is not None else "0"
    if value not in ("1", "0", "true", "false", "on", "off"):
        raise unsupported()
    return "☒" if on(value) else "☐"


def page_locations(uses, lang):
    labels = []
    for (kind, variant), numbers in uses.items():
        # Keep gaps where a section disables or replaces this header or footer.
        spans = []
        start = end = numbers[0]
        for number in numbers[1:]:
            if number != end + 1:
                spans.append((start, end))
                start = number
            end = number
        spans.append((start, end))
        if lang == "ko":
            sections = "·".join(f"{a}구역" if a == b else f"{a}~{b}구역" for a, b in spans)
            page = {"first":"첫 쪽", "even":"짝수 쪽", "odd":"홀수 쪽", "default":"기본"}[variant]
            labels.append(f"{sections} {page} " + ("머리글" if kind == "header" else "바닥글"))
        elif len(numbers) == 1:
            labels.append(f"section {numbers[0]} {variant} {kind}")
        else:
            sections = ", ".join(str(a) if a == b else f"{a}–{b}" for a, b in spans)
            page = "default" if variant == "default" else variant + "-page"
            labels.append(f"{page} {kind} (sections {sections})")
    return " / ".join(labels)


def extract(k, lang, accept=False, ask=None, *, legacy_omissions=False):
    styles = {}
    defaults = set()
    default_hidden = False
    for typ, path in k.rels(k.start).values():
        if not legacy_omissions and typ in _COMMENT_METADATA and path in k.names:
            namespace, section, item = _COMMENT_METADATA[typ]
            try:
                metadata = k.xml(path)
            except ParseError:
                k.counts["unread_comments"] += 1
                continue
            # The actual comment bodies are classified separately.
            if (metadata.tag != namespace+section
                    or any(child.tag != namespace+item or len(child) for child in metadata)
                    or any(text.strip() for text in metadata.itertext())):
                k.counts["unread_comments"] += 1
        # Word can ship a second collection of style effects. Treat it as
        # formatting only when the related part contains no story text.
        if (typ == "http://schemas.microsoft.com/office/2007/relationships/stylesWithEffects"
                and path == "word/stylesWithEffects.xml"):
            effects = k.xml(path)
            if (effects.tag != W+"styles"
                    or any(item.tag not in (W+"docDefaults", W+"latentStyles", W+"style") for item in effects)
                    or any(t.strip() for t in effects.itertext())
                    or any(t.tag in (W+"vanish", W+"specVanish", W+"drawing", W+"object") for t in effects.iter())):
                k.counts["other"] += 1
        if typ == RT+"styles":
            root = k.xml(path)
            defaults_root = root.find(W+"docDefaults")
            if defaults_root is not None:
                default_hidden = any(t.tag in (W+"vanish",W+"specVanish") for t in defaults_root.findall("./"+W+"rPrDefault/"+W+"rPr/*") if on(t.get(W+"val","1")))
            for s in root.findall(W+"style"):
                ident = s.attrib[W+"styleId"]
                if ident in styles: raise unsupported()
                styles[ident] = s
                if on(s.get(W+"default")): defaults.add(ident)

    def hidden(prop):
        return prop is not None and any(el.tag in (W+"vanish", W+"specVanish")
                                        and on(el.get(W+"val","1")) for el in prop)

    def inherited(ident):
        visited = set()
        while ident:
            if ident in visited or ident not in styles: raise unsupported()
            visited.add(ident)
            style = styles[ident]
            if hidden(style.find(W+"rPr")): return True
            parent = style.find(W+"basedOn")
            ident = parent.get(W+"val") if parent is not None else None
        return False

    # Conditional table styles can change run visibility, independent of paragraph style.
    if any(s.get(W+"type") == "table" and any(hidden(r) for r in s.iter(W+"rPr")) for s in styles.values()):
        raise unsupported()
    default_hidden = default_hidden or any(inherited(st) for st in defaults)
    story = k.main.find(W+"body")
    if story is None: raise unsupported()
    stories = [(k.start,story)]
    related={typ:path for typ,path in k.rels(k.start).values()}
    numbering = k.xml(related[RT+"numbering"]) if RT+"numbering" in related else None
    paragraphs_format = Paragraphs(styles, defaults, numbering, lang)
    readable = False
    settings=k.xml(related[RT+"settings"]) if RT+"settings" in related else None
    def enabled(node):
        return node is not None and on(node.get(W+"val","1"))
    even=settings is not None and enabled(settings.find(W+"evenAndOddHeaders"))
    refs={}
    sections=story.findall("./"+W+"p/"+W+"pPr/"+W+"sectPr")+story.findall(W+"sectPr")
    configured = {}
    for section_number,sec in enumerate(sections,1):
        for ref in sec:
            for kind in ("header","footer"):
                if ref.tag==W+kind+"Reference":
                    refs[kind,ref.get(W+"type","default")]=k.target(k.start,ref.attrib[R+"id"],kind)
        first=enabled(sec.find(W+"titlePg"))
        for (kind,variant),path in refs.items():
            if variant not in ("default","first","even"): raise unsupported()
            if variant=="first" and not first or variant=="even" and not even: continue
            label_variant = "odd" if variant == "default" and even else variant
            uses = configured.setdefault(path, {})
            uses.setdefault((kind, label_variant), []).append(section_number)
    # Without rendered pages we cannot confirm these stories are displayed.
    needs_page_check = len(sections) > 1 or even or any(enabled(sec.find(W+"titlePg")) for sec in sections)
    for path in configured:
        stories.append((path,k.xml(path)))
    # Ask about tracked changes before collecting any per-story decisions.
    revisions = {W+"ins", W+"del", W+"moveFrom", W+"moveTo"}
    if not accept and any(node.tag in revisions for _, root in stories for node in root.iter()):
        raise TrackedReadingRequired("변경 추적이 있습니다. 수락한 상태 사용에 동의해 주세요.",
                                    "Tracked changes found. Confirm use of the accepted reading.")
    referenced_notes=[]
    printed_notes=set()
    note_cache={}

    def load_notes(kind):
        if kind not in note_cache:
            root = k.xml(related[RT+kind+"s"])
            notes = {note.get(W+"id"): note for note in root.findall(W+kind)}
            if not legacy_omissions and (root.tag != W+kind+"s" or len(notes) != len(root) or None in notes):
                k.counts["extra_text"] += 1
            note_cache[kind] = notes
        return note_cache[kind]

    output = []
    output_line = 1

    def append_output(text, location=None):
        nonlocal output_line
        if text:
            if location is not None:
                k.counts.section_lines[output_line] = location
            output_line += text.count('\n') + 2
        output.append(text)

    # A speculative read gathers details for the preview. If the user leaves
    # the entire container out, keep the parent omission in place of its details.
    def omission_checkpoint():
        return readable, dict(k.counts), {key: values.copy() for key, values in k.counts.locations.items()}

    def restore_omissions(checkpoint):
        nonlocal readable
        readable, counts, locations = checkpoint
        k.counts.clear()
        k.counts.update(counts)
        k.counts.locations = locations

    for path, root in stories:
        k.rels(path)
        paragraphs_format.counters = {}
        field_results = []
        for el in root.iter():
            if el.tag in (W+"ins",W+"del",W+"moveFrom",W+"moveTo"):
                if W+"author" in el.attrib: k.counts["authors"] += 1
            if el.tag in (W+"rPrChange",W+"pPrChange"):
                if W+"author" in el.attrib: k.counts["authors"]+=1
                continue
            if el.tag.endswith("Change") or el.tag in (W+"moveFrom",W+"moveTo",W+"altChunk"):
                raise unsupported()
            if el.tag in (W+"pPr", W+"trPr", W+"tcPr"):
                # In the accepted reading an inserted paragraph mark remains
                # a boundary. Deleting one would require merging paragraphs.
                inserted_marks = set(el.findall("./"+W+"rPr/"+W+"ins")) if el.tag == W+"pPr" else set()
                if any(c.tag in (W+"ins", W+"del") and c not in inserted_marks for c in el.iter()):
                    raise unsupported()

        # Paragraph counters restart within each story. Qualify non-body locations.
        story_location = ''
        if path in configured:
            uses = configured[path]
            page_location = page_locations(uses, lang)
            story_location = page_location + " "

        def paragraph_location():
            return story_location + (f'{paragraph_number}문단' if lang == 'ko' else f'paragraph {paragraph_number}')

        def read(node, hide=False):
            suppressed = hide or any(not field.show_result for field in field_results)
            nonlocal paragraph_number, story_location, readable
            tag = node.tag
            if tag==W+"p": paragraph_number+=1
            if tag in (W+"drawing",W+"pict",W+"object"):
                boxes=node.findall(".//"+W+"txbxContent")
                if boxes:
                    location=paragraph_location()
                    if suppressed: return ""
                    if ask is not None and len(boxes)==1:
                        # Word can position a floating box off-page or behind another object.
                        # Only its displayed story is eligible for explicit local selection.
                        if any(el.tag in (W+"footnoteReference",W+"endnoteReference",W+"drawing",W+"pict") for el in boxes[0].iter()):
                            k.omit("unread_text_box",location)
                            return ""
                        # A text box has its own paragraphs. Its contents must not
                        # advance the numbering of the story that contains its anchor.
                        box_checkpoint = omission_checkpoint()
                        anchor_number, parent_story = paragraph_number, story_location
                        anchor_counts, paragraphs_format.counters = paragraphs_format.counters, {}
                        story_location = location + (" 텍스트 상자 · " if lang == "ko" else " text box · ")
                        paragraph_number = 0
                        try:
                            text = read(boxes[0], hide)
                        finally:
                            paragraph_number, story_location = anchor_number, parent_story
                            paragraphs_format.counters = anchor_counts
                        validate_text(text)
                        question=(f"{location} 텍스트 상자의 위치를 원본과 대조했습니까? 이 글을 포함할까요?"
                                  if lang=="ko" else f"{location} Include this text box after checking its position in the original?")
                        if text and ask(question+"\n"+text+" [y/N] ").strip().lower()=="y":
                            k.counts["position_included"]+=1
                            return text
                        restore_omissions(box_checkpoint)
                        if text:
                            k.omit("declined_text_box", location)
                            return ""
                    k.omit("unread_text_box" if len(boxes)>1 else "text_shape", location)
                    return ""
                if suppressed:
                    return ""
                reason = "text_shape" if not legacy_omissions and _drawing_has_text(node) else "objects"
                k.omit(reason, paragraph_location())
                k.counts["alt"] += sum("descr" in e.attrib or "title" in e.attrib for e in node.iter())
                if tag == W+"object":
                    return "〔개체 · 텍스트 미추출〕" if lang == "ko" else "[Object · text not extracted]"
                return "〔그림 · 텍스트 미추출〕" if lang == "ko" else "[Image · text not extracted]"
            if tag==W+"del":
                k.counts["deleted"] += 1
                return ""
            if tag==W+"sdt":
                if enabled(node.find("./"+W+"sdtPr/"+W+"showingPlcHdr")):
                    k.counts["placeholder"]+=1
                    return ""
                value=node.find(W+"sdtContent")
                if value is None:
                    k.counts["extra_text"]+=1
                    return ""
                return read(value,hide)
            if tag==W+"instrText":
                if field_results and field_results[-1].checkbox:
                    field_results[-1].instruction += node.text or ""
                k.counts["fields"]+=1
                return ""
            if tag==W+"fldSimple":
                k.counts["fields"]+=1
                return "".join(read(child,hide) for child in node)
            if tag in (W+"footnoteReference",W+"endnoteReference"):
                if suppressed: return ""
                kind="footnote" if tag==W+"footnoteReference" else "endnote"
                ident=node.attrib[W+"id"]
                pair=(kind,ident)
                if pair not in printed_notes and pair not in referenced_notes:
                    referenced_notes.append(pair)
                title={"footnote":"각주","endnote":"미주"}[kind] if lang=="ko" else kind.title()
                return f"[{title} {ident}]"
            if tag==_MC+"AlternateContent":
                fallback=node.find(_MC+"Fallback")
                if (not legacy_omissions and not suppressed and _drawing_has_text(node)
                        and (fallback is None or not _drawing_has_text(fallback))):
                    k.omit("text_shape", paragraph_location())
                elif fallback is None:
                    k.omit("unknown_item", paragraph_location())
                if fallback is None:
                    return ""
                return "".join(read(child,hide) for child in fallback)
            if tag==W+"fldChar":
                state=node.get(W+"fldCharType")
                if state == "begin":
                    field_results.append(Field(checkbox=checkbox_mark(node), hidden=suppressed))
                elif state == "separate" and field_results:
                    field_results[-1].show_result = not field_results[-1].checkbox
                elif state == "end" and field_results:
                    field = field_results.pop()
                    if field.checkbox:
                        if field.instruction.strip().upper() != "FORMCHECKBOX":
                            raise unsupported()
                        if not (hide or field.hidden):
                            readable = True
                            return field.checkbox
                else:
                    raise unsupported()
                return ""
            if tag == W+"noBreakHyphen":
                return "" if suppressed else "-"
            if tag==W+"t":
                text = "" if suppressed else node.text or ""
                if text.strip():
                    readable = True
                return text
            if tag in (W+"tab",W+"br",W+"cr"):
                return "" if suppressed else ("\t" if tag==W+"tab" else "\n")
            if tag == W+"r" and legacy_omissions and node.find(W+"commentReference") is not None:
                if all(c.tag in (W+"commentReference",W+"rPr") for c in node):
                    k.counts["extra_text"] += 1
                    return ""
            if tag in (W+"p",W+"r"):
                props = node.find(W+("pPr" if tag==W+"p" else "rPr"))
                if props is not None:
                    style = props.find(W+("pStyle" if tag==W+"p" else "rStyle"))
                    hide = hide or (tag==W+"r" and hidden(props)) or (style is not None and inherited(style.attrib[W+"val"]))
                if hide and tag==W+"r": k.counts["hidden_text"] += 1
            allowed = ("body","hdr","ftr","tbl","tr","tc","p","r","hyperlink","ins","sdtContent","txbxContent","smartTag","customXml","dir","bdo","footnote","endnote")
            if tag not in {W+t for t in allowed}:
                if tag == W+"commentReference" and not legacy_omissions:
                    return ""
                if tag not in {W+t for t in ("pPr","rPr","tblPr","tblGrid","tcPr","trPr","sectPr","tblPrEx","proofErr","bookmarkStart","bookmarkEnd","lastRenderedPageBreak","commentRangeStart","commentRangeEnd","rPrChange","pPrChange","customXmlPr","smartTagPr","footnoteRef","endnoteRef")}:
                    k.omit("unknown_item",paragraph_location())
                return ""
            if tag == W+"tbl":
                text = table(node, lambda child: read(child, hide), k.counts, lang)
                return "" if hide else text
            parts = [read(c,hide) for c in node]
            if node is root and path == k.start:
                line = output_line
                paragraphs = tables = blocks = 0
                body = []
                previous_table = False
                for child, part in zip(node, parts):
                    if child.tag == W+"p":
                        paragraphs += 1
                        location = 'word-paragraph', paragraphs
                    elif child.tag == W+"tbl":
                        tables += 1
                        location = 'table', tables
                    else:
                        blocks += 1
                        location = 'block', blocks
                    if part:
                        # Keep adjacent Word tables independent even where
                        # the intervening empty paragraph has no text.
                        if previous_table and child.tag == W+"tbl":
                            body.append("")
                            line += 1
                        previous_table = child.tag == W+"tbl"
                        body.append(part)
                        k.counts.section_lines[line] = location
                        line += part.count('\n') + 1
                return "\n".join(body)
            block_story = tag in (W+"sdtContent", W+"txbxContent", W+"footnote", W+"endnote")
            if tag == W+"tc":
                return "\n".join(text for child, text in zip(node, parts) if text or child.tag == W+"p")
            if tag in (W+"body",W+"hdr",W+"ftr",W+"tr") or (
                block_story and any(child.tag in (W+"p", W+"tbl") for child in node)
            ):
                return "\n".join(p for p in parts if p)
            if tag == W+"p" and not hide:
                return paragraphs_format.format(props, "".join(parts))
            return "".join(parts)

        paragraph_number=0
        page_checkpoint = omission_checkpoint() if path in configured and needs_page_check else None
        story_text = read(root,default_hidden)
        if field_results: raise unsupported()
        if page_checkpoint is not None:
            validate_text(story_text)
            if lang == "ko":
                prompt = page_location + "입니다. 원본에 표시되는지 확인한 뒤 이 문구를 포함할까요?"
            else:
                # Preserve the existing question for a single use.
                if len(uses) == 1 and len(next(iter(uses.values()))) == 1:
                    (kind, variant), (number,) = next(iter(uses.items()))
                    title = f"Section {number}, {variant} {kind}"
                else:
                    title = page_location[0].upper() + page_location[1:]
                prompt = title + ". If you see this text in the original, include it?"
            if not story_text.strip() or ask is None or ask(prompt+"\n"+story_text+" [y/N] ").strip().lower() != "y":
                restore_omissions(page_checkpoint)
                k.omit("page_story", page_location)
                referenced_notes.clear()
                continue
        append_output(story_text)
        while referenced_notes:
            kind,ident=referenced_notes.pop(0)
            if RT+kind+"s" not in related: raise unsupported()
            note=load_notes(kind).get(ident)
            if note is None: raise unsupported()
            printed_notes.add((kind,ident))
            if any(n.tag in (W+"ins",W+"del",W+"moveFrom",W+"moveTo") or n.tag.endswith("Change") for n in note.iter()):
                raise unsupported()
            title={"footnote":"각주","endnote":"미주"}[kind] if lang=="ko" else kind.title()
            if not ident or not ident.isascii() or not ident.isdigit(): raise unsupported()
            story_location = f'{title} {ident} '
            paragraph_number = 0
            paragraphs_format.counters = {}
            append_output(f"[{title} {ident}] "+read(note,default_hidden), (kind,int(ident)))
            if field_results: raise unsupported()
    note_kinds = () if legacy_omissions else ("footnote", "endnote")
    for kind in note_kinds:
        if related.get(RT+kind+"s") not in k.names:
            continue
        try:
            notes = load_notes(kind)
        except OfficeResourceLimit:
            raise
        except (ParseError, PreviewError, KeyError):
            # The part was not needed for the body reading, but may hold text.
            k.counts["extra_text"] += 1
            continue
        if any((kind, ident) not in printed_notes and not _standard_note_separator(note)
               for ident, note in notes.items()):
            k.counts["extra_text"] += 1
    if not readable:
        # Synthetic markers alone do not constitute a readable document.
        raise unsupported()
    return "\n\n".join(t for t in output if t)+"\n"
