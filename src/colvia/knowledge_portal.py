"""Colvia-owned view and a bounded, per-invocation IPv4 loopback listener."""
from hashlib import sha256
from html import escape
from pathlib import Path
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import os
import secrets
import signal
import socket
import subprocess
import sys
import threading
from time import monotonic
from urllib.parse import parse_qs, urlencode, urlsplit

from .codec import RecordError, require

# The existing public brand icon, inlined so the installed view has no asset fetch.
ICON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" aria-hidden="true"
focusable="false"><rect width="128" height="128" rx="28.8" fill="#1F5F5B"/><g
transform="translate(23.56762742912523 22.309608501849212) scale(1.2633450011714837)"><path
fill="#F6F1E7" d="M26.006299 41.617856 C23.930017 42.581041 21.575796 42.762244 19.376572 42.128142
C17.177348 41.494041 15.280987 40.087269 14.036225 38.16653 C12.791464 36.24579 12.281994 33.940225
12.601507 31.673822 C12.92102 29.407418 14.048032 27.332561 15.775289 25.83081 C17.502546 24.329059
19.713913 23.501387 22.002728 23.499999 L22 19 L22 23.5 C22.255154 23.5 22.475097 23.544243
22.703594 23.637706 C22.967318 23.745577 23.260698 23.926866 23.592213 24.198667 C23.960927
24.500967 24.359612 24.901472 24.80561 25.418799 C25.20953 25.887317 25.619564 26.409419 26.2125
27.2 C26.290686 27.304248 26.371111 27.411833 26.477886 27.554928 C26.469258 27.543365 26.687666
27.836162 26.749259 27.918639 C26.976202 28.22253 27.144451 28.446298 27.312917 28.667474 C27.854208
29.378119 28.312522 29.947523 28.783129 30.480181 C29.3909 31.168087 29.993338 31.762495 30.633144
32.283258 C31.42571 32.928357 32.262374 33.448357 33.170791 33.827353 C34.22632 34.267726 35.342684
34.5 36.5 34.5 C37.769158 34.5 38.987695 34.247502 40.139957 33.768344 C41.126721 33.358006
42.034821 32.796344 42.901989 32.097433 C43.585348 31.546666 44.227651 30.925082 44.900333 30.189762
C45.365059 29.681761 45.709088 29.278319 46.456996 28.38083 C47.115338 27.590819 47.400866 27.25598
47.740177 26.885074 C48.128823 26.460239 48.456999 26.142648 48.745739 25.909933 C48.983606
25.718219 49.172708 25.601259 49.315738 25.541781 C49.392593 25.509822 49.439992 25.5 49.5 25.5 L56
25.5 C58.485281 25.5 60.5 23.485281 60.5 21 C60.5 18.514719 58.485281 16.5 56 16.5 L49.5 16.5
C48.230842 16.5 47.012305 16.752498 45.860043 17.231656 C44.873279 17.641994 43.965179 18.203656
43.098011 18.902567 C42.414652 19.453334 41.772349 20.074918 41.099667 20.810238 C40.634941
21.318239 40.290912 21.721681 39.543004 22.61917 C38.884662 23.409181 38.599134 23.74402 38.259823
24.114926 C37.871177 24.539761 37.543001 24.857352 37.254261 25.090067 C37.016394 25.281781
36.827292 25.398741 36.684262 25.458219 C36.607407 25.490178 36.560008 25.5 36.5 25.5 C36.529626
25.5 36.562907 25.503447 36.594048 25.509926 C36.60715 25.512653 36.618754 25.515675 36.628342
25.518674 C36.633489 25.520284 36.636192 25.521271 36.63614 25.52125 C36.630404 25.518857 36.621689
25.514769 36.609872 25.50862 C36.591965 25.499302 36.570897 25.487266 36.546676 25.472213 C36.481309
25.431586 36.40369 25.375724 36.31452 25.303145 C35.857214 24.930927 35.299124 24.299251 34.47255
23.214065 C34.324679 23.019929 34.171704 22.816476 33.960354 22.533465 C33.900509 22.453328
33.683776 22.162777 33.691062 22.172541 C33.580278 22.024073 33.49586 21.911147 33.4125 21.8
C32.707166 20.859554 32.188179 20.198723 31.622124 19.542138 C30.860816 18.659075 30.106773
17.901588 29.298412 17.238833 C28.30622 16.425359 27.25414 15.775244 26.110859 15.307607 C24.81296
14.776727 23.437294 14.5 22 14.5 C21.999091 14.5 21.998182 14.5 21.997272 14.500001 C17.540108
14.502703 13.23376 16.114486 9.870154 19.038948 C6.506549 21.96341 4.311841 26.003922 3.689632
30.417444 C3.067423 34.830967 4.059548 39.320751 6.483557 43.061139 C8.907566 46.801527 12.600479
49.541029 16.883179 50.775858 C21.165879 52.010688 25.750414 51.657819 29.793701 49.782144
C32.048207 48.736282 33.028006 46.060805 31.982144 43.806299 C30.936282 41.551793 28.260805
40.571994 26.006299 41.617856 Z"/></g></svg>"""

STYLE = """:root {
    color-scheme: light dark;
    --bg: #eef2f1;
    --surface: #fff;
    --ink: #182e2c;
    --dim: #49605e;
    --line: #d7e0df;
    --control: #748c88;
    --accent: #1f5f5b;
    --on: #fff;
    --soft: #e8f4f0;
    --faint: #f6f8f8;
    --pending: #805115;
    --warning: #fff4de;
    --focus: #176bc2;
    color: var(--ink);
    background: var(--bg);
    font: 400 1rem/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", "Apple SD Gothic Neo", "Malgun Gothic", system-ui, sans-serif;
}
@media (prefers-color-scheme: dark) {
    :root {
        --bg: #101b1c; --surface: #192727; --ink: #edf6f4; --dim: #b4c9c6;
        --line: #395050; --control: #819a98; --accent: #8cc6bc; --on: #112a28;
        --soft: #243e39; --faint: #223232; --pending: #ffd592; --warning: #433320; --focus: #93c8ff;
    }
}
* { box-sizing: border-box; }
body { margin: 0; overflow-wrap: anywhere; word-break: keep-all; }
main {
    width: min(58rem, calc(100% - 2rem));
    margin: clamp(1rem, 4vw, 2.5rem) auto;
    padding: clamp(1.25rem, 4vw, 1.5rem);
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 1rem;
}
h1, h2, h3, p { margin: 0; min-width: 0; }
h1 { font-size: 1.65rem; line-height: 1.35; }
h2 { font-size: 1.18rem; line-height: 1.4; }
h3 { font-size: 1rem; }
header, .search, .sources, .scope-items, .scope-actions, .brand {
    display: flex; flex-wrap: wrap; align-items: center; gap: .625rem;
}
header { justify-content: space-between; align-items: flex-start; padding-bottom: 1rem; border-bottom: 1px solid var(--line); }
header > div { flex: 1 1 14rem; min-width: 0; }
.brand { margin-bottom: .5rem; color: var(--dim); font-size: .875rem; font-weight: 650; }
.brand svg { flex: none; width: 1.5rem; height: 1.5rem; }
.lead { margin-top: .45rem; color: var(--dim); }
label { display: block; margin: .75rem 0 .3rem; font-weight: 650; }
input[type="search"], input:not([type]), select {
    min-width: 0; max-width: 100%; min-height: 2.5rem; font: inherit; color: inherit;
    background: var(--surface); padding: .45rem .7rem; border: 1px solid var(--control); border-radius: .5rem;
}
input[type="search"] { flex: 1 1 12rem; }
input::placeholder { color: var(--dim); opacity: 1; }
input[type="checkbox"] { width: 1.2rem; height: 1.2rem; flex: none; accent-color: var(--accent); margin: 0; }
a { color: var(--accent); text-underline-offset: .17em; }
button, .button, .scope-items a {
    display: inline-block; min-height: 2.35rem; max-width: 100%;
    padding: .4rem .75rem; border: 1px solid var(--control); border-radius: .5rem; background: var(--surface);
    color: var(--accent); font: inherit; font-size: .875rem; font-weight: 650; text-decoration: none;
}
button { cursor: pointer; }
button:hover, .button:hover, .scope-items a:hover { border-color: var(--accent); background: var(--faint); }
button.primary, button.primary:hover { background: var(--accent); border-color: var(--accent); color: var(--on); }
:focus-visible { outline: 3px solid var(--focus); outline-offset: 3px; }
.skip { position: absolute; inset-inline-start: .75rem; top: .75rem; z-index: 1; transform: translateY(-250%); }
.skip:focus { transform: none; }
.count, .secondary, small, .context { color: var(--dim); }
.count, .secondary { margin: .65rem 0; font-size: .875rem; }
.scope-items { margin: 1rem 0; }
.scope-items strong { flex-basis: 100%; font-size: .875rem; }
.scope-items [aria-current="true"] { border-color: var(--accent); background: var(--soft); color: var(--accent); }
.scope-items .manage { margin-inline-start: auto; }
.scope-panel, article { margin-top: 1rem; padding: 1rem; border: 1px solid var(--line); border-radius: .75rem; }
.scope-panel > p, .state-note > p { margin-top: .4rem; }
.status-panel, .state-note {
    margin-top: .75rem; padding: .65rem .8rem; border-radius: .5rem; background: var(--warning); color: var(--pending);
}
.status-panel a, .state-note a { color: inherit; }
.status-panel ul, .state-note ul { margin-bottom: 0; }
.tag { display: inline-block; margin: 0 0 .4rem; padding: .17rem .55rem; border-radius: .4rem;
       background: var(--soft); color: var(--accent); font-size: .8125rem; font-weight: 650; }
.tag.pending { color: var(--pending); background: var(--warning); }
ol, .scope-list { list-style: none; padding: 0; margin: .5rem 0; }
ul { padding-inline-start: 1.4rem; }
ol > li { border-top: 1px solid var(--line); padding: .65rem 0; }
li p { margin: .2rem 0 .4rem; white-space: pre-line; }
li[data-role="open"] h3 { color: var(--pending); }
details { margin: .65rem 0 .25rem; min-width: 0; }
summary { min-height: 1.5rem; cursor: pointer; color: var(--accent); font-weight: 650; }
.sources a { font-size: .875rem; }
.sources > details { flex: 1 1 100%; }
.next-work { background: var(--faint); padding: .6rem .75rem; border-radius: .5rem; }
.next-work ul { margin: .45rem 0 .1rem; }
mark { background: var(--warning); color: var(--ink); border-bottom: 2px solid var(--pending); }
pre {
    white-space: pre-wrap; overflow-wrap: anywhere; word-break: normal; min-width: 0;
    margin: .7rem 0; padding: .75rem; background: var(--faint); border: 1px solid var(--line);
    border-radius: .5rem; font: .875rem/1.65 ui-monospace, "Apple SD Gothic Neo", "Malgun Gothic", monospace;
}
.scope-option { display: flex; align-items: flex-start; gap: .625rem; font-weight: 400; }
.scope-option span, .scope-actions form { min-width: 0; }
.scope-list > li { padding: .55rem 0; border-bottom: 1px solid var(--line); }
.scope-actions { margin-top: .5rem; }
.scope-actions form { margin: 0; }
#passage, article, #scope-exclusions { scroll-margin-top: 1.25rem; }
@media (max-width: 32rem) {
    main { width: calc(100% - 1rem); padding: 1.25rem; margin: .5rem auto; }
    header { flex-direction: column; }
    header > div { flex-basis: auto; }
    .scope-items .manage { margin-inline-start: 0; }
}
@media (max-width: 25rem) {
    .search > * { flex-basis: 100%; }
}
"""


def link_to(path, parameters):
    return escape(path + "?" + urlencode(parameters), quote=True)


def shell(body):
    return ('<!doctype html><html lang="ko"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>Colvia 프로젝트 지식</title><link rel="stylesheet" href="/style.css"></head>'
            '<body><a class="skip button" href="#content">본문으로 이동</a>'
            f'<main id="content" tabindex="-1">{body}</main></body></html>')


def brand(label="프로젝트 지식"):
    return '<p class="brand">' + ICON + '<span>Colvia · ' + label + '</span></p>'


def search_url(query="", **state):
    if query:
        state["q"] = query
    return link_to("/",state) if state else "/"


def scope_url(query="", *, exclusions=False):
    url = link_to("/scope",{"q":query}) if query else "/scope"
    return url + ("#scope-exclusions" if exclusions else "")


def search_guidance(result, *, scope_manager, selected_scope):
    reasons = set(result.get("incomplete", ()))
    if result.get("accepted_partial"):
        reasons.add("work-history-partial")
    manage = f'<a href="{scope_url(result["query"])}">검색 범위 관리</a>' if scope_manager else "등록 범위"
    if reasons:
        notes = []
        if "document-list-limit" in reasons:
            next_step = (f'<a href="{scope_url(result["query"],exclusions=True)}">하위 폴더 제외</a>에서 필요 없는 폴더를 빼고 다시 검색해 보세요.'
                         if scope_manager else "등록 범위에서 필요한 폴더만 선택해 다시 검색하세요.")
            notes.append("문서 목록을 모두 확인하지 못했습니다. " + next_step)
        if "document-scan-limit" in reasons:
            notes.append("본문을 한 번에 읽는 한도에 도달했습니다. 검색창 위에서 관련 출처를 하나 골라 다시 검색하세요."
                         if scope_manager else
                         "본문을 한 번에 읽는 한도에 도달했습니다. 검색할 문서 범위를 좁혀 다시 검색하세요.")
        if reasons & {"document-folder-unavailable", "document-unavailable"}:
            notes.append(f"일부 문서나 폴더를 열 수 없습니다. {manage}에서 파일 위치와 접근 권한을 확인하세요.")
        if any(reason.startswith(("work-", "accepted-")) for reason in reasons):
            notes.append("일부 Work 기록이나 수락판을 확인하지 못했습니다. 해당 Work의 상세와 수락 이력을 확인하세요.")
        if not notes:
            notes.append(f"{manage}에서 출처를 확인한 뒤 다시 검색하세요.")
        return ('<section class="status-panel" role="status"><h2>일부 자료만 검색했습니다</h2><ul>' +
                "".join("<li>" + note + "</li>" for note in notes) + "</ul></section>")
    if result["query"] and not result["results"]:
        heading = "이 검색 범위에 일치하는 결과가 없습니다" if selected_scope else "일치하는 결과가 없습니다"
        retry = ""
        if selected_scope:
            url = link_to("/", {"q":result["query"]})
            retry = f' <a href="{url}">이 검색어로 전체에서 다시 검색</a>할 수 있습니다.'
        return (f'<section class="scope-panel"><h2>{heading}</h2><p>문서에 적힌 짧은 구절이나 결정의 핵심어로 '
                f'다시 검색해 보세요.{retry} {manage}에서 포함한 출처를 확인할 수 있습니다.</p></section>')
    return ""


def result_anchor(hit):
    identity = (hit["match"] + ":" + hit["id"]).encode("utf-8")
    return "result-" + sha256(identity).hexdigest()[:24]


def page(result, project_name, *, scope_rows=(), scope_manager=False, selected_scope="", back_anchor=None):
    from .knowledge_scope_view import scope_strip

    query = escape(result["query"], quote=True)
    selection = {"q": result["query"]}
    if selected_scope:
        selection["scope"] = selected_scope
    if result.get("page", 1) > 1:
        selection["page"] = result["page"]
    if result.get("accepted_cursor"):
        selection["accepted_after"] = result["accepted_cursor"]
    content = [
        '<header><div>' + brand() + '<h1>Colvia 프로젝트 지식</h1>'
        '<p class="lead">연결된 프로젝트 · ' + escape(project_name) + '</p></div>',
        '<form method="post" action="/stop"><button>포털 종료</button></form></header>',
        scope_strip(scope_rows,selected_scope,result["query"],manage=scope_manager),
        '<p class="lead">선택한 문서의 본문과 프로젝트 Work·수락판에서 근거를 찾을 수 있습니다.</p>',
        '<form action="/">' + (f'<input type="hidden" name="scope" value="{escape(selected_scope,quote=True)}">' if selected_scope else '')
        + '<label for="query">검색</label><div class="search">',
        f'<input id="query" type="search" name="q" value="{query}" maxlength="160" required '
        + ('autofocus ' if not query and not back_anchor else '') + 'placeholder="문서 내용이나 결정 이유를 검색하세요">',
        '<button class="primary">검색</button></div></form>',
    ]
    if query:
        count_label = "현재 확인한 결과" if result.get("incomplete") or result.get("accepted_partial") else "검색 결과"
        content.append(f'<p class="count">{count_label} {len(result["results"])}건</p>')
    content.append(search_guidance(result,scope_manager=scope_manager,selected_scope=selected_scope))
    if scope_manager and not result["registered"] and not selected_scope and not result.get("incomplete"):
        content.append('<section><h2>검색할 문서를 고르세요</h2>'
                       f'<p><a href="{scope_url(result["query"])}">검색 범위 관리에서 폴더와 문서 선택</a></p></section>')
    elif not result["registered"] and not result.get("incomplete") and not selected_scope:
        launcher = ".\\colvia.cmd" if sys.platform == "win32" else "./colvia"
        content.append('<section><h2>검색할 문서를 고르세요</h2>'
                       '<p>이 프로젝트에 등록된 문서가 없습니다. 프로젝트 폴더에서 터미널을 열고 '
                       '검색할 폴더를 지정해 포함·제외 범위를 확인하세요.</p>'
                       f'<pre><code>{launcher} knowledge select --folder docs</code></pre>'
                       '<p><code>docs</code>는 예시 폴더입니다. 표시된 확인값으로 등록한 뒤 여기서 검색하세요. '
                       '로컬 검색 등록에 채팅 발췌 허용은 필요 없습니다.</p></section>')
    for note in result.get("notices", []):
        content.append('<p class="secondary">' + escape(note) + "</p>")
    if back_anchor and not any(result_anchor(hit)==back_anchor for hit in result["results"]):
        content.append('<p class="state-note" role="status">이전에 보던 결과가 현재 페이지에 없습니다. 남아 있는 결과를 보거나 다시 검색하세요.</p>')
    for hit in result["results"]:
        anchor = result_anchor(hit)
        selected = dict(selection, back=anchor)
        content.append(f'<article id="{anchor}" tabindex="-1">')
        if hit.get("work",{}).get("state") == "verified":
            content.append('<span class="tag">수락판 확인됨</span>')
        elif hit.get("document_links") or hit.get("work_links"):
            content.append('<span class="tag">문서에 기록된 연결</span>')
        content.append("<h2>" + escape(hit["title"]) + "</h2>")
        if hit["match"] == "keyword":
            label = "검색어 일치 · 문서에 연결 기록 있음" if hit.get("document_links") else "검색어 일치 · 주제 연결 미확인"
            content.append('<p class="secondary">' + label + '</p>')
        content.append("<ol>")
        for row in hit["rows"]:
            content.append(f'<li data-role="{row["role"]}"><h3>' + escape(row["label"]) +
                           "</h3><p>" + escape(row["text"]) + '</p><div class="sources">')
            for index, source in enumerate(row["sources"]):
                if index == 1 and row.get("match_count"):
                    content.append(f'<details><summary>같은 문서의 다른 위치 · {row["match_count"]-1}건</summary>')
                href = link_to("/source", dict(selected, id=source["id"]))
                if "line" in source:
                    href += "#passage"
                    where = f'{source["line"]}행'
                    if source.get("heading"):
                        where += " · " + escape(source["heading"])
                    match = source.get("context",{})
                    content.append(f'<p><a href="{href}">원문 {where} 열기</a></p>')
                    if match:
                        content.append('<details><summary>앞뒤 문맥</summary><pre>' + escape(match["before"]) +
                                       '\n<mark>' + escape(source["excerpt"]) + '</mark>\n' +
                                       escape(match["after"]) + '</pre></details>')
                else:
                    content.append(f'<a href="{href}">' + escape(source["title"]) + "</a>")
            if row.get("match_count") and len(row["sources"]) > 1:
                if row["match_count"] > len(row["sources"]):
                    content.append('<p class="secondary">표시 상한에 도달했습니다. 검색어 범위를 좁혀 주세요.</p>')
                content.append("</details>")
            content.append("</div></li>")
        content.append("</ol>")
        related = hit.get("related", [])
        if related:
            content.append('<details><summary>관련 기록 · 명시적 연결 '
                           + str(len(related)) + '건</summary><div class="sources">')
            for source in related:
                href = link_to("/source", dict(selected, id=source["id"]))
                content.append(f'<a href="{href}">' + escape(source["title"]) + "</a>")
            content.append("</div></details>")
        metadata = hit.get("metadata",{})
        if metadata:
            details = [metadata[key] for key in ("date","version") if key in metadata]
            if "written_state" in metadata:
                details.append("문서 표기 · " + metadata["written_state"])
            content.append('<p class="secondary">' + escape(" · ".join(details)) + "</p>")
        for collection, title in (("document_links","문서에 적힌 연결"),("mentions","문서 이름 언급 · 적용 확인 필요")):
            if links := hit.get(collection):
                content.append("<details><summary>" + title + "</summary><ul>")
                for link in links:
                    href = link_to("/source",dict(selected,id=link["id"]))
                    label = {"supersedes":"대체 대상 · ","superseded-by":"대체한 문서 · ",
                             "replacement-conflict":"대체 기록 충돌 · 확인 필요 · ",
                             "reference":"참조 · "}.get(link["kind"],"")
                    content.append(f'<li><a href="{href}">' + escape(label + link["label"]) + "</a></li>")
                content.append("</ul></details>")
        if declared := hit.get("work_links"):
            label = "문서에 적힌 Work와 수락 이력"
            if any(item["state"] != "verified" for item in declared):
                label += " · 수락판 확인 필요"
            content.append("<details><summary>" + label + "</summary><ul>")
            for item in declared:
                title = escape(item["title"]) + f' · 문서 {item["line"]}행'
                if item["state"] == "verified":
                    href = link_to("/source",dict(selected,id=item["source"]))
                    title += f' · <a href="{href}">수락 {item["accepted"]["revision"]}판 열기</a>'
                elif item["state"] == "conflict":
                    title += f' · 문서 {item["revision"]}판 · 수락 기록 {item["accepted"]["revision"]}판 · 적용 확인 필요'
                else:
                    title += " · " + escape(item.get("reason","적용 확인 필요")) + " · Work 상세에서 수락 이력을 확인하세요."
                content.append("<li>" + title + "</li>")
            content.append("</ul></details>")
        work = hit["work"]
        if work["state"] == "verified" and hit["match"] != "accepted-work":
            if source := work["source"]:
                href = link_to("/source", dict(selected, id=source["id"]))
                content.append(f'<a href="{href}">' + escape(source["title"]) + "</a>")
        elif work["state"] == "unlinked" and not declared:
            content.append('<p class="state-note">Work 적용 미확인 · 문서에 연결된 수락판 없음. 적용 여부는 관련 Work의 수락 이력에서 확인하세요.</p>')
        elif work["state"] in ("unverified", "conflict"):
            detail = f'{work["id"]} · {work["reason"]}'
            if work["state"] == "conflict":
                detail += (f' · 문서 연결 기록 {work["linked_revision"]}판'
                           f' · Work 수락 이력 {work["revision"]}판 · 결정 {work["decision"]}')
            content.append('<p class="secondary">' + escape(detail) + "</p>")
        if hit.get("work_state"):
            state = {"completed":"수락","acceptance":"수락","approved":"승인","approval":"승인",
                     "plan":"계획","planned":"계획","review":"검토","submission":"제출","active":"진행",
                     "revision":"수정 요청"}.get(hit["work_state"],"확인 필요")
            content.append('<p class="secondary">현재 Work 상태 · ' + state + "</p>")
        if next_work := hit.get("next_work"):
            content.append("<details class=\"next-work\" open><summary>기록으로 연결된 다음 Work</summary><ul>")
            for item in next_work:
                status = {"accepted":"선행 수락 확인","waiting":"선행 수락 대기",
                          "recorded":"기록된 후속 선택"}.get(item["status"],"관계 확인 필요")
                content.append("<li>" + escape(item["title"]) + " · " + status + " · " +
                               escape(item["next_action"]) + "</li>")
            content.append("</ul></details>")
        elif hit.get("work_state"):
            note = "다음 Work의 기록 범위를 확인해 주세요." if hit.get("next_partial") else "검색에서 확인된 다음 Work 연결 없음"
            content.append('<p class="secondary">' + note + '</p>')
        if work["state"] == "verified" and not work["source"]:
            content.append('<p class="secondary">수락 본문은 Work 조회에서 확인해 주세요.</p>')
        content.append("</article>")
    if result.get("next_page"):
        href = link_to("/", dict(selection, page=result["next_page"]))
        content.append(f'<p><a href="{href}">다음 문서 결과</a></p>')
    if result.get("page", 1) > 1:
        href = link_to("/", dict(selection, page=result["page"] - 1))
        content.append(f'<p><a href="{href}">이전 문서 결과</a></p>')
    if result.get("accepted_next"):
        href = link_to("/", dict(selection, accepted_after=result["accepted_next"]))
        content.append(f'<p><a href="{href}">다음 수락 이력</a></p>')
    return shell("".join(content))


def source_page(source, query, document_page=1, accepted_cursor=None, anchor=None, selected_scope=""):
    selection = {"q": query, "page": document_page}
    if selected_scope:
        selection["scope"] = selected_scope
    if accepted_cursor is not None:
        selection["accepted_after"] = accepted_cursor
    if anchor:
        selection["back"] = anchor
    back = link_to("/", selection) + ("#" + anchor if anchor else "")
    label = "검증된 수락판" if source.get("accepted_body") and "excerpt" in source else "원문"
    lines = [f'<header><div>{brand(label)}<h1>{escape(source["title"])}</h1></div>'
             f'<a class="button" href="{back}">검색 결과로 돌아가기</a></header>']
    if "excerpt" not in source:
        messages = {
            "knowledge-passage-changed": "검색 뒤 문서 내용이 바뀌었습니다. 돌아가서 새 문장을 다시 검색하세요.",
            "knowledge-work-selection-changed": "이 수락판을 확인할 수 없습니다. Work 상세에서 판 번호와 수락 기록을 다시 대조하세요.",
            "knowledge-protected-path": "이 자료는 포털에서 열 수 없습니다. 검색 결과로 돌아가 확인할 수 있는 근거를 선택하세요.",
            "knowledge-document-unavailable": "이 문서에 접근할 수 없습니다. 파일 위치와 권한을 확인한 뒤 다시 검색하세요.",
            "knowledge-document-replaced": "같은 위치에서 파일이 교체됐습니다. 검색 범위 관리에서 새 파일을 확인하세요.",
        }
        message = messages.get(source.get("status"),
                               "원문을 열 수 없습니다. 돌아가서 문서 연결 또는 Work의 수락 이력을 확인하세요.")
        lines.append('<p class="state-note" role="status">' + message + "</p>")
    else:
        lines.append('<p class="secondary">' + escape(Path(source["path"]).name) + f' · {source["start"]}행부터</p>')
        if source.get("heading"):
            lines.append('<p class="secondary">절 · ' + escape(source["heading"]) + "</p>")
        if source["status"] == "edited":
            lines.append("<p>연결한 뒤 같은 파일이 갱신됐습니다.</p>")
        if source.get("current_file") == "different":
            lines.append('<p class="state-note">현재 작업 파일의 본문은 이 수락판과 다릅니다. 수락 당시의 판단은 아래 본문에서 확인하세요.</p>')
        if "decision" in source:
            lines.append("<p>" + escape(source["decision"]) + "</p>")
        work = source.get("work")
        details = [escape(source["path"]),"SHA-256 " + escape(source["sha256"])]
        if work:
            details.extend(" · ".join((escape(work["id"]), escape(work["submission"]), escape(work["decision"]))).splitlines())
        lines.append("<details><summary>출처·판 상세</summary><p>" + "<br>".join(details) + "</p></details>")
        context = source.get("context")
        if context and (context["before"] or context["after"]):
            lines.append(f'<p class="secondary">앞뒤 문맥 포함 · {context["start"]}행부터</p>')
            before = (escape(context["before"]) + "\n") if context["before"] else ""
            after = ("\n" + escape(context["after"])) if context["after"] else ""
            lines.append('<pre><span class="context">' + before + '</span>' + ('<mark id="passage">' if source.get("location") else '<mark>') +
                         escape(source["excerpt"]) + '</mark><span class="context">' + after + "</span></pre>")
        else:
            marked = '<mark id="passage">' + escape(source["excerpt"]) + '</mark>' if source.get("location") else escape(source["excerpt"])
            lines.append("<pre>" + marked + "</pre>")
    return shell("".join(lines))


class Portal(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = False
    request_queue_size = 8

    def __init__(self, get_snapshot, name, *, idle=600, lifetime=3600, scope_manager=None, scope_hints=None):
        self.get_snapshot = get_snapshot
        self.scope_manager = scope_manager
        self.scope_hints = scope_hints
        self.scope_preview = None
        self.scope_prompted = scope_hints is not None
        self.name = name
        self.idle = idle
        self.lifetime = lifetime
        self.last = monotonic()
        self.started = self.last
        self.token = secrets.token_urlsafe(32)
        self.session = secrets.token_urlsafe(32)
        self.cookie_name = "colvia_" + secrets.token_hex(12)
        self.limit = threading.BoundedSemaphore(8)
        self.state = threading.Lock()
        self.lookup_lock = threading.Lock()
        self.done = threading.Event()
        self.reason = "idle"
        super().__init__(("127.0.0.1", 0), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = "http://" + self.host
        self.timeout = .2

    def server_bind(self):
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def process_request(self, request, address):
        if not self.limit.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except Exception:
            self.limit.release()
            raise

    def process_request_thread(self, request, address):
        def end_request():
            try:
                request.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        deadline = threading.Timer(12, end_request)
        deadline.daemon = True
        deadline.start()
        try:
            super().process_request_thread(request, address)
        finally:
            deadline.cancel()
            self.limit.release()

    def handle_error(self, request, address):
        pass

    def launch_scope(self, launch, hints):
        with self.state:
            self.scope_hints = hints
            self.token = secrets.token_urlsafe(32)
            self.last = monotonic()
        self.launch_browser(launch)

    def launch_browser(self, launch):
        try:
            launch(self.origin + "/start/" + self.token)
        except (OSError, subprocess.SubprocessError):
            raise RecordError("knowledge-default-browser-unavailable") from None

    def finish(self, reason):
        self.reason = reason
        self.done.set()

    def run(self):
        while not self.done.is_set():
            now = monotonic()
            if now - self.started >= self.lifetime:
                self.finish("lifetime")
                break
            if now - self.last >= self.idle:
                self.finish("idle")
                break
            self.handle_request()
        return self.reason


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(3)
        super().setup()

    def log_message(self, *args):
        pass

    def send_error(self, code, message=None, explain=None):
        self.respond(code, "요청을 처리할 수 없습니다.")

    def respond(self, code, content="", media="text/plain", **headers):
        data = content.encode("utf-8")
        self.send_response(code)
        for name, value in {
            "Content-Type": media + "; charset=utf-8",
            "Content-Length": str(len(data)),
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'none'; style-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Connection": "close",
            **headers,
        }.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def authorized_host(self):
        return self.headers.get_all("Host") == [self.server.host]

    def authorized_session(self):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
            return secrets.compare_digest(cookie[self.server.cookie_name].value.encode(), self.server.session.encode())
        except (CookieError, KeyError):
            return False

    def do_GET(self):
        server = self.server
        if not self.authorized_host() or len(self.path) > 4096 or self.path.startswith("//"):
            return self.respond(403)
        if self.headers.get("Sec-Fetch-Site") in {"cross-site", "same-site"}:
            return self.respond(403)
        url = urlsplit(self.path)
        if url.scheme or url.netloc or len(str(self.headers)) > 8192:
            return self.respond(403)
        with server.state:
            if (server.token and not url.query and
                    secrets.compare_digest(url.path.encode(), ("/start/" + server.token).encode())):
                server.token = None
                server.last = monotonic()
                return self.respond(303, **{
                    "Location": "/scope" if server.scope_hints is not None else "/", "Set-Cookie": f"{server.cookie_name}={server.session}; Path=/; HttpOnly; SameSite=Strict",
                })
        if not self.authorized_session():
            return self.respond(403)
        if url.path == "/style.css":
            return self.respond(200, STYLE, "text/css")
        if url.path == "/scope" and server.scope_manager is not None:
            try:
                query = parse_qs(url.query,max_num_fields=1,errors="strict").get("q",[""])[0]
                require(len(query)<=160,"knowledge-query-invalid")
            except (ValueError,RecordError):
                return self.respond(400,shell(brand() + '<h1>검색어를 다시 확인해 주세요</h1>'
                                            '<p class="state-note">검색어는 160자까지 입력할 수 있습니다.</p>'
                                            '<p class="lead"><a class="button" href="/">검색으로 돌아가기</a></p>'),"text/html")
            return self.scope_page(query=query)
        if url.path == "/stop":
            return self.respond(405)
        if url.path not in {"/", "/api/search", "/source", "/api/source"}:
            return self.respond(404)
        query = ""
        try:
            parameters = parse_qs(url.query, max_num_fields=6, keep_blank_values=True, errors="strict")
            query = parameters.get("q", [""])[0]
            selected_scope = parameters.get("scope", [""])[0]
            document_page = int(parameters.get("page", ["1"])[0])
            cursor = parameters.get("accepted_after", [None])[0]
            anchor = parameters.get("back", [None])[0]
            require(anchor is None or re.fullmatch(r"result-(?:[0-9a-f]{24}|[0-9]{1,2}-[0-9]{1,3})",anchor),"knowledge-source-not-found")
            require(len(query) <= 160, "knowledge-query-invalid")
            with server.state:
                server.last = monotonic()
            with server.lookup_lock:
                snapshot = server.get_snapshot()
                scope_rows = []
                if server.scope_manager and url.path == "/":
                    scope_rows = snapshot.scope_rows()
                    if not server.scope_prompted and not selected_scope and not query and server.scope_manager.suggest():
                        server.scope_prompted = True
                        return self.respond(303, **{"Location":"/scope"})
                if url.path.endswith("/source"):
                    value = snapshot.open(parameters.get("id", [""])[0])
                else:
                    if selected_scope:
                        snapshot.filter_scope(selected_scope)
                    value = snapshot.lookup(query, accepted_cursor=cursor, page=document_page)
            if url.path.startswith("/api/"):
                return self.respond(200, json.dumps(value, ensure_ascii=True), "application/json")
            content = (source_page(value, query, document_page, cursor, anchor, selected_scope) if url.path == "/source"
                       else page(value, server.name, scope_rows=scope_rows, scope_manager=server.scope_manager is not None,
                                 selected_scope=selected_scope,back_anchor=anchor))
            # Keep the browser's form Origin on same-origin POSTs. Bootstrap and
            # every non-HTML response still use no-referrer.
            return self.respond(200, content, "text/html", **{"Referrer-Policy": "same-origin"})
        except (OSError, RecordError) as exc:
            code = exc.code if isinstance(exc, RecordError) else "knowledge-unavailable"
            if url.path.startswith("/api/"):
                return self.respond(409, json.dumps({"error": code}), "application/json")
            back = search_url(query if len(query)<=160 else "")
            message = ("검색어가 너무 깁니다. 160자 이하의 구절로 다시 검색하세요."
                       if code=="knowledge-query-invalid" else
                       "문서나 연결이 변경됐을 수 있습니다. 다시 검색해 현재 출처를 확인하세요.")
            return self.respond(409,shell(brand() + '<h1>조회 확인이 필요합니다</h1>'
                                f'<p class="state-note">{message}</p>'
                                f'<p class="lead"><a class="button" href="{back}">검색으로 돌아가기</a></p>'),"text/html")
        except (UnicodeError, ValueError):
            return self.respond(400)
        except Exception:
            return self.respond(500, "포털 조회를 완료하지 못했습니다.")

    def scope_page(self, **state):
        from .knowledge_scope_view import manage_page
        server = self.server
        with server.state:
            server.last = monotonic()
            preferred = server.scope_hints or ()
        try:
            content = manage_page(server.scope_manager.view(preferred),**state)
            return self.respond(200,content,"text/html",**{"Referrer-Policy":"same-origin"})
        except (OSError,RecordError):
            back = search_url(state.get("query",""))
            return self.respond(409,shell(brand() + '<h1>검색 범위를 열 수 없습니다</h1>'
                                '<p class="state-note">프로젝트 연결과 파일 위치를 확인한 뒤 다시 열어 주세요.</p>'
                                f'<p class="lead"><a class="button" href="{back}">검색으로 돌아가기</a></p>'),"text/html")

    def scope_post(self):
        server = self.server
        if self.headers.get_all("Transfer-Encoding") or len(str(self.headers)) > 8192:
            return self.respond(400)
        query = ""
        try:
            lengths = self.headers.get_all("Content-Length") or []
            require(len(lengths)==1 and lengths[0].isdigit() and 0<int(lengths[0])<=8192,"knowledge-scope-invalid")
            require(self.headers.get_content_type()=="application/x-www-form-urlencoded","knowledge-scope-invalid")
            form = parse_qs(self.rfile.read(int(lengths[0])).decode("utf-8"),max_num_fields=40,errors="strict")
            queries = form.pop("q",[""])
            require(len(queries)==1 and len(queries[0])<=160,"knowledge-query-invalid")
            query = queries[0]
            if self.path == "/scope/preview":
                require(set(form)=={"operation","choice"} and len(form["operation"])==1,"knowledge-scope-invalid")
                with server.lookup_lock:
                    require(form["operation"][0] == "add" or len(form["choice"]) == 1,"knowledge-scope-invalid")
                    preview = server.scope_manager.preview(form["operation"][0],form["choice"])
                    if preview["operation"]=="later":
                        server.scope_manager.apply(preview)
                        server.scope_preview = None
                        return self.respond(303, **{"Location":"/?" + urlencode({"q":query}) if query else "/"})
                    ticket = secrets.token_urlsafe(24)
                    server.scope_preview = (ticket,monotonic()+180,preview)
                return self.scope_page(preview=preview,ticket=ticket,query=query)
            require(set(form)=={"ticket"} and len(form["ticket"])==1,"knowledge-scope-invalid")
            with server.lookup_lock:
                item = server.scope_preview
                require(item and secrets.compare_digest(item[0],form["ticket"][0]) and monotonic()<item[1],
                        "knowledge-selection-stale")
                server.scope_preview = None
                server.scope_manager.apply(item[2])
            return self.scope_page(applied=True,query=query)
        except (OSError,RecordError,ValueError,UnicodeError):
            return self.scope_page(error="scope-stale",query=query)

    def unsupported(self):
        return self.respond(405)

    do_HEAD = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_TRACE = unsupported

    def do_POST(self):
        if not self.authorized_host() or not self.authorized_session() or self.headers.get_all("Origin") != [self.server.origin]:
            return self.respond(403)
        if self.path in ("/scope/preview","/scope/commit") and self.server.scope_manager is not None:
            if self.headers.get("Sec-Fetch-Site") not in (None,"same-origin"):
                return self.respond(403)
            return self.scope_post()
        if self.path != "/stop":
            return self.respond(405)
        if (self.headers.get_all("Content-Length") not in (None, ["0"]) or
                self.headers.get_all("Transfer-Encoding") or len(str(self.headers)) > 8192):
            return self.respond(400)
        self.respond(200, shell("<h1>포털을 종료했습니다.</h1>"), "text/html",
                     **{"Set-Cookie": f"{self.server.cookie_name}=; Max-Age=0; Path=/; HttpOnly; SameSite=Strict"})
        self.server.finish("requested")


def open_browser(url):
    if sys.platform == "darwin":
        subprocess.run(["/usr/bin/open", url], check=True, timeout=10,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif sys.platform == "win32":
        os.startfile(url, "open")
    else:
        raise RecordError("knowledge-default-browser-unavailable")


def serve(get_snapshot, name, *, launch=open_browser, notify=lambda _: None, idle=600, lifetime=3600,
          scope_manager=None):
    with Portal(get_snapshot, name, idle=idle, lifetime=lifetime,scope_manager=scope_manager) as portal:
        previous = {}
        if threading.current_thread() is threading.main_thread():
            signals = [signal.SIGINT, signal.SIGTERM]
            if sys.platform == "win32":
                signals.append(signal.SIGBREAK)
            for sig in signals:
                previous[sig] = signal.signal(sig, lambda *_: portal.finish("signal"))
        try:
            portal.launch_browser(launch)
            notify(portal.origin)
            return portal.run()
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)
