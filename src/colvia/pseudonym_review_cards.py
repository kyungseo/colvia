"""Owner-only card boundaries in the exact text prepared for transfer."""

from bisect import bisect_right
import csv
from io import StringIO
import re

from ._copydesk.text_render import translated_offset
from .ui_language import ui_text


def source_sections(driver):
    if driver.source_sections:
        start,kind,number=driver.source_sections[0]
        return ((0,kind,number),*driver.source_sections[1:])
    text=driver.document.source
    if driver.source_type=='.csv':
        offsets=[0]
        offsets.extend(match.end() for match in re.finditer(r'\r\n|\r|\n',text))
        rows=csv.reader(StringIO(text,newline=''))
        result=[]
        previous=0
        for number,_ in enumerate(rows,1):
            if (number-1)%20==0:
                result.append((offsets[previous],'row',number))
            previous=rows.line_num
        return tuple(result)
    if driver.source_type=='.md':
        headings=[match.start() for match in re.finditer(r'(?m)^#{1,6} \S',text)]
        if headings:
            if headings[0]:
                headings.insert(0,0)
            return tuple((start,'section',i) for i,start in enumerate(headings,1))
    starts=[0]
    starts.extend(match.end() for match in re.finditer(r'\n(?:[ \t]*\n)+(?=\S)',text))
    return tuple((pos,'paragraph',i) for i,pos in enumerate(starts,1))


def title(kind,number):
    labels={
        'slide': ('슬라이드 {}','Slide {}'),
        'page': ('{}쪽','Page {}'),
        'sheet': ('보이는 시트 {}','Visible sheet {}'),
        'section': ('절 {}','Section {}'),
        'paragraph': ('문단 {}','Paragraph {}'),
        'row': ('{}번째 행부터','From row {}'),
        'word-paragraph': ('본문 문단 {}','Body paragraph {}'),
        'table': ('표 {}','Table {}'),
        'block': ('본문 블록 {}','Body block {}'),
        'footnote': ('각주 {}','Footnote {}'),
        'endnote': ('미주 {}','Endnote {}'),
    }
    return ui_text(*labels[kind]).format(number)


def location(sections,starts,offset):
    if sections:
        _,kind,number=sections[max(0,bisect_right(starts,offset)-1)]
        return title(kind,number)
    return ui_text('본문','Document text')


def display_cards(cards, sections):
    """Hide the generated PPTX line when its slide already has a card title."""
    slide_headers = {title(kind, number): (f"슬라이드 {number}\n", f"Slide {number}\n")
                     for _, kind, number in sections if kind == 'slide'}
    return tuple((label, body.split('\n', 1)[1] if body.startswith(slide_headers.get(label, ())) else body)
                 for label, body in cards)


def card_pages(preview,sections,masked,*,budget,marker='〔가림〕'):
    # Masking only replaces the existing ranges with the same marker as the delivered copy.
    replacements=tuple((first,last,len(marker)) for first,last in masked)
    mapped=[]
    shift=0
    edit_number=0
    for offset,kind,number in sections:
        while edit_number<len(replacements) and replacements[edit_number][1]<=offset:
            first,last,width=replacements[edit_number]
            shift+=width-(last-first)
            edit_number+=1
        active=replacements[edit_number:edit_number+1]
        mapped.append((shift+translated_offset(offset,active),kind,number))
    if not mapped:
        mapped=[(0,'paragraph',1)]
    batch=[]
    current=0
    for index,(offset,kind,number) in enumerate(mapped):
        end=mapped[index+1][0] if index+1<len(mapped) else len(preview)
        part=0
        while offset<end:
            limit=min(offset+budget,end)
            if limit<end:
                newline=preview.rfind('\n',offset,limit)
                if newline>=offset:
                    limit=newline+1
            label=title(kind,number)
            if part:
                label+=ui_text(' · 이어짐 {}',' · continued {}').format(part+1)
            body=preview[offset:limit]
            if batch and (current+len(body)>budget or len(batch)>=14):
                yield tuple(batch)
                batch=[]
                current=0
            batch.append((label,body))
            current+=len(body)
            part+=1
            offset=limit
    if batch:
        yield tuple(batch)
