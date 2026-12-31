"""Turn visible spreadsheet cells into CSV records without evaluating formulas."""
import csv
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP, localcontext
import io
import re
from .copy_names import PreviewError
from .copy_ooxml import A, BASE, R, RT, S, on, unsupported


class SpreadsheetLayoutError(PreviewError):
    pass


def strings(node):
    return "".join(child.text or "" for part in node for child in
                   ([part] if part.tag == S+"t" else part.findall(S+"t") if part.tag == S+"r" else []))


def column(label):
    n = 0
    for letter in label:
        n = n*26 + ord(letter)-64
    if not 1 <= n <= 16384: raise unsupported()
    return n


def drawing_location(anchor, namespace, place):
    col = anchor.findtext(namespace+"from/"+namespace+"col", "")
    row = anchor.findtext(namespace+"from/"+namespace+"row", "")
    if not re.fullmatch(r"[0-9]{1,5}", col) or not re.fullmatch(r"[0-9]{1,7}", row):
        return place
    number = int(col) + 1
    if number > 16384 or int(row) >= 1048576:
        return place
    letters = ""
    while number:
        number, digit = divmod(number-1, 26)
        letters = chr(65+digit) + letters
    return f"{place} · {letters}{int(row)+1}"


def section(code, index):
    # A quoted or escaped semicolon is a literal, not a new section.
    tokens = re.findall(r'"[^"]*"|\\.|\[[^]]*\]|_.|\*.|.', code)
    sections = [[]]
    for token in tokens:
        if token == ";":
            sections.append([])
        else:
            sections[-1].append(token)
    if len(sections)>4 or any(t.startswith("[") and re.match(r"\[[<>=]",t) for group in sections for t in group):
        return None
    if index==3 and len(sections)<4:
        return ["@"]
    if index==2 and len(sections)<3 or index>=len(sections):
        index=0
    return [t for t in sections[index] if not (t.startswith("[") and
            re.fullmatch(r"\[(?:\$-[\da-fA-F]+|black|blue|cyan|green|magenta|red|white|yellow|color\d+)\]",t,re.I))]


def displayed(raw, code, date1904, counts, lang):
    n=Decimal(raw)
    if not n.is_finite() or abs(n.adjusted())>100: raise unsupported()
    index=0 if n>0 else 1 if n<0 else 2
    tokens=section(code,index)
    if tokens is None:
        counts["unknown_cell"]+=1
        return None
    tokens=[t for t in tokens if not t.startswith(("_","*"))]
    if not tokens:
        counts["hidden_format"]+=1
        return None
    fmt="".join(tokens)
    if fmt in ("General","@"): return raw
    def literal(t):
        if t.startswith('"'): return t[1:-1]
        if t.startswith("\\"): return t[1:]
        return t
    if re.search(r'y+|d+', "".join(t for t in tokens if len(t)==1),re.I):
        if n<0 or n>2958465 or (not date1904 and int(n)==60): raise unsupported()
        if fmt.lower() in ("m/d/yy","mm-dd-yy","yyyy-mm-dd","m/d/yyyy"):
            epoch=datetime(1904,1,1) if date1904 else datetime(1899,12,30 if n>=61 else 31)
            return (epoch+timedelta(days=int(n))).date().isoformat()
        if re.fullmatch(r'yyyy"년"\s*m{1,2}"월"\s*d{1,2}"일"',fmt,re.I):
            epoch=datetime(1904,1,1) if date1904 else datetime(1899,12,30 if n>=61 else 31)
            d=epoch+timedelta(days=int(n))
            return f"{d.year}년 {d.month}월 {d.day}일"
    # Locate placeholders in the tokens, before unquoting. A quoted "0" is
    # literal output and must never reveal the underlying number.
    slots=[i for i,t in enumerate(tokens) if t in ("0","#","?")]
    def literal_only(parts):
        return all(t.startswith(('"',"\\")) or t in (" ","$","₩","+","-","(",")") for t in parts)
    # Accounting zero sections can display a literal dash followed by
    # optional digits ("?") used solely to align the decimal places.
    if n == 0 and '"-"' in tokens and tokens[-1] == "?":
        end = len(tokens)
        while end and tokens[end-1] == "?":
            end -= 1
        if literal_only(tokens[:end]):
            return "".join(map(literal, tokens[:end]))
    if not slots and literal_only(tokens):
        return "".join(literal(t) for t in tokens)
    if slots:
        first,last=slots[0],slots[-1]
        pattern="".join(tokens[first:last+1])
        numeric=re.fullmatch(r"(#,##0|0)(?:\.(0{1,10}))?",pattern)
        prefix=tokens[:first]
        suffix=tokens[last+1:]
        percent=suffix[:1]==["%"]
        if percent: suffix=suffix[1:]
        if numeric and literal_only(prefix) and literal_only(suffix):
            negative_section = n<0 and any(t==";" for t in re.findall(r'"[^"]*"|\\.|\[[^]]*\]|_.|\*.|.',code))
            value=abs(n) if negative_section else n
            with localcontext() as precision:
                precision.prec=max(32,len(n.as_tuple().digits)+12,n.adjusted()+14)
                precision.rounding=ROUND_HALF_UP
                if percent: value*=100
                places=len(numeric[2] or "")
                number=format(value,("," if "," in numeric[1] else "")+"."+str(places)+"f")
            return "".join(map(literal,prefix))+number+("%" if percent else "")+"".join(map(literal,suffix))
    counts["unknown_cell"]+=1
    return None


from bisect import bisect_left, bisect_right


def merged_rows(page):
    """Index merge spans only for rows actually stored in the sheet."""
    numbers = sorted({int(row.attrib["r"]) for row in page.findall("./"+S+"sheetData/"+S+"row")})
    spans = {}
    assignments = 0
    for merge in page.findall("./"+S+"mergeCells/"+S+"mergeCell"):
        match = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]{0,6}):([A-Z]{1,3})([1-9][0-9]{0,6})", merge.get("ref", ""))
        if not match:
            raise unsupported()
        left, first, right, last = column(match[1]), int(match[2]), column(match[3]), int(match[4])
        if not (1 <= left <= right <= 16384 and 1 <= first <= last <= 1048576):
            raise unsupported()
        start, end = bisect_left(numbers, first), bisect_right(numbers, last)
        assignments += end - start
        if assignments > 1000000:
            raise unsupported()
        for number in numbers[start:end]:
            spans.setdefault(number, []).append((left, right, number == first))
    for intervals in spans.values():
        intervals.sort()
        if any(prev[1] >= curr[0] for prev, curr in zip(intervals, intervals[1:])):
            raise unsupported()
    return spans


def extract(k, lang, grid=False, *, legacy_omissions=False):
    rows = io.StringIO()
    writer = csv.writer(rows,lineterminator="\n")
    writer.writerow(["시트","셀","내용"] if lang=="ko" else ["Sheet","Cell","Value"])
    formats = {0:"General",1:"0",2:"0.00",3:"#,##0",4:"#,##0.00",9:"0%",10:"0.00%",14:"m/d/yy",49:"@"}
    styles = [0]
    shared = []
    for typ, path in k.rels(k.start).values():
        if typ == RT+"styles":
            style = k.xml(path)
            formats.update({int(x.attrib["numFmtId"]):x.attrib["formatCode"] for x in style.findall("./"+S+"numFmts/"+S+"numFmt")})
            styles = [int(x.get("numFmtId",0)) for x in style.findall("./"+S+"cellXfs/"+S+"xf")]
        if typ == RT+"sharedStrings":
            shared = [strings(si) for si in k.xml(path).findall(S+"si")]
    sheets = k.main.findall("./"+S+"sheets/"+S+"sheet")
    if not sheets: raise unsupported()
    k.counts["defined"] += len(k.main.findall("./"+S+"definedNames/"+S+"definedName"))
    date1904 = on(k.main.find(S+"workbookPr").get("date1904")) if k.main.find(S+"workbookPr") is not None else False
    visible_tab = 0
    section_offsets = {}
    for tab in sheets:
        if tab.get("state","visible") != "visible":
            k.counts["hidden_sheet"] += 1
            continue
        visible_tab += 1
        section_start = rows.tell()
        place = (f"보이는 시트 {visible_tab}" if lang == "ko" else f"visible sheet {visible_tab}")
        path = k.target(k.start,tab.attrib[R+"id"],"worksheet")
        page = k.xml(path)
        if page.tag != S+"worksheet": raise unsupported()
        k.rels(path)
        for drawing in page.findall(S+"drawing"):
            drawing_path=k.target(path,drawing.attrib[R+"id"],"drawing")
            drawing_xml=k.xml(drawing_path)
            namespace = "{"+BASE+"drawingml/2006/spreadsheetDrawing}"
            shape_tag = namespace+"sp"
            for anchor in drawing_xml:
                location = drawing_location(anchor, namespace, place)
                for shape in anchor.iter(shape_tag):
                    texts = (node.text or "" for node in shape.iter(A+"t"))
                    if any(text if legacy_omissions else text.strip() for text in texts):
                        k.omit("text_shape", location)
                    else:
                        k.counts["objects"] += 1
            if not any(node.tag==shape_tag for node in drawing_xml.iter()):
                k.counts["objects"]+=1
            k.counts["alt"]+=sum("descr" in e.attrib or "title" in e.attrib for e in drawing_xml.iter())
        if page.find(S+"conditionalFormatting") is not None:
            raise SpreadsheetLayoutError("조건부 서식이 적용된 시트입니다.", "The sheet uses conditional formatting.")
        if (page.find(S+"sheetFormatPr") is not None and on(page.find(S+"sheetFormatPr").get("zeroHeight"))):
            raise SpreadsheetLayoutError("기본 행 높이가 숨김인 시트입니다.", "The sheet hides rows by default.")
        if page.find(S+"tableParts") is not None or any("/querytables/" in p.lower() for p in k.names):
            raise SpreadsheetLayoutError("Excel 표 또는 외부 쿼리가 연결된 시트입니다.", "The sheet contains an Excel table or external query.")
        merges = merged_rows(page) if page.find(S+"mergeCells") is not None else {}
        column_styles=[]
        masters={}
        for cell in page.iter(S+"c"):
            formula=cell.find(S+"f")
            if formula is not None and formula.get("t")=="shared" and formula.text:
                ident=formula.get("si")
                if not ident or ident in masters: raise unsupported()
                masters[ident]=(formula.text,formula.get("ref",""))
        k.counts["validation"] += len(page.findall("./"+S+"dataValidations/"+S+"dataValidation"))
        hidden = []
        for c in page.findall("./"+S+"cols/"+S+"col"):
            if on(c.get("hidden")) or float(c.get("width","1")) == 0:
                lo, hi = int(c.attrib["min"]), int(c.attrib["max"])
                if not 1<=lo<=hi<=16384: raise unsupported()
                hidden.append((lo,hi))
                k.counts["hidden_col"] += hi-lo+1
            if "style" in c.attrib:
                column_styles.append((int(c.attrib["min"]),int(c.attrib["max"]),int(c.attrib["style"])))
        for row in page.findall("./"+S+"sheetData/"+S+"row"):
            if on(row.get("hidden")) or float(row.get("ht","1")) == 0:
                k.counts["hidden_row"] += 1
                continue
            for cell in row.findall(S+"c"):
                addr = cell.attrib["r"]
                match = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]{0,6})",addr)
                if not match: raise unsupported()
                col = column(match[1])
                if any(lo<=col<=hi for lo,hi in hidden): continue
                if merges:
                    number = int(match[2])
                    if number != int(row.attrib["r"]):
                        raise unsupported()
                    spans = merges.get(number, [])
                    pos = bisect_right(spans, (col, 16385, True)) - 1
                    if pos >= 0:
                        left, right, first_row = spans[pos]
                        if col <= right and not (first_row and col == left):
                            k.counts["merged_covered"] += 1
                            continue
                typ = cell.get("t","n")
                raw = cell.findtext(S+"v","")
                default_style=next((style for lo,hi,style in column_styles if lo<=col<=hi),0)
                idx = int(cell.get("s",row.get("s",default_style)))
                if not 0<=idx<len(styles): raise unsupported()
                code = formats.get(styles[idx])
                if code==";;;":
                    k.counts["hidden_format"] += 1
                    continue
                formula = cell.find(S+"f")
                if formula is not None:
                    if not raw and (typ != "str" or cell.find(S+"v") is None):
                        raise SpreadsheetLayoutError("저장 계산값이 없는 셀입니다. "+addr, "No saved formula result at "+addr)
                    expr = formula.text or ""
                    if formula.get("t")=="shared":
                        expr,area=masters.get(formula.get("si"),("",""))
                        limits=re.fullmatch(r"([A-Z]+)([0-9]+):([A-Z]+)([0-9]+)",area)
                        if not limits or not (column(limits[1])<=col<=column(limits[3]) and int(limits[2])<=int(match[2])<=int(limits[4])):
                            expr=""
                    literals_removed = re.sub(r'"(?:[^"]|"")*"', '""', expr)
                    functions = re.findall(r"([A-Za-z_.][A-Za-z_.0-9]*)\s*\(", literals_removed)
                    if (not expr or "[" in literals_removed or "|" in literals_removed or formula.get("t","normal") not in ("normal","shared")
                            or any(n.upper() not in {"SUM","N","MIN","MAX","AVERAGE","ROUND","IF","AND","OR","COUNT"}
                                   for n in functions)
                            or any("/externallinks/" in n.lower() for n in k.names)):
                        k.omit("unsupported_formula", f"{place} · {addr}")
                        continue
                    k.counts["formula"] += 1
                    k.counts["ref_warning"] += 1
                if code is None:
                    k.omit("unknown_cell", f"{place} · {addr}")
                    continue
                unknown_before=k.counts["unknown_cell"]
                if typ == "s":
                    index = int(raw)
                    if not 0<=index<len(shared): raise unsupported()
                    value = shared[index]
                elif typ=="inlineStr": value = strings(cell.find(S+"is"))
                elif typ=="b" and raw in ("0","1"): value = "TRUE" if raw=="1" else "FALSE"
                elif typ in ("str","d"): value = raw
                elif typ=="e" and raw in {"#N/A","#REF!","#DIV/0!","#VALUE!","#NAME?","#NULL!","#NUM!"}: value=raw
                elif typ == "n": value = displayed(raw,code,date1904,k.counts,lang) if raw else ""
                else: raise unsupported()
                if value is None:
                    if code!=";;;" and k.counts["unknown_cell"]>unknown_before:
                        locations=k.counts.locations.setdefault("unknown_cell",[])
                        if len(locations)<30: locations.append(f"{place} · {addr}")
                    continue
                if typ!="n":
                    display=section(code,3)
                    if display is None:
                        k.omit("unknown_cell",f"{place} · {addr}")
                        continue
                    display = [t for t in display if not t.startswith(("_", "*"))]
                    if display != ["@"]:
                        # Preserve visible wording from the text section. Never expose
                        # the stored value unless the section contains a text placeholder.
                        if not all(t=="@" or t==" " or t.startswith(('"',"\\")) for t in display):
                            k.omit("unknown_cell",f"{place} · {addr}")
                            continue
                        if "@" not in display:
                            k.counts["hidden_format"]+=1
                        if len(value)*display.count("@")+sum(map(len,display))>1024**2:
                            raise unsupported()
                        value="".join(value if t=="@" else t[1:-1] if t.startswith('"')
                                      else t[1:] if t.startswith("\\") else t for t in display)
                        if not value: continue
                def safe(v):
                    return "'"+v if v.lstrip().startswith(("=","+","-","@")) or v.startswith(("\t","\r")) else v
                if rows.tell() + len(value) + len(tab.attrib["name"]) > 1024**2:
                    raise unsupported()
                writer.writerow((safe(tab.attrib["name"]),addr,safe(value)))
        if rows.tell() != section_start:
            section_offsets[section_start] = ('sheet', visible_tab)
    if not grid:
        content = rows.getvalue()
        offset = 0
        for number,line in enumerate(content.splitlines(keepends=True),1):
            if offset in section_offsets:
                k.counts.section_lines[number] = section_offsets[offset]
            offset += len(line)
        return content
    cells={}
    width=0
    for tab,addr,value in list(csv.reader(io.StringIO(rows.getvalue())))[1:]:
        label,number=re.fullmatch(r"([A-Z]+)([0-9]+)",addr).groups()
        col=column(label)
        width=max(width,col)
        cells.setdefault((tab,int(number)),{})[col]=value
    if (len(cells)+1)*(width+2)>100000: raise unsupported()
    out=io.StringIO()
    writer=csv.writer(out,lineterminator="\n")
    def letters(n):
        label=""
        while n:
            n,remainder=divmod(n-1,26)
            label=chr(65+remainder)+label
        return label
    writer.writerow((["시트","행"] if lang=="ko" else ["Sheet","Row"])+[letters(c) for c in range(1,width+1)])
    for (tab,number),values in cells.items():
        writer.writerow([tab,number]+[values.get(c,"") for c in range(1,width+1)])
    return out.getvalue()
