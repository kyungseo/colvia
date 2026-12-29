"""Local extraction; name replacement and final selection use the common text path."""
from . import copy_docx, copy_pptx, copy_xlsx
from .copy_names import PreviewError, validate_text
from .copy_ooxml import Package, unsupported
from io import BytesIO
from zipfile import ZipFile

LABELS = {
    "alt": ('그림 설명', 'Object descriptions'),
    "authors": ('변경 추적 작성자', 'Revision author attributes'),
    "chart": ('차트', 'Charts'),
    "comments": ('메모', 'Comments'),
    "custom": ('사용자 정의 XML', 'Custom XML'),
    "defined": ('정의된 이름', 'Defined names'),
    "deleted": ('삭제된 변경 구간', 'Deleted passages'),
    "embedding": ('포함 개체', 'Embedded files'),
    "external": ('외부 주소', 'External links'),
    "external_cache": ('외부 연결·캐시', 'External connections or cached items'),
    "extra_text": ('기타 각주·미주 또는 양식 자료', 'Additional note or form material'),
    "fields": ('필드', 'Fields or field instructions'),
    "formula": ('수식 제외 · 저장 계산값 사용', 'Formulas omitted; saved results used'),
    "hidden_col": ('숨김 열', 'Hidden columns'),
    "hidden_format": ('값을 숨기는 서식', 'Cells with hidden values'),
    "merged_covered": ("병합 영역에서 표시되지 않는 셀", "Non-displayed cells in merged ranges"),
    "slide_overlap": ("겹친 도형에서 생략한 문구", "Text omitted from overlapping slide shapes"),
    "hidden_row": ('숨김 행', 'Hidden rows'),
    "hidden_shape": ('숨김 도형', 'Hidden shapes'),
    "hidden_sheet": ('숨김 시트', 'Hidden sheets'),
    "hidden_slide": ('숨김 슬라이드', 'Hidden slides'),
    "hidden_text": ('숨김 서식 구간', 'Hidden text runs'),
    "master": ('사용하지 않은 마스터·레이아웃', 'Unused slide masters and layouts'),
    "inherited_overlap": ('겹침 여부를 확인할 배경 문구(마스터·레이아웃) · 화면에 보이는 글도 사본에서 빠질 수 있습니다', 'Background text omitted (master or layout). Text visible on the slide may be missing from the copy'),
    "notes": ('사본에서 제외한 발표자 노트', 'Speaker notes excluded from the copy'),
    "unread_notes": ('읽지 못한 발표자 노트', 'Unreadable speaker notes'),
    "objects": ('그림·개체', 'Drawings and objects'),
    "off_slide": ('슬라이드 밖 도형', 'Shapes outside the slide'),
    "other": ('해석하지 않은 추가 자료', 'Additional uninterpreted material'),
    "overlap": ('도형이 겹쳐 텍스트 확인 필요', 'Overlapping shapes; check which text is visible'),
    "page_story": ("표시 여부를 확인해야 할 머리글·바닥글", "Headers or footers requiring a page check"),
    "partial_shape": ('슬라이드 경계를 걸친 도형', 'Shapes crossing the slide edge'),
    "pivot": ('피벗 캐시', 'Pivot caches'),
    "placeholder": ('입력 전 자리 표시', 'Empty content controls'),
    "position_included": ('위치 확인 후 포함한 글', 'Text included by choice with unknown position'),
    "properties": ('작성자·회사 등 문서 속성', 'Document properties such as author and company'),
    "raw_format": ('원값으로 표시한 셀', 'Cells shown as raw values'),
    "ref_warning": ('계산값의 참조 범위·최신성 확인 필요', 'Cached results to check for hidden inputs and freshness'),
    "rotated": ('회전한 도형', 'Rotated shapes'),
    "declined_text_box": ('사용자가 뺀 텍스트 상자', 'text box you chose to omit'),
    "unread_text_box": ('Copydesk가 읽지 못한 텍스트 상자', 'text box Copydesk could not read'),
    "text_shape": ('텍스트가 있는 도형', 'Shapes containing text'),
    "thumbnail": ('썸네일', 'Thumbnails'),
    "unknown_cell": ('판정 불가 셀', 'Uninterpreted cells'),
    "unknown_item": ('판정 불가 항목 제외', 'Uninterpreted items omitted'),
    "unknown_position": ('위치를 확인할 수 없는 도형', 'Shapes with unknown position'),
    "unread_comments": ('개수를 확인하지 못한 메모 자료', 'Comment material with unknown count'),
    "unsupported_formula": ('지원하지 않는 수식의 저장값', 'Cached results of unsupported formulas'),
    "validation": ('유효성 목록·조건 제외', 'Validation rules omitted; lists may refer to excluded cells'),
}


EXTRACTED_TEXT_LIMIT = 1024**2


class ExtractedTextLimit(PreviewError):
    pass


def extract_bytes(data, ext, lang, ask, *, choose_grid=False, legacy_omissions=False):
    with ZipFile(BytesIO(data)) as archive:
        k = Package(archive, ext.lstrip("."))
        if ext == ".xlsx":
            prompt = "원래 행·열 위치를 유지한 표로 볼까요?" if lang=="ko" else "Use a grid with the original row and column positions?"
            grid = choose_grid and ask(prompt+" [y/N] ").strip().lower()=="y"
            content = copy_xlsx.extract(k,lang,grid=grid,legacy_omissions=legacy_omissions)
        elif ext == ".pptx": content = copy_pptx.extract(k,lang,ask)
        else:
            try:
                content = copy_docx.extract(k,lang,ask=ask,legacy_omissions=legacy_omissions)
            except copy_docx.TrackedReadingRequired as error:
                prompt = str(error) if lang=="ko" else error.en
                if ask(prompt+" [y/N] ").strip().lower() != "y": raise
                k.counts.clear()
                k.counts.locations.clear()
                k.relationships.clear()
                k.rels("")
                content = copy_docx.extract(k,lang,True,ask=ask,legacy_omissions=legacy_omissions)
        k.extras(legacy_omissions=legacy_omissions)
        if len(content.encode("utf-8")) > EXTRACTED_TEXT_LIMIT:
            raise ExtractedTextLimit('추출한 텍스트가 1 MiB를 넘습니다.', 'Extracted text exceeds 1 MiB.')
        validate_text(content)
        return content,k.counts


PRESENCE_ONLY = {"extra_text","other","properties","unread_comments","custom","notes","master","pivot","chart","embedding","thumbnail","external_cache","objects"}
VISIBLE_OMISSIONS = {"slide_overlap","inherited_overlap","page_story","other","unread_notes","unknown_item","unknown_cell","unsupported_formula","rotated","partial_shape","unknown_position","objects","text_shape","declined_text_box","unread_text_box","chart","extra_text"}
READING_NOTES = {"position_included","formula","ref_warning","overlap","raw_format"}


def describe_counts(counts, lang):
    sections = []
    index=int(lang!="ko")
    groups = (
        (("숨김 내용과 제외한 자료","Hidden content and material omitted"),set(counts)-VISIBLE_OMISSIONS-READING_NOTES),
        (("원본에서 확인할 내용","Visible or unrecognized items to check in the original"),VISIBLE_OMISSIONS),
        (("읽을 때 확인할 점","Reading notes"),READING_NOTES))
    for titles,keys in groups:
        labels=[]
        for key in sorted(keys):
            if not counts[key]: continue
            count=("있음","present")[index] if key in PRESENCE_ONLY else str(counts[key])
            if key == "inherited_overlap":
                numbers = ", ".join(str(number) for number, _ in counts.slide_notes.values())
                places = ("원본 슬라이드 " if lang == "ko" else "Original slide numbers: ") + numbers
            else:
                places=", ".join(counts.locations.get(key,[]))
            labels.append(LABELS[key][index]+" · "+count+(" ("+places+")" if places else ""))
        if labels: sections.append(titles[index]+"\n"+"\n".join(labels))
    sections.append(("금액·날짜·지역처럼 문맥으로 알아볼 수 있는 내용은 남습니다.",
           "Amounts, dates and places can still identify people or organizations.")[index])
    return "\n\n".join(sections)
