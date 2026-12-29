"""Serialize visible Word paragraphs and grids without rendering external resources."""

import re

from .copy_ooxml import W, on, unsupported


def _value(parent, child, default=None):
    element = parent.find(W + child) if parent is not None else None
    return element.get(W + "val", default) if element is not None else default


def _integer(raw, maximum):
    if raw is None or not re.fullmatch(r"[0-9]{1,10}", raw):
        raise ValueError
    number = int(raw)
    if number > maximum:
        raise ValueError
    return number


def _levels(parent, tag):
    levels = {}
    for item in parent.findall(W + tag):
        index = _integer(item.get(W + "ilvl"), 8)
        if index in levels:
            raise ValueError
        levels[index] = item
    return levels


def _numeral(number, fmt):
    if fmt == "decimal":
        return str(number)
    if fmt == "decimalZero":
        return f"{number:02d}"
    if fmt in ("upperLetter", "lowerLetter") and 1 <= number <= 26 * 26:
        # Word continues A ... Z, AA, BB, ... rather than Excel column labels.
        repeats, index = divmod(number - 1, 26)
        return chr(ord("A" if fmt == "upperLetter" else "a") + index) * (repeats + 1)
    if fmt in ("upperRoman", "lowerRoman") and 1 <= number <= 3999:
        result = ""
        for unit, letters in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"),
                              (100, "C"), (90, "XC"), (50, "L"), (40, "XL"),
                              (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
            repeats, number = divmod(number, unit)
            result += letters * repeats
        return result if fmt == "upperRoman" else result.lower()
    raise ValueError


class Paragraphs:
    """Resolve paragraph formatting once and keep separate counters per story."""

    def __init__(self, styles, defaults, numbering, lang):
        self.styles = styles
        self.default = next((key for key in defaults if styles[key].get(W + "type") == "paragraph"), None)
        self.unknown = "〔목록 · 번호 미확인〕" if lang == "ko" else "[List · numbering unclear]"
        self.instances = {}
        self.definitions = {}
        self.counters = {}
        if numbering is not None:
            if numbering.tag != W + "numbering":
                raise unsupported()
            for tag, key, target in (("num", "numId", self.instances),
                                     ("abstractNum", "abstractNumId", self.definitions)):
                for item in numbering.findall(W + tag):
                    ident = item.attrib[W + key]
                    if ident in target:
                        raise unsupported()
                    target[ident] = item
        self.resolved = {}

    def _resolve(self, ident):
        if ident not in self.resolved:
            instance = self.instances[ident]
            definition = self.definitions[_value(instance, "abstractNumId")]
            # A numbering style can delegate the level definitions to another list.
            seen = set()
            while (link := _value(definition, "numStyleLink")) is not None:
                if link in seen:
                    raise ValueError
                seen.add(link)
                ref = self.styles[link].find(W + "pPr/" + W + "numPr")
                linked = self.instances[_value(ref, "numId")]
                if linked.find(W + "lvlOverride") is not None:
                    raise ValueError
                definition = self.definitions[_value(linked, "abstractNumId")]
            levels = _levels(definition, "lvl")
            starts = {}
            for index, override in _levels(instance, "lvlOverride").items():
                level = override.find(W + "lvl")
                if level is not None:
                    if _integer(level.get(W + "ilvl"), 8) != index:
                        raise ValueError
                    levels[index] = level
                start = _value(override, "startOverride")
                if start is not None:
                    starts[index] = _integer(start, 2147483647)
            self.resolved[ident] = levels, starts
        return self.resolved[ident]

    def _label(self, ident, direct, chain):
        levels, starts = self._resolve(ident)
        # Paragraph styles can select a nonzero level through lvl/pStyle.
        index = _value(direct, "ilvl")
        if index is None:
            for style in chain:
                linked = [i for i, level in levels.items() if _value(level, "pStyle") == style]
                if len(linked) > 1:
                    raise ValueError
                if linked:
                    index = str(linked[0])
                    break
        index = _integer(index if index is not None else "0", 8)
        level = levels[index]
        numbers = self.counters.setdefault(ident, {})
        for child in list(numbers):
            if child > index:
                restart = _integer(_value(levels[child], "lvlRestart", str(child)), 9)
                if index < restart <= child:
                    del numbers[child]

        def initial(i):
            if i in starts:
                return starts[i]
            return _integer(_value(levels[i], "start", "0"), 2147483647)

        numbers[index] = numbers[index] + 1 if index in numbers else initial(index)
        fmt = _value(level, "numFmt", "decimal")
        template = _value(level, "lvlText", "")
        if fmt == "none":
            return ""
        if fmt == "bullet":
            label = template if template in ("•", "◦", "▪", "‣", "–", "-") else "•"
        else:
            # Do not emit arbitrary metadata or guess custom formats as decimal.
            if not re.fullmatch(r"(?:%[1-9]|[ ()\[\].,:/·\-제장조절항호]){1,32}", template) or "%" not in template:
                raise ValueError
            legal = level.find(W + "isLgl")
            decimal = legal is not None and on(legal.get(W + "val", "1"))

            def token(match):
                i = int(match[1]) - 1
                if i > index:
                    raise ValueError
                value = numbers[i] if i in numbers else initial(i)
                return _numeral(value, "decimal" if decimal else _value(levels[i], "numFmt", "decimal"))

            label = re.sub(r"%([1-9])", token, template)
        suffix = {"nothing": "", "space": " ", "tab": "\t"}[_value(level, "suff", "tab")]
        return "  " * index + label + suffix

    def format(self, props, text):
        chain = []
        style = _value(props, "pStyle", self.default)
        outline = _value(props, "outlineLvl")
        direct = props.find(W + "numPr") if props is not None else None
        ident = _value(direct, "numId")
        heading = None
        while style:
            if style in chain or style not in self.styles:
                raise unsupported()
            chain.append(style)
            node = self.styles[style]
            parent = node.find(W + "pPr")
            if parent is not None:
                if ident is None:
                    ident = _value(parent.find(W + "numPr"), "numId")
                if outline is None:
                    outline = _value(parent, "outlineLvl")
            if heading is None:
                name = _value(node, "name", style)
                match = re.fullmatch(r"(?:heading|제목) ?([1-9])", name, re.I)
                if match or name.casefold() in ("title", "제목"):
                    heading = int(match[1]) if match else 1
            style = _value(node, "basedOn")
        if outline is not None:
            heading = int(outline) + 1 if re.fullmatch("[0-8]", outline) else None
        label = ""
        if ident not in (None, "0"):
            try:
                label = self._label(ident, direct, chain)
            except (KeyError, ValueError):
                label = self.unknown + " "
        elif ident is None and direct is not None:
            label = self.unknown + " "
        # Manually typed bullets can use paragraph geometry alone. Indent
        # only integral hanging widths (allow twip rounding), never number
        # the paragraph or change an existing leading space.
        if not label and props is not None and re.match(r"[•⚬◦▪‣–-]\s", text):
            indent = props.find(W + "ind")
            if indent is not None:
                left = indent.get(W + "start", indent.get(W + "left", ""))
                hanging = indent.get(W + "hanging", "")
                if re.fullmatch("[0-9]{1,6}", left) and re.fullmatch("[1-9][0-9]{0,5}", hanging):
                    unit = int(hanging)
                    depth = (int(left) + unit // 2) // unit - 1
                    if 0 < depth <= 8 and abs(int(left) - unit * (depth + 1)) <= depth:
                        label = "  " * depth
        prefix = "#" * heading + " " if heading else ""
        return prefix + label + text if text else ""


def _cell(text):
    # Keep each grid row on one line. A backslash distinguishes a literal
    # pipe or return arrow from a cell boundary or a break inside a cell.
    return (text.replace("\\", "\\\\").replace("|", "\\|").replace("↵", "\\↵")
            .replace("\r\n", "\n").replace("\r", "\n").replace("\n", "↵"))


def _merge(props, name):
    mark = props.find(W + name) if props is not None else None
    return mark.get(W + "val", "continue") if mark is not None else None


def table(node, read, counts, lang):
    """Keep row coordinates explicit. When the grid conflicts, show only the reading order."""
    ko = lang == "ko"
    skipped = "〔셀 없음〕" if ko else "[No cell]"
    left = "〔왼쪽과 병합〕" if ko else "[Merged left]"
    above = "〔위와 병합〕" if ko else "[Merged above]"
    unclear = "〔표 · 열 구분 미확인〕" if ko else "[Table · column boundaries unclear]"
    grid = node.find(W + "tblGrid")
    width = len(grid.findall(W + "gridCol")) if grid is not None else None
    rows, plain = [], []
    vertical = set()
    valid = True
    for row in node:
        if row.tag != W + "tr":
            extra = read(row)
            if extra:
                valid = False
                plain.append(extra)
            continue
        props = row.find(W + "trPr")
        cells, visible = [], []
        continuing = set()
        horizontal = False
        try:
            cells = [skipped] * _integer(_value(props, "gridBefore", "0"), 63)
            after = _integer(_value(props, "gridAfter", "0"), 63)
        except ValueError:
            valid = False
            after = 0
        for item in row:
            if item.tag != W + "tc":
                extra = read(item)
                if extra:
                    valid = False
                    visible.append(extra)
                continue
            props = item.find(W + "tcPr")
            h, v = _merge(props, "hMerge"), _merge(props, "vMerge")
            if h is not None and v is not None:
                valid = False
            if h not in (None, "restart", "continue") or v not in (None, "restart", "continue"):
                valid = False
            try:
                span = _integer(_value(props, "gridSpan", "1"), 63)
                if span == 0:
                    raise ValueError
            except ValueError:
                valid = False
                span = 1
            if (item.find(W + "tbl") is not None or len(cells) + span > 63
                    or (h == "continue" and not horizontal)):
                valid = False
            horizontal = h in ("restart", "continue")
            position = (len(cells), span)
            if v == "continue" and position not in vertical:
                valid = False
            if v is not None:
                continuing.add(position)
            if h == "continue" or v == "continue":
                # Covered text may be invisible in Word, even when XML has text.
                if any(t.text for t in item.iter(W + "t")):
                    counts["merged_covered"] += 1
                text = above if v == "continue" else left
            else:
                text = read(item)
                visible.append(text)
            # Stop expanding invalid grids, but finish the safe reading once.
            if valid:
                cells.append(_cell(text))
                cells.extend([left] * (span - 1))
        vertical = continuing
        cells.extend([skipped] * after)
        if width is None:
            width = len(cells)
        if not width or len(cells) != width or width > 63:
            valid = False
        plain.extend(text for text in visible if text)
        if valid:
            rows.append("| " + " | ".join(cells) + " |")
    if not valid or not rows:
        return "\n".join([unclear, *plain])
    return "\n".join(rows)
