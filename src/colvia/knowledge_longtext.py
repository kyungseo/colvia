"""In-memory line and reader windows for fully verified local text."""
import re

LOCAL_TEXT_LIMIT = 16 * 1024**2
WINDOW_CHARACTERS = 48 * 1024
WINDOW_LINES = 240
TEXT_FORMATS = {".md", ".txt"}

# Keep the line breaks used by str.splitlines(), including files with CRLF.
LINE_BREAK = re.compile(r"\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]")


def text_limit(path, default):
    return LOCAL_TEXT_LIMIT if path.suffix.lower() in TEXT_FORMATS else default


def line_locations(content):
    start = 0
    for marker in LINE_BREAK.finditer(content):
        yield start, marker.start()
        start = marker.end()
    if start < len(content):
        yield start, len(content)


def lines(content):
    for start,end in line_locations(content):
        yield content[start:end]


def nearby_lines(content, locations):
    selected = {line for location in locations for line in range(max(1,location-2),location+3)}
    if not selected:
        return {}
    last = max(selected)
    result = {}
    for number,(start,end) in enumerate(line_locations(content),1):
        if number in selected:
            result[number] = content[start:end]
        if number >= last:
            break
    return result


def excerpt(locations, line, start, end):
    selected = locations.get(line,"")
    if not 0 <= start < end <= len(selected):
        return None
    before = [locations[number][-360:] for number in range(max(1,line-2),line) if number in locations]
    after = [locations[number][:360] for number in range(line+1,line+3) if number in locations]
    if start:
        before.append(selected[max(0,start-360):start])
    if end < len(selected):
        after.insert(0,selected[end:end+360])
    return selected[start:end], {"start":max(1,line-2),"before":"\n".join(before),"after":"\n".join(after)}


def character_offset(content, line, column):
    from itertools import islice

    found = next(islice(line_locations(content),line-1,None),None) if line >= 1 else None
    if found is None or not 0 <= column <= found[1]-found[0]:
        return None
    return found[0]+column


def window(content, target):
    """Find the bounded, contiguous window that contains a verified character offset."""
    start = 0
    first_line = 1
    previous = None
    size = len(content)
    if not 0 <= target < size:
        return None
    while start < size:
        limit = min(start+WINDOW_CHARACTERS,size)
        if start < limit < size and content[limit-1:limit+1] == "\r\n":
            limit += 1
        count = 0
        end = limit
        for boundary in LINE_BREAK.finditer(content,start,limit):
            count += 1
            end = boundary.end()
            if count >= WINDOW_LINES:
                break
        if target < end:
            return {"first_line":first_line,"offset":start,"end":end,
                    "previous":previous,"next":end if end < size else None}
        previous,start = start,end
        first_line += count
    return None
