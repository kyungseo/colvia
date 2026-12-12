"""Location-only notices. No source names, object labels, or excluded text enter a copy."""
import csv
from io import StringIO

DETAILS = {
    "declined_text_box": ('사용자가 뺀 텍스트 상자', 'text box you chose to omit'),
    "unread_text_box": ('Copydesk가 읽지 못한 텍스트 상자', 'text box Copydesk could not read'),
    'text_shape': ('도형 안 글', 'text in a shape'),
    'page_story': ('페이지 문구', 'page text'),
    'rotated': ('회전한 도형', 'rotated shape'),
    'partial_shape': ('경계에 걸친 도형', 'shape crossing the slide edge'),
    'unknown_position': ('위치를 확인할 수 없는 도형', 'shape with unknown position'),
    'unknown_item': ('읽지 못한 항목', 'unread item'),
    'unknown_cell': ('읽지 못한 셀 값', 'unread cell value'),
    'unsupported_formula': ('읽지 못한 수식 결과', 'unread formula result'),
}


def notice(counts, kind, lang, quote_number=None):
    ko = lang == 'ko'
    locations = counts.locations
    lines = []
    for reason, labels in DETAILS.items():
        if not counts[reason]:
            continue
        places = []
        for value in locations.get(reason, ()):
            if value.startswith('#'):
                unit = ('시트 ' if ko else 'sheet ') if kind == 'xlsx' else ('슬라이드 ' if ko else 'slide ')
                value = unit + value[1:]
            places.append(value)
        where = ', '.join(places) or ('세부 위치 미확인' if ko else 'exact location unavailable')
        if len(places) >= 30:
            where += ' (최대 30곳 표시)' if ko else ' (up to 30 locations shown)'
        lines.append(f'{where} · {labels[0 if ko else 1]}')
    if not lines:
        return ''
    source = ('이 사본의 원본' if ko else 'Source for this copy') if quote_number is None else (
        f'원본 견적서 {quote_number}' if ko else f'Source quote {quote_number}')
    where = '; '.join(lines)
    return (f'〔{source} 확인 · {where}. 이 부분은 사본에서 빠졌습니다. 조건은 원본에서 확인하세요.〕'
            if ko else f'[{source} · {where}. This material was omitted. Check the original for any conditions.]')


def mark_copy(body, warning, *, as_csv=False):
    if not warning:
        return body
    if not as_csv:
        return warning + '\n\n' + body
    width = len(next(csv.reader(StringIO(body))))
    row = StringIO()
    csv.writer(row, lineterminator='\n').writerow([warning] + [''] * (width-1))
    return body + ('' if body.endswith(('\r','\n')) else '\n') + row.getvalue()
