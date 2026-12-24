"""Follow presentation order, excluding hidden slides, notes and off-slide shapes."""
from .copy_names import validate_text
from .copy_ooxml import A, P, R, RT, on, unsupported


def paragraphs(body):
    result = []
    if body is not None:
        for paragraph in body.findall(A+"p"):
            pieces = []
            for child in paragraph:
                if child.tag == A+"r":
                    pieces.append(child.findtext(A+"t",""))
                elif child.tag == A+"br":
                    pieces.append("\n")
                elif child.tag == A+"fld":
                    pieces.append(child.findtext(A+"t",""))
            result.append("".join(pieces))
    return "\n".join(result)


def placeholder(shape):
    return shape.find("./"+P+"nvSpPr/"+P+"nvPr/"+P+"ph")


def frame_of(shape):
    return shape.find(P+"xfrm") if shape.tag == P+"graphicFrame" else shape.find("./"+P+"spPr/"+A+"xfrm")


def inherited_frame(k,path,shape,cache):
    ph = placeholder(shape)
    for relation in ("slideLayout","slideMaster"):
        if ph is None:
            break
        targets = [dest for typ,dest in k.rels(path).values() if typ == RT+relation]
        if len(targets) != 1:
            break
        path, = targets
        if path not in cache:
            cache[path] = k.xml(path)
        candidates = cache[path].findall("./"+P+"cSld/"+P+"spTree/"+P+"sp")
        def matches(node):
            if node is None:
                return False
            if relation == "slideLayout":
                return node.get("idx","0")==ph.get("idx","0")
            def master_type(p):
                t = p.get("type","obj")
                return {"ctrTitle":"title","subTitle":"body","obj":"body"}.get(t,t)
            return master_type(node) == master_type(ph)
        found = [candidate for candidate in candidates if matches(placeholder(candidate))]
        if len(found) != 1:
            break
        frame = frame_of(found[0])
        if frame is not None:
            return frame
        ph = placeholder(found[0])
    return None


def box(frame):
    if frame is None:
        return None
    origin,extent=frame.find(A+"off"),frame.find(A+"ext")
    if origin is None or extent is None:
        return None
    return tuple(int(node.attrib[attr]) for node,attr in
                 ((origin,"x"),(origin,"y"),(extent,"cx"),(extent,"cy")))


def slide_layers(k, path, slide, cache):
    """Return active drawing layers in paint order, with the slide last."""
    layers = [slide]
    parent = slide
    for relation, tag in (("slideLayout", "sldLayout"), ("slideMaster", "sldMaster")):
        if parent.get("showMasterSp") in ("0", "false"):
            break
        targets = [dest for typ, dest in k.rels(path).values() if typ == RT+relation]
        if not targets:
            break
        if len(targets) != 1:
            raise unsupported()
        path, = targets
        if path not in cache:
            cache[path] = k.xml(path)
        parent = cache[path]
        if parent.tag != P+tag:
            raise unsupported()
        layers.append(parent)
    return reversed(layers)


def extract(k, lang, ask=None):
    size = k.main.find(P+"sldSz")
    if size is None: raise unsupported()
    width,height = int(size.attrib["cx"]),int(size.attrib["cy"])
    if min(width,height)<=0: raise unsupported()
    order = k.main.findall("./"+P+"sldIdLst/"+P+"sldId")
    if not order: raise unsupported()
    pages = []
    lines_so_far = 0
    cache = {}
    for index, item in enumerate(order,1):
        path = k.target(k.start,item.attrib[R+"id"],"slide")
        slide = k.xml(path)
        if slide.tag != P+"sld": raise unsupported()
        if slide.get("show") in ("false","0"):
            k.counts["hidden_slide"] += 1
            continue
        k.rels(path)
        rects, texts = [], []
        drawn_text = {}
        previous_omissions = k.counts["inherited_overlap"]
        previous_slide_omissions = k.counts["slide_overlap"]
        prior_objects = k.counts["objects"]

        def mask_earlier(area=None):
            # Bounds alone cannot determine which letters remain visible.
            for slot, (bounds, background) in list(drawn_text.items()):
                if area is not None and bounds is not None:
                    left, top, right, bottom = bounds
                    if area[0] >= right or left >= area[2] or area[1] >= bottom or top >= area[3]:
                        continue
                texts[slot] = ""
                del drawn_text[slot]
                k.omit("inherited_overlap" if background else "slide_overlap", f"#{index}")

        def add_text(value, bounds, background=False):
            if value.strip():
                drawn_text[len(texts)] = (bounds, background)
                texts.append(value)

        def shapes(children, transform=(1,1,0,0)):
            sx,sy,dx,dy=transform
            for shape in children:
                if shape.tag != P+"grpSp":
                    yield shape,transform
                    continue
                props=shape.find("./"+P+"nvGrpSpPr/"+P+"cNvPr")
                if props is not None and on(props.get("hidden")):
                    k.counts["hidden_shape"] += 1
                    continue
                group=shape.find("./"+P+"grpSpPr/"+A+"xfrm")
                bounds=box(group)
                if not bounds or any(group.get(flag,"0") not in ("0","false") for flag in ("rot","flipH","flipV")):
                    mask_earlier()
                    k.omit("unknown_position",f"#{index}")
                    continue
                origin,extent=group.find(A+"chOff"),group.find(A+"chExt")
                if origin is None or extent is None or min(int(extent.attrib[t]) for t in ("cx","cy"))<=0:
                    mask_earlier()
                    k.omit("unknown_position",f"#{index}")
                    continue
                x,y,w,h=bounds
                ax,ay=sx*w/int(extent.attrib["cx"]),sy*h/int(extent.attrib["cy"])
                yield from shapes(shape,(ax,ay,dx+sx*x-ax*int(origin.attrib["x"]),dy+sy*y-ay*int(origin.attrib["y"])))
        def drawings():
            for layer in slide_layers(k, path, slide, cache):
                tree = layer.find("./"+P+"cSld/"+P+"spTree")
                if tree is None:
                    raise unsupported()
                for shape, transform in shapes(tree):
                    yield shape, transform, layer is not slide

        for shape,(sx,sy,dx,dy), inherited in drawings():
            if shape.tag in (P+"nvGrpSpPr",P+"grpSpPr"): continue
            props = next(iter(shape.iter(P+"cNvPr")),None)
            if props is not None and on(props.get("hidden")):
                k.counts["hidden_shape"] += 1
                continue
            ph = placeholder(shape)
            if inherited and ph is not None:
                # Placeholder samples supply geometry and styles, not slide text.
                continue
            if props is not None and ("descr" in props.attrib or "title" in props.attrib): k.counts["alt"] += 1
            if shape.tag not in (P+"sp",P+"pic",P+"graphicFrame"):
                mask_earlier()
                k.omit("unknown_item",f"#{index}")
                continue
            frame = frame_of(shape)
            if frame is None and not inherited:
                frame = inherited_frame(k,path,shape,cache)
            bounds=box(frame)
            value = paragraphs(shape.find(P+"txBody"))
            # An empty slide placeholder with no appearance of its own draws no text.
            empty_placeholder = ph is not None and not value.strip() and not any(
                child.tag not in (A+"xfrm", A+"noFill") for child in shape.findall("./"+P+"spPr/*"))
            if bounds is None:
                if not empty_placeholder:
                    mask_earlier()
                if value and not inherited and ask is not None:
                    validate_text(value)
                    message=(f"슬라이드 {index}에서 위치를 확인할 수 없습니다. 원본과 대조한 후 이 글을 포함할까요?"
                             if lang=="ko" else f"Position unknown on slide {index}. Include this text after checking the original?")
                    if ask(message+"\n"+value+" [y/N] ").strip().lower()=="y":
                        add_text(value, None)
                        k.counts["position_included"]+=1
                        continue
                k.omit("unknown_position",f"#{index}")
                continue
            x,y,w,h=bounds
            x,y,w,h=dx+sx*x,dy+sy*y,sx*w,sy*h
            if frame.get("rot","0")!="0":
                mask_earlier()
                k.omit("rotated",f"#{index}")
                continue
            if min(w,h)<=0 or x+w<=0 or y+h<=0 or x>=width or y>=height:
                k.counts["off_slide"] += 1
                continue
            if not empty_placeholder:
                mask_earlier((x,y,x+w,y+h))
            if x<0 or y<0 or x+w>width or y+h>height:
                k.omit("partial_shape",f"#{index}")
                continue
            if any(x<r and l<x+w and y<b and t<y+h for l,t,r,b in rects): k.counts["overlap"] += 1
            rects.append((x,y,x+w,y+h))
            if shape.tag==P+"pic":
                k.counts["objects"] += 1
            elif shape.tag==P+"sp":
                add_text(value, (x,y,x+w,y+h), inherited)
            elif inherited:
                k.omit("unknown_item", f"#{index}")
            else:
                tbl=shape.find("./"+A+"graphic/"+A+"graphicData/"+A+"tbl")
                if tbl is None: k.omit("unknown_item",f"#{index}")
                else:
                    for row in tbl.findall(A+"tr"):
                        add_text(" | ".join(paragraphs(cell.find(A+"txBody")) for cell in row.findall(A+"tc")), (x,y,x+w,y+h))
        page = ("슬라이드 " if lang=="ko" else "Slide ")+str(index)+"\n"+"\n".join(t for t in texts if t)
        k.counts.section_lines[lines_so_far + 1] = ('slide', index)
        pages.append(page)
        lines_so_far += len((page + "\n").splitlines())
        omitted = k.counts["inherited_overlap"] - previous_omissions
        notes = []
        if omitted:
            if lang == "ko":
                note = (f"〔원본 슬라이드 {index} 확인 · 배경 문구 {omitted}개를 생략했습니다. "
                        "앞 도형에 가려졌는지 확인할 수 없어 화면에 보이는 글도 빠졌을 수 있습니다.〕")
            else:
                noun = "text block" if omitted == 1 else "text blocks"
                note = (f"[Check original slide {index}. Omitted {omitted} background {noun}. "
                        "Some text may be visible where shapes overlap.]")
            notes.append(note)
        if k.counts["slide_overlap"] > previous_slide_omissions:
            notes.append(f"〔원본 슬라이드 {index} 확인 · 도형이 겹친 곳의 문구를 생략했습니다. 필요한 조건이 있는지 원본에서 확인해 주세요.〕"
                         if lang == "ko" else f"[Check original slide {index}. Text from overlapping shapes was omitted. Check the original for any missing terms.]")
        if k.counts["objects"] > prior_objects:
            notes.append(f"〔원본 슬라이드 {index} 확인 · 그림 내용 제외〕" if lang == "ko" else
                         f"[Check original slide {index}. Image content omitted.]")
        if notes:
            k.counts.slide_notes[lines_so_far] = (index, " ".join(notes))
        lines_so_far += 1  # Blank separator before the next visible slide.
    return "\n\n".join(pages)+"\n"
