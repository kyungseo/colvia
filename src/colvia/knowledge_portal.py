"""Colvia-owned view and a bounded, per-invocation IPv4 loopback listener."""
from contextlib import nullcontext
from hashlib import sha256
from html import escape

from .knowledge_ui import described_state, document_kind, document_work_status, encoding_help, record_label, source_title, text
from . import knowledge_continue, knowledge_continue_view, knowledge_decisions, knowledge_reader
from .knowledge import QUERY_RESPONSE_SECONDS as _QUERY_RESPONSE_SECONDS
from .knowledge_match import QUERY_BYTES, checked_query
from .knowledge_preview import PreviewTickets
from .knowledge_relations import display_work_references
from .knowledge_protection import PROTECTION_UNAVAILABLE, protection_message
from . import knowledge_journey_view
from .knowledge_folders import FolderIndex
from pathlib import Path
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import os
import secrets
import signal
import socket
from socketserver import TCPServer
import subprocess
import sys
import threading
from time import monotonic
from select import select
from urllib.parse import parse_qs, urlencode, urlsplit

from .codec import RecordError, require

_REQUEST_INPUT_SECONDS = 12
_IDLE_SECONDS = 2 * 60 * 60
_SCOPE_FORM_BYTES = 256 * 1024
_SEARCH_FORM_BYTES = 3 * QUERY_BYTES + 512
_QUERY_HISTORY_BYTES = 4 * 1024 * 1024
_QUERY_REF = re.compile(r"@q-[A-Za-z0-9_-]{24}")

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
input[type="search"], input[type="text"], input:not([type]), select, textarea {
    min-width: 0; max-width: 100%; min-height: 2.5rem; font: inherit; color: inherit;
    background: var(--surface); padding: .45rem .7rem; border: 1px solid var(--control); border-radius: .5rem;
}
textarea#query { flex: 1 1 12rem; resize: vertical; }
[aria-invalid="true"] { border-color: var(--pending); }
input::placeholder, textarea::placeholder { color: var(--dim); opacity: 1; }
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
.scope-panel input[name="path"] { display: block; }
.scope-file-formats {
    min-width: 0; margin: .75rem 0; padding: .5rem .75rem .65rem;
    border: 1px solid var(--line); border-radius: .6rem; background: var(--faint);
}
.scope-file-formats legend { padding-inline: .35rem; font-weight: 650; }
.scope-file-formats small { color: var(--dim); }
.scope-file-formats label {
    display: flex; align-items: center; gap: .5rem; margin: .45rem 0 0; font-weight: 500;
}
.scope-list > li { padding: .55rem 0; border-bottom: 1px solid var(--line); }
.scope-actions { margin-top: .5rem; }
.scope-actions form { margin: 0; }
.view-language { display: flex; flex-wrap: wrap; gap: .35rem; justify-content: flex-end; margin: 0 0 .7rem; }
.view-language button { min-height: 2rem; padding: .3rem .58rem; font-size: .82rem; }
.view-language button[aria-pressed="true"] { background: var(--soft); border-color: var(--accent); }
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


def shell(body, *, ticket="", query="", reader=False, continuation=""):
    from .knowledge_ui import language, language_controls, text
    title = text("Colvia 프로젝트 지식", "Colvia project knowledge")
    skip = text("본문으로 이동", "Skip to content")
    controls = language_controls(ticket=ticket, query=query)
    reader_script = '<script src="/reader.js" defer></script>' if reader else ""
    continue_script = '<script src="/continue.js" defer></script>' if continuation else ""
    copy_controls = knowledge_continue_view.controls(continuation) if continuation else ""
    return (f'<!doctype html><html lang="{language()}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{title}</title><link rel="stylesheet" href="/style.css">{reader_script}{continue_script}</head>'
            f'<body><a class="skip button" href="#content">{skip}</a>'
            f'<main id="content" tabindex="-1">{controls}{body}</main>{copy_controls}</body></html>')


def closed_page():
    from .knowledge_ui import language, text

    message = text("포털을 종료했습니다.", "The portal has closed.")
    return (f'<!doctype html><html lang="{language()}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>Colvia · {message}</title></head><body><main>'
            f'<h1>{message}</h1></main></body></html>')


def brand(label=None):
    label = text("프로젝트 지식", "Project knowledge") if label is None else label
    return '<p class="brand">' + ICON + '<span>Colvia · ' + label + '</span></p>'


def search_url(query="", **state):
    if query:
        state["q"] = query
    return link_to("/",state) if state else "/"


def scope_url(query="", *, exclusions=False):
    url = link_to("/scope",{"q":query}) if query else "/scope"
    return url + ("#scope-exclusions" if exclusions else "")


def pseudonym_local_only():
    return text("가명 상태의 수락본은 이 포털에서 직접 읽을 수 있어요. 가명 자료를 보호하기 위해 채팅 조회와 출처 포함 복사에서는 제외합니다. 필요하면 공유할 수 있는 요지만 채팅에 적으세요.",
                "Read the accepted pseudonymous text here in the local portal. To protect pseudonym material, it is excluded from chat search and Copy with sources. If needed, write a summary you are allowed to share.")


def search_guidance(result, *, scope_manager, selected_scope, has_work=False, route_query=None):
    route_query = result["query"] if route_query is None else route_query
    reasons = set(result.get("incomplete", ()))
    if result.get("accepted_partial"):
        reasons.add("work-history-partial")
    manage = text(f'<a href="{scope_url(route_query)}">검색 범위 관리</a>', f'<a href="{scope_url(route_query)}">Manage search scope</a>') if scope_manager else text("등록 범위", "registered scope")
    browse = text(' <a href="/?scope=work">수락판 목록 보기</a>', ' <a href="/?scope=work">Browse accepted revisions</a>') if has_work and result["query"] and not result["results"] else ""
    if reasons:
        notes = []
        if "document-list-limit" in reasons:
            next_step = (text(f'<a href="{scope_url(route_query,exclusions=True)}">하위 폴더 제외</a>에서 필요 없는 폴더를 빼고 다시 검색해 보세요.', f'<a href="{scope_url(route_query,exclusions=True)}">Subfolder exclusions</a> lets you omit folders you do not need and search again.')
                         if scope_manager else text("등록 범위에서 필요한 폴더만 선택해 다시 검색하세요.", "Choose the folders you need in the registered scope and search again."))
            if result.get("scan_next") is not None:
                notes.append(text("큰 검색 범위를 나누어 확인하고 있습니다. 남은 문서를 계속 검색할 수 있습니다.",
                                  "This scope is being searched in sections. You can continue through the remaining documents."))
            else:
                notes.append(text("문서 목록을 모두 확인하지 못했습니다. ", "Could not check the complete document list. ") + next_step)
        if "document-scan-limit" in reasons:
            notes.append(text("본문을 한 번에 읽는 한도에 도달했습니다. 검색창 아래에서 관련 출처를 하나 골라 다시 검색하세요.", "The search reached its reading limit. Choose one relevant source below the search box and search again.")
                         if scope_manager else
                         text("본문을 한 번에 읽는 한도에 도달했습니다. 검색할 문서 범위를 좁혀 다시 검색하세요.", "The search reached its reading limit. Narrow the document scope and search again."))
        if "document-invalid-text" in reasons:
            notes.append(encoding_help())
        if "document-line-review" in reasons:
            notes.append(text("자동 등록에서 확인하기 어려운 매우 긴 한 줄이 있습니다. 필요한 경우 파일을 개별 등록해 로컬에서 검색하세요.",
                              "A very long single line could not be checked for automatic inclusion. If you need it, select the file explicitly for local search."))
        if reasons & {"document-folder-unavailable", "document-unavailable"}:
            notes.append(text(f"일부 문서나 폴더를 열 수 없습니다. {manage}에서 파일 위치와 접근 권한을 확인하세요.", f"Some documents or folders could not be opened. In {manage}, check the file location and permissions."))
        if any(reason.startswith("candidate-") for reason in reasons):
            notes.append(text("일부 미착수 후보를 확인하지 못했습니다. 후보 목록에서 제목과 이유를 확인하세요.",
                              "Some unstarted candidates could not be checked. Open the candidate list for their titles and reasons."))
        if "accepted-text-limit" in reasons:
            notes.append(text("일부 수락 파일이 포털 본문 검색 범위보다 큽니다. Work 제목으로 수락판을 찾고 Work 상세에서 검증된 결과를 확인하세요.",
                              "Some accepted files exceed the portal’s text search limit. Search by Work title, then check the verified result in Work details."))
        if any(reason.startswith(("work-", "accepted-")) for reason in reasons-{"accepted-text-limit"}):
            notes.append(text("일부 Work 기록이나 수락판을 확인하지 못했습니다. 기억나는 문구로 다시 검색하거나 해당 Work의 상세와 수락 이력을 확인하세요.", "Some Work records or accepted revisions could not be checked. Try a phrase you remember or open the Work’s acceptance history.") + browse)
        if not notes:
            notes.append(text(f"{manage}에서 출처를 확인한 뒤 다시 검색하세요.", f"{manage} lists the sources. Check them and search again."))
        return (text('<section class="status-panel" role="status"><h2>일부 자료만 검색했습니다</h2><ul>', "<section class=\"status-panel\" role=\"status\"><h2>Only some sources were searched</h2><ul>") +
                "".join("<li>" + note + "</li>" for note in notes) + "</ul></section>")
    if result["query"] and not result["results"]:
        heading = text("이 검색 범위에 일치하는 결과가 없습니다", "No matches in this search scope") if selected_scope else text("일치하는 결과가 없습니다", "No results match")
        retry = ""
        if selected_scope:
            url = link_to("/", {"q":route_query})
            retry = text(f' <a href="{url}">이 검색어로 전체에서 다시 검색</a>할 수 있습니다.', f' <a href="{url}">Search all sources for this query</a>.')
        return text(f'<section class="scope-panel"><h2>{heading}</h2><p>기억나는 목적, 수정 이유, 확인 기준이나 ‘계획’, ‘인계’처럼 문서에 적힌 말로 '
                    f'다시 검색해 보세요.{retry} {manage}에서 포함한 출처를 확인할 수 있습니다.</p>{browse}</section>',
                    f'<section class="scope-panel"><h2>{heading}</h2><p>Try a phrase from a goal, revision reason, check, or a label such as “plan” or “handoff”. '
                    f'{retry} {manage} shows the included sources.</p>{browse}</section>')
    return ""


def result_anchor(hit):
    identity = (hit["match"] + ":" + hit["id"]).encode("utf-8")
    return "result-" + sha256(identity).hexdigest()[:24]


def search_problem(code):
    messages = {
        "knowledge-query-expired": text("보관된 검색어를 다시 열 수 없습니다. 검색창에 질문이나 문장을 다시 붙여넣으세요.",
                                        "This saved search could not be reopened. Paste the question or passage into Search again."),
        "knowledge-query-empty": text("검색어를 입력하세요. 문서에서 기억나는 표현이나 작업을 바꾼 이유로도 찾을 수 있습니다.",
                                      "Enter something to search for. Try a phrase from a document or why a Work was changed."),
        "knowledge-query-invalid": text("이 검색 요청을 읽을 수 없습니다. 검색창에서 질문이나 문장을 다시 확인해 주세요.",
                                        "This search request could not be read. Check the question or passage in Search and submit it again."),
        "knowledge-query-size": text("한 번에 보낼 수 있는 검색 분량을 넘었습니다. 필요한 질문이나 문단만 남겨 다시 검색하세요.",
                                     "This search is too large for one request. Keep the question or passage you need and search again."),
    }
    return messages.get(code,text("검색을 완료하지 못했습니다. 프로젝트 연결과 접근 권한을 확인한 뒤 다시 검색하세요.",
                                  "Search could not finish. Check the project connection and access permissions, then search again."))


def search_form(query, selected_scope="", *, focus=False, problem=""):
    scope = (f'<input type="hidden" name="scope" value="{escape(selected_scope,quote=True)}">'
             if selected_scope else "")
    hidden = "" if problem else " hidden"
    feedback = f'<p id="search-problem" class="state-note" role="alert"{hidden}>{problem}</p>'
    invalid = ' aria-invalid="true" aria-describedby="search-problem"' if problem else ""
    placeholder = text("질문이나 문서에 나온 문장을 붙여넣으세요", "Paste a question or a sentence from a document")
    overflow = escape(search_problem("knowledge-query-size"),quote=True)
    return (f'<form method="post" action="/search" data-transport-limit="{_SEARCH_FORM_BYTES}"'
            f' data-transport-error="{overflow}">' + scope
            + f'<label for="query">{text("검색", "Search")}</label>' + feedback
            + f'<div class="search"><textarea id="query" name="q" rows="2"{invalid}'
            + (' autofocus' if focus else '') + f' placeholder="{placeholder}">\n{escape(query)}</textarea>'
            + f'<button class="primary">{text("검색", "Search")}</button></div></form>')


def pickable_sources(hit):
    if hit.get("segmented") or hit["work"].get("pseudonym") or hit["work"]["state"]=="previously-accepted":
        return set()
    return {source["id"] for row in hit["rows"] for source in row.get("sources",())
            if source["id"].startswith(("passage-","work-body-"))}


def english_count(number, noun):
    return f"{number} {noun}" + ("" if number==1 else "s")


def counts(result, *, selectable):
    hits = result["results"]
    documents = sum(hit["match"] in ("keyword","document-context") for hit in hits)
    works = sum(hit["match"] in ("work-evidence","accepted-work") for hit in hits)
    phrases = len({source for hit in hits for source in pickable_sources(hit)})
    partial = result.get("incomplete") or result.get("accepted_partial")
    label = "현재 확인한 결과" if partial else "검색 결과"
    entries = english_count(len(hits),"result") + (" so far" if partial else "")
    portions = [text(f"이 화면의 {label} {len(hits)}건",entries+" on this page"),
                text(f"문서 {documents}개",english_count(documents,"document")),
                text(f"Work {works}건",english_count(works,"Work record"))]
    if other := len(hits)-documents-works:
        portions.append(text(f"기타 기록 {other}건",english_count(other,"other record")))
    if selectable:
        portions.append(text(f"결과 목록에서 선택할 수 있는 구절 {phrases}개",
                             english_count(phrases,"selectable passage")))
    if (checked := result.get("searched_documents")) is not None:
        group = result["registered"]
        portions.append(text(f"이번 범위의 문서 {group}개 중 본문 검색 {checked}개",
                             f"Searched {checked} of {english_count(group,'document')} in scope"))
    return '<p class="count">'+" · ".join(portions)+'</p>'


def page(result, project_name, *, scope_rows=(), scope_manager=False, selected_scope="", back_anchor=None,
         continuation="", route_query=None, access=""):
    from .knowledge_scope_view import notice_text, scope_strip

    query = escape(result["query"], quote=True)
    route_query = result["query"] if route_query is None else route_query
    selection = {"q": route_query}
    if selected_scope:
        selection["scope"] = selected_scope
    if result.get("page", 1) > 1:
        selection["page"] = result["page"]
    if result.get("scan_from"):
        selection["from"] = result["scan_from"]
    if result.get("accepted_cursor"):
        selection["accepted_after"] = result["accepted_cursor"]
    has_work = any(row["id"]=="work" and row.get("count") for row in scope_rows)
    empty = (not result["registered"] and not selected_scope and not result["results"]
             and not result.get("incomplete") and not result.get("accepted_partial"))
    choose_first = scope_manager and empty and not has_work
    content = [
        '<header><div>' + brand() + '<h1>' + escape(project_name) + '</h1></div>',
        text('<form method="post" action="/stop"><button>포털 종료</button></form></header>', '<form method="post" action="/stop"><button>Close portal</button></form></header>'),
    ]
    if choose_first:
        content.append(text(
            '<section><h2>이 프로젝트에서 문서 선택</h2>'
            '<p>검색할 폴더를 고르고 어떤 파일이 포함되는지 확인한 뒤 등록하세요. 검색과 읽기에는 AI 토큰이 들지 않아요.</p>'
            f'<p><a class="button" href="{scope_url(route_query)}">검색할 문서 선택</a></p></section>',
            '<section><h2>Choose documents for this project</h2>'
            '<p>Choose a folder and preview which files to include before adding it. Searching and reading use no AI tokens.</p>'
            f'<p><a class="button" href="{scope_url(route_query)}">Choose documents to search</a></p></section>'))
    else:
        content.append(text('<p class="lead">프로젝트 문서와 그동안의 작업 기록을 검색해 보세요.<br>'
                            '여기서 검색하고 읽을 때는 AI 토큰이 들지 않아요.</p>',
                            '<p class="lead">Search your project documents and Work records.<br>'
                            'Searching and reading here use no AI tokens.</p>'))
    content.append(search_form(result["query"],selected_scope,focus=not query and not back_anchor and not choose_first))
    content.append(scope_strip(scope_rows,selected_scope,route_query,manage=scope_manager))
    content.append('<div class="search-progress" aria-live="polite">')
    if query and not choose_first:
        content.append(counts(result,selectable=bool(continuation)))
        if result["results"] and not knowledge_decisions.needs_decision_comparison(result.get("decision_view")):
            content.append('<p class="secondary">'+text(
                "이후에 내용이 바뀌었을 수 있어요. 다른 표현으로도 찾아보세요.",
                "These results may not include later changes. Try a different search term.")+'</p>')
    if not choose_first:
        content.append(search_guidance(result,scope_manager=scope_manager,selected_scope=selected_scope,
                                       has_work=has_work,route_query=route_query))
    if result["results"] and result.get("scan_next") is not None:
        remaining = {key:value for key,value in selection.items() if key != "page"}
        remaining["from"] = result["scan_next"]
        href = link_to("/",remaining)
        content.append(text(f'<p><a class="button" href="{href}">남은 문서 계속 검색</a></p>',
                            f'<p><a class="button" href="{href}">Continue through the remaining documents</a></p>'))
    content.append("</div>")
    if scope_manager and not query and has_work and not result["registered"] and not selected_scope and not result.get("incomplete"):
        content.append(text('<section><h2>Work 기록부터 찾으세요</h2><p>문서를 등록하기 전에도 Work 제목, 계획, 수락판과 미착수 후보를 검색할 수 있습니다.</p>'
                            f'<p><a class="button" href="{scope_url(route_query)}">검색할 문서 선택</a></p></section>',
                            '<section><h2>Start with Work records</h2><p>Search Work titles, plans, accepted revisions, and unstarted candidates before adding documents.</p>'
                            f'<p><a class="button" href="{scope_url(route_query)}">Choose documents to search</a></p></section>'))
    elif not scope_manager and not query and empty:
        launcher = ".\\colvia.cmd" if sys.platform == "win32" else "./colvia"
        content.append(text('<section><h2>이 프로젝트에서 문서 선택</h2>'
                       '<p>문서도 검색하려면 프로젝트 폴더에서 터미널을 열고 '
                       '검색할 폴더를 지정해 포함·제외 범위를 확인하세요.</p>'
                       f'<pre><code>{launcher} knowledge select --folder docs</code></pre>'
                       '<p><code>docs</code>는 예시 폴더입니다. 표시된 확인값으로 등록한 뒤 여기서 검색하세요. '
                       '로컬 검색 등록에 채팅 발췌 허용은 필요 없습니다.</p></section>', '<section><h2>Choose documents to search</h2>'
                       '<p>This project has no registered documents. Open a terminal in the project folder, '
                       'then select and preview the folders you want to search.</p>'
                       f'<pre><code>{launcher} knowledge select --folder docs</code></pre>'
                       '<p><code>docs</code> is an example folder. Confirm with the displayed receipt, then search here. '
                       'You can register a folder for local search with chat excerpts off.</p></section>'))
    for note in result.get("notices", []):
        content.append('<p class="secondary">' + escape(notice_text(note)) + "</p>")
    if back_anchor and not any(result_anchor(hit)==back_anchor for hit in result["results"]):
        content.append(text('<p class="state-note" role="status">이전에 보던 결과가 현재 페이지에 없습니다. 남아 있는 결과를 보거나 다시 검색하세요.</p>', "<p class=\"state-note\" role=\"status\">The result you were reading is no longer on this page. Check the other results or search again.</p>"))
    content.append(f'<div class="knowledge-split"><div class="search-results" data-access="{access}">')
    def evidence_link(identifier,*,line=False):
        href = link_to("/source",dict(selection,id=identifier))
        return href + ("#passage" if line else "")
    content.append(knowledge_decisions.decision_panel(
        result.get("decision_view"),evidence_link,
        work_link=lambda work:link_to("/",{"q":work,"scope":"work"})))
    if result.get("decision_view"):
        content.append(text('<h2 id="knowledge-results">검색 결과의 문서와 Work</h2>',
                            '<h2 id="knowledge-results">Documents and Work in search results</h2>'))
    if continuation and query and any(pickable_sources(hit) for hit in result["results"]):
        content.append(knowledge_continue_view.selection_hint())
    for hit in result["results"]:
        anchor = result_anchor(hit)
        selected = dict(selection, back=anchor)
        content.append(f'<article id="{anchor}" tabindex="-1">')
        historical = hit["work"]["state"]=="previously-accepted"
        if historical:
            content.append(text('<span class="tag">이전에 수락한 결과</span>',
                                '<span class="tag">Previously accepted result</span>'))
        elif hit["match"] == "candidate":
            content.append(text('<span class="tag">미착수 후보</span>','<span class="tag">Unstarted candidate</span>'))
        elif hit.get("work",{}).get("state") == "verified":
            content.append(text('<span class="tag">수락판 확인됨</span>', "<span class=\"tag\">Accepted revision verified</span>"))
        elif hit.get("document_links") or hit.get("work_links"):
            content.append(text('<span class="tag">문서에 기록된 연결</span>', "<span class=\"tag\">Link recorded in the document</span>"))
        if kind := document_kind(hit.get("metadata",{})):
            content.append('<span class="tag">'+escape(kind)+'</span>')
        elif hit["match"] in ("keyword","document-context"):
            content.append(text('<span class="tag">문서</span>', '<span class="tag">Document</span>'))
        elif hit["match"] == "work-evidence" and hit.get("work",{}).get("state") != "verified":
            content.append(text('<span class="tag">프로젝트 기록</span>', '<span class="tag">Project record</span>'))
        content.append("<h2>" + escape(hit["title"]) + "</h2>")
        local_only = hit["work"].get("pseudonym",False)
        if local_only:
            content.append('<p class="state-note">'+pseudonym_local_only()+'</p>')
        elif historical:
            content.append('<p class="state-note">'+historical_note(hit["work"])+'</p>')
        elif hit.get("segmented"):
            content.append('<p class="state-note">'+text("이 큰 파일은 포털에서 구간별로 읽을 수 있어요. 채팅에 가져가려면 공유할 수 있는 요지만 직접 적으세요.",
                           "Read this large file in sections in the portal. To use it in chat, write a summary you are allowed to share.")+'</p>')
        if hit.get("journey"):
            content.append(knowledge_journey_view.render(
                hit,lambda identifier:link_to("/source",dict(selected,id=identifier)),
                lambda work:link_to("/",{"q":work,"scope":"work"})))
        if hit["match"] == "document-context":
            content.append(text('<p class="secondary">문서 종류로 찾은 참고 자료입니다. 답은 원문을 읽고 확인하세요.</p>',
                                '<p class="secondary">Suggested by document type. Read the source to check the answer.</p>'))
        if hit["match"] == "keyword":
            label = (text("원문에서 다른 문서를 참조합니다. 아래에서 연결된 문서를 확인하세요.",
                          "The source references another document. Check the links below.") if hit.get("document_links")
                     else text("검색어와 관련된 자료입니다. 채택 여부는 원문에서 확인하세요.",
                               "This source matches your search. Read it to check what was adopted."))
            content.append('<p class="secondary">' + label + '</p>')
        content.append("<ol>")
        for row in hit["rows"]:
            label = record_label(row["label"]) if hit["match"] in ("keyword","work-evidence","accepted-work","document-context") else row["label"]
            body = record_label(row["text"]) if hit["match"]=="accepted-work" else row["text"]
            content.append(f'<li data-role="{row["role"]}"><h3>' + escape(label) +
                           "</h3><p>" + escape(display_work_references(body)) + '</p><div class="sources">')
            for index, source in enumerate(row["sources"]):
                if index == 1 and row.get("match_count"):
                    content.append(text(f'<details><summary>같은 문서의 다른 위치 · {row["match_count"]-1}건</summary>', f'<details><summary>Other matches in this document · {row["match_count"]-1}</summary>'))
                href = link_to("/source", dict(selected, id=source["id"]))
                if "line" in source:
                    href += "#passage"
                    where = text(f'{source["line"]}행', f'line {source["line"]}')
                    if source.get("heading"):
                        where += text(" · 문서 절 ‘", " · section “") + escape(source["heading"]) + text("’","”")
                    match = source.get("context",{})
                    flag = " data-no-continue" if local_only or historical else ""
                    content.append(text(f'<p><a href="{href}"{flag}>원문 {where} 열기</a></p>', f'<p><a href="{href}"{flag}>Open source at {where}</a></p>'))
                    if match:
                        content.append(text('<details><summary>앞뒤 문맥</summary><pre>', "<details><summary>Surrounding text</summary><pre>") + escape(display_work_references(match["before"])) +
                                       '\n<mark>' + escape(display_work_references(source["excerpt"])) + '</mark>\n' +
                                       escape(display_work_references(match["after"])) + '</pre></details>')
                else:
                    content.append(f'<a href="{href}">' + escape(record_label(source["title"]) if hit["match"] in ("keyword","work-evidence","accepted-work","document-context") else source["title"]) + "</a>")
            if row.get("match_count") and len(row["sources"]) > 1:
                if row["match_count"] > len(row["sources"]):
                    content.append(text('<p class="secondary">표시 상한에 도달했습니다. 검색어 범위를 좁혀 주세요.</p>', "<p class=\"secondary\">The display limit was reached. Try a more specific query.</p>"))
                content.append("</details>")
            content.append("</div></li>")
        content.append("</ol>")
        related = hit.get("related", [])
        if related:
            content.append(text('<details><summary>관련 기록 · 명시적 연결 ', "<details><summary>Related records · explicit links ")
                           + str(len(related)) + text('건', '') + '</summary><div class="sources">')
            for source in related:
                href = link_to("/source", dict(selected, id=source["id"]))
                content.append(f'<a href="{href}">' + escape(record_label(source["title"]) if hit["match"] in ("keyword","work-evidence","accepted-work","document-context") else source["title"]) + "</a>")
            content.append("</div></details>")
        metadata = hit.get("metadata",{})
        if metadata:
            details = [metadata[key] for key in ("date","version") if key in metadata]
            if "written_state" in metadata:
                details.append(text("문서 표기 · ", "As written in the document · ") + described_state(metadata["written_state"]))
            content.append('<p class="secondary">' + escape(" · ".join(details)) + "</p>")
        for collection, title in (("document_links",text("문서에 적힌 연결", "Document references")),("mentions",text("문서 이름 언급 · 적용 확인 필요", "Mentions · check whether the document applies"))):
            if links := hit.get(collection):
                content.append("<details><summary>" + title + "</summary><ul>")
                for link in links:
                    href = link_to("/source",dict(selected,id=link["id"]))
                    label = {"supersedes":text("대체 대상 · ", "Replaces · "),"superseded-by":text("대체한 문서 · ", "Replaced by · "),
                             "replacement-conflict":text("대체 기록 충돌 · 확인 필요 · ", "Conflicting replacement records · check both · "),
                             "reference":text("참조 · ", "References · ")}.get(link["kind"],"")
                    content.append(f'<li><a href="{href}">' + escape(label + link["label"]) + "</a></li>")
                content.append("</ul></details>")
        if declared := hit.get("work_links"):
            label = text("문서에 적힌 Work와 수락 이력", "Work and acceptance cited in the document")
            if any(item["state"] != "verified" for item in declared):
                label += text(" · 수락판 확인 필요", " · check the accepted revision")
            content.append("<details><summary>" + label + "</summary><ul>")
            for item in declared:
                title = escape(record_label(item["title"]) if "accepted" not in item else item["title"]) + text(f' · 문서 {item["line"]}행', f' · document line {item["line"]}')
                if item["state"] == "verified":
                    href = link_to("/source",dict(selected,id=item["source"]))
                    title += text(f' · <a href="{href}">수락 {item["accepted"]["revision"]}판 열기</a>', f' · <a href="{href}">Open accepted revision {item["accepted"]["revision"]}</a>')
                else:
                    title += " · " + escape(document_work_status(item))
                content.append("<li>" + title + "</li>")
            content.append("</ul></details>")
        work = hit["work"]
        if (historical or work["state"] == "verified" and not hit.get("journey")) and hit["match"] != "accepted-work":
            if source := work["source"]:
                href = link_to("/source", dict(selected, id=source["id"]))
                content.append(f'<a href="{href}">' + escape(record_label(source["title"]) if hit["match"] in ("keyword","work-evidence","accepted-work","document-context") else source["title"]) + "</a>")
        elif work["state"] == "unlinked" and not declared:
            content.append(text('<p class="state-note">Work 적용 미확인 · 문서에 연결된 수락판 없음. 적용 여부는 관련 Work의 수락 이력에서 확인하세요.</p>', "<p class=\"state-note\">Work application unverified. No accepted revision is linked. Check the acceptance history of the relevant Work.</p>"))
        elif work["state"] in ("unverified", "conflict"):
            content.append('<p class="secondary">'+escape(document_work_status(work))+'</p>')
        if hit.get("work_state") and not hit.get("journey"):
            state = {"completed":text("수락","Accepted"),"acceptance":text("수락","Accepted"),
                     "approved":text("승인","Approved"),"approval":text("승인","Approved"),
                     "plan":text("계획","Planned"),"planned":text("계획","Planned"),
                     "review":text("검토","In review"),"submission":text("제출","Submitted"),
                     "active":text("진행","In progress"),
                     "revision":text("수정 요청", "Changes requested")}.get(hit["work_state"],text("확인 필요", "Needs confirmation"))
            content.append(text('<p class="secondary">현재 Work 상태 · ', "<p class=\"secondary\">Current Work status · ") + state + "</p>")
        if (state := hit.get("work_state")) and state not in ("completed","acceptance","discarded"):
            if state in ("review","submission"):
                action = text("작업을 맡긴 채팅에서 검토판을 열어 달라고 요청하세요. 이 화면에서는 제출한 본문을 복사할 수 없습니다.",
                              "Ask to open the revision in the chat where you started this Work. Submitted text cannot be copied from this view.")
            else:
                action = text("작업을 맡긴 채팅에서 현재 상태와 이어서 할 일을 확인하세요.",
                              "Check the current status and next step in the chat where you started this Work.")
            target = link_to("/",selection)+"#"+anchor
            content.append('<p class="secondary">'+action+' <a href="'+target+'">'+text("다시 확인","Check again")+'</a></p>')
        if (action := hit.get("work_next_action")) and not hit.get("journey"):
            content.append('<p class="state-note">'+text("현재 다음 행동 · ","Current next action · ")
                           +escape(record_label(action))+'</p>')
        if (next_work := hit.get("next_work")) and not hit.get("journey"):
            content.append(text("<details class=\"next-work\" open><summary>기록으로 연결된 다음 Work</summary><ul>", "<details class=\"next-work\" open><summary>Next Work linked in the record</summary><ul>"))
            for item in next_work:
                status = {"accepted":text("선행 수락 확인", "Prerequisite accepted"),"waiting":text("선행 수락 대기", "Waiting for prerequisite acceptance"),
                          "recorded":text("기록된 후속 선택", "Follow-up recorded")}.get(item["status"],text("관계 확인 필요", "Check the relationship"))
                target = link_to("/",{"q":item["work"],"scope":"work"})
                content.append('<li><a href="'+target+'">' + escape(item["title"]) + "</a> · " + status + " · " +
                               escape(record_label(item["next_action"])) + "</li>")
            content.append("</ul></details>")
        elif hit.get("work_state") and not hit.get("journey"):
            note = text("다음 Work의 기록 범위를 확인해 주세요.", "Check the next Work and its prerequisites.") if hit.get("next_partial") else text("검색에서 확인된 다음 Work 연결 없음", "No linked next Work was found in this search")
            content.append('<p class="secondary">' + note + '</p>')
        if work["state"] == "verified" and not work["source"]:
            content.append(text('<p class="secondary">수락 본문은 Work 조회에서 확인해 주세요.</p>', "<p class=\"secondary\">Open the Work to read the accepted text.</p>"))
        content.append("</article>")
    if not selected_scope and result.get("scan_from") and result.get("work_scan_next") is None:
        href = link_to("/",{"q":route_query,"scope":"work"})
        content.append(text(f'<p>이 구간은 문서 검색입니다. <a href="{href}">같은 검색어로 Work 찾기</a></p>',
                            f'<p>This section covers documents. <a href="{href}">Search Work for the same query</a></p>'))
    if result.get("work_scan_next") is not None:
        href = link_to("/",{"q":route_query,"scope":"work","from":result["work_scan_next"]})
        auto = ' data-continue' if not result["results"] and (
            selected_scope == "work" or selected_scope == "" and result.get("scan_next") is None) else ""
        content.append(text(f'<p><a class="button"{auto} href="{href}">남은 Work 계속 검색</a></p>',
                            f'<p><a class="button"{auto} href="{href}">Continue through remaining Work</a></p>'))
    if result.get("scan_next") is not None:
        continuation = {key:value for key,value in selection.items() if key != "page"}
        continuation["from"] = result["scan_next"]
        href = link_to("/",continuation)
        auto = ' data-continue' if not result["results"] and result.get("page",1)==1 else ""
        content.append(text(f'<p><a class="button"{auto} href="{href}">남은 문서 계속 검색</a></p>',
                            f'<p><a class="button"{auto} href="{href}">Continue through the remaining documents</a></p>'))
    if result.get("next_page"):
        href = link_to("/", dict(selection, page=result["next_page"]))
        content.append(text(f'<p><a href="{href}">다음 문서 결과</a></p>', f'<p><a href="{href}">Next page of document results</a></p>'))
    if result.get("page", 1) > 1:
        href = link_to("/", dict(selection, page=result["page"] - 1))
        content.append(text(f'<p><a href="{href}">이전 문서 결과</a></p>', f'<p><a href="{href}">Previous page of document results</a></p>'))
    if result.get("accepted_next"):
        href = link_to("/", dict(selection, accepted_after=result["accepted_next"]))
        content.append(text(f'<p><a href="{href}">다음 수락 이력</a></p>', f'<p><a href="{href}">More accepted revisions</a></p>'))
    content.append('</div><aside class="reader-pane" hidden data-related="'
                   + text("관련 결정문과 수락판","Related decisions and accepted revisions")
                   + '"></aside></div><p role="status" class="reader-status" data-loading="'
                   + text("원문 확인 중","Checking the source") + '" data-unavailable="'
                   + text("원문을 열 수 없습니다. 원문 링크를 다시 열 수 있습니다.",
                          "The source could not be opened. You can try the source link again.") + '" data-refresh="'
                   + text("검색 결과를 새로 확인해 주세요.", "Refresh search results to check the current access.")
                   + '" data-search-again="' + text("다시 검색", "Search again")
                   + '" data-reopen="' + text("연결된 채팅이나 런처에서 포털을 다시 여세요.",
                                              "Reopen the portal from the connected chat or launcher.") + '"></p>')
    return shell("".join(content),reader=True,continuation=continuation)


def historical_note(work):
    state = {"active":("진행 중","In progress"), "review":("검토 중","In review"),
             "paused":("일시정지","Paused"), "discarded":("폐기됨","Discarded"),
             "completed":("수락됨","Accepted")}.get(work["current_state"],("확인 필요","Check status"))
    return text(f"현재 Work 상태 · {state[0]}. 이 판은 당시 수락한 결과입니다. 현재 적용 여부는 Work 기록을 확인하세요.",
                f"Current Work status · {state[1]}. This revision records an earlier acceptance. Check the Work record before relying on it.")


def source_page(source, query, document_page=1, accepted_cursor=None, anchor=None, selected_scope="", scan_from=0, *,
                continuation="", route_query=None, access=""):
    selection = {"q": query if route_query is None else route_query, "page": document_page}
    if scan_from:
        selection["from"] = scan_from
    if selected_scope:
        selection["scope"] = selected_scope
    if accepted_cursor is not None:
        selection["accepted_after"] = accepted_cursor
    if anchor:
        selection["back"] = anchor
    back = link_to("/", selection) + ("#" + anchor if anchor else "")
    label = text("검증된 수락판", "Verified accepted revision") if source.get("accepted_body") else text("원문","Source")
    back_controls = (f'<a class="button split-back" data-reader-back hidden href="{back}">'
                     + text("이전 열람으로 돌아가기", "Back to previous view") + '</a>'
                     + f'<a class="button" data-search-back href="{back}">'
                     + text("검색 결과로 돌아가기", "Back to search results") + '</a>')
    unavailable = ' data-source-unavailable' if "excerpt" not in source else ""
    reopen = text("포털을 다시 열어 현재 원문을 확인하세요.", "Reopen the portal to check the current source.")
    historical = source.get("work",{}).get("state")=="previously-accepted"
    local_only = " data-no-continue" if historical or source.get("pseudonym") or source.get("segmented") else ""
    lines = [f'<section id="source-reader"{unavailable}{local_only} data-access="{access}" data-reopen="{reopen}" '
             f'data-window-line="{source.get("window_line",1)}"><header class="reader-header"><div>{brand(label)}'
             f'<h1 tabindex="-1">{escape(source_title(source))}</h1></div>'
             f'<nav class="reader-actions">{back_controls}</nav>']
    moves = ""
    if "excerpt" not in source:
        messages = {
            PROTECTION_UNAVAILABLE: protection_message(text),
            "knowledge-passage-changed": text("검색 뒤 문서 내용이 바뀌었습니다. 돌아가서 새 문장을 다시 검색하세요.", "The document changed after you searched. Go back and search for the updated text."),
            "knowledge-work-selection-changed": text("이 수락판을 확인할 수 없습니다. Work 상세에서 판 번호와 수락 기록을 다시 대조하세요.", "This accepted revision could not be verified. Check the revision and acceptance record in the Work details."),
            "knowledge-protected-path": text("이 자료는 포털에서 열 수 없습니다. 검색 결과로 돌아가 확인할 수 있는 근거를 선택하세요.", "This material cannot be opened here. Go back and choose evidence you can verify."),
            "knowledge-accepted-body-too-large": text("이 파일은 포털에서 읽을 수 있는 크기를 넘습니다. Work 상세에서 같은 판의 제출 참조와 파일 정보를 확인하세요.", "This file exceeds the portal’s reading limit. Open Work details to check the submission reference and file for the same accepted revision."),
            "knowledge-accepted-body-binary": text("이 수락 파일은 UTF-8 텍스트로 읽을 수 없습니다. Work 상세에서 수락한 판과 파일을 확인하세요.", "This accepted file cannot be read as UTF-8 text. Check the accepted revision and file in Work details."),
            "knowledge-accepted-body-unavailable": text("이 수락판에는 열 수 있는 본문이 없습니다. Work 상세에서 해당 파일의 변경 내용을 확인하세요.", "There is no text to open for this accepted file. Check the file change in Work details."),
            "knowledge-document-invalid-text": encoding_help(),
            "knowledge-document-line-review": text("자동 등록에서 확인하기 어려운 긴 한 줄이 있습니다. 파일을 개별 등록한 뒤 다시 검색하세요.", "Automatic checks could not cover a very long line. Select the file explicitly and search again."),
            "knowledge-segment-read-limit": text("이번 조회에서 전체 근거를 확인하지 못했습니다. 필요한 출처로 범위를 좁혀 다시 검색하세요.", "This lookup could not verify the entire source. Narrow the scope to the source you need and search again."),

            "knowledge-document-unavailable": text("이 문서에 접근할 수 없습니다. 파일 위치와 권한을 확인한 뒤 다시 검색하세요.", "This document is inaccessible. Check its location and permissions, then search again."),
            "knowledge-document-replaced": text("같은 위치에서 파일이 교체됐습니다. 검색 범위 관리에서 새 파일을 확인하세요.", "The file was replaced at the same location. Check the new file under Manage search scope."),
        }
        message = messages.get(source.get("status"),
                               text("원문을 열 수 없습니다. 돌아가서 문서 연결 또는 Work의 수락 이력을 확인하세요.", "The source cannot be opened. Go back and check the document link or the Work acceptance history."))
        lines.append('<p class="state-note" role="status">' + message + "</p>")
    else:
        if not source.get("record"):
            lines.append('<p class="secondary">' + escape(Path(source["path"]).name) + text(f' · {source["start"]}행부터</p>', f' · from line {source["start"]}</p>'))
        if source.get("heading"):
            lines.append(text('<p class="secondary">절 · ', "<p class=\"secondary\">Section · ") + escape(source["heading"]) + "</p>")
        if source["status"] == "edited":
            lines.append(text("<p>연결한 뒤 같은 파일이 갱신됐습니다.</p>", "<p>The file changed after it was linked.</p>"))
        if source.get("current_file") == "different":
            lines.append(text('<p class="state-note">현재 작업 파일의 본문은 이 수락판과 다릅니다. 수락 당시의 판단은 아래 본문에서 확인하세요.</p>', "<p class=\"state-note\">The current working file differs from this accepted revision. Read the accepted text below to see what was approved.</p>"))
        if source.get("pseudonym"):
            lines.append('<p class="state-note">'+pseudonym_local_only()+'</p>')
        elif historical:
            lines.append('<p class="state-note">'+historical_note(source["work"])+'</p>')
        elif source.get("segmented"):
            lines.append('<p class="state-note">'+text(
                "큰 파일은 이 포털에서 구간별로 읽을 수 있어요. 채팅 발췌 검사 범위를 넘는 파일은 로컬에서 읽고, 필요한 경우 공유할 수 있는 요지만 적으세요.",
                "Read this large file in sections here. Files beyond the chat excerpt checks stay local. If needed, write a summary you are allowed to share.")+'</p>')
        if source.get("decision"):
            lines.append("<p>" + escape(source["decision"]) + "</p>")
        lines.append(knowledge_decisions.comparison_panel(source.get("comparison")))
        work = source.get("work")
        details = [escape(source["path"]),"SHA-256 " + escape(source["sha256"])]
        if work:
            details.extend(" · ".join((escape(work["id"]), escape(work["submission"]), escape(work["decision"]))).splitlines())
        lines.append(text("<details><summary>출처·판 상세</summary><p>", "<details><summary>Source and revision details</summary><p>") + "<br>".join(details) + "</p></details>")
        context = source.get("context")
        body = source.get("document")
        if "record_fields" in source:
            lines.append('<div class="work-journey">'+knowledge_journey_view.render_fields(source["record_fields"])+'</div>')
        elif body is not None:
            from .knowledge_match import Search
            marks = {}
            if query:
                Search(query).passages(body, matching_lines=marks)
            current = source["start"]-source.get("window_line",1)+1 if source.get("location") else None
            if current:
                marks[current] = source["excerpt"]
            moves = knowledge_reader.navigation(marks,windowed="window" in source)
            if "window" in source:
                navigation = []
                for direction, label in (("previous",text("이전 구간","Previous section")),
                                         ("next",text("다음 구간","Next section"))):
                    if identifier := source["window"].get(direction):
                        href = link_to("/source",dict(selection,id=identifier))
                        navigation.append(f'<a class="button" data-document-window href="{href}">{label}</a>')
                if navigation:
                    first = source["window_line"]
                    hint = text(f"긴 문서를 {first}행 부근부터 표시합니다.",f"Long document shown from around line {first}.")
                    if source.get("segmented"):
                        number,total = source["segment"],source["segments"]
                        hint = text(f"전체 {total}개 구간 중 {number}번째 · {first}행부터",f"Section {number} of {total} · from line {first}")
                    moves += '<nav class="match-nav document-windows">'+''.join(navigation)+'<span>'+hint+'</span></nav>'
            plain = bool(source.get("accepted_body") or source.get("segmented")) and Path(source["path"]).suffix.lower() not in {".md",".markdown"}
            lines.append('<div class="document-body">' + knowledge_reader.document_view(body, marks, current, plain=plain) + '</div>')
        elif context and (context["before"] or context["after"]):
            lines.append(text(f'<p class="secondary">앞뒤 문맥 포함 · {context["start"]}행부터</p>', f'<p class="secondary">Surrounding text included · from line {context["start"]}</p>'))
            before = (escape(display_work_references(context["before"])) + "\n") if context["before"] else ""
            after = ("\n" + escape(display_work_references(context["after"]))) if context["after"] else ""
            lines.append('<pre><span class="context">' + before + '</span>' + ('<mark id="passage">' if source.get("location") else '<mark>') +
                         escape(display_work_references(source["excerpt"])) + '</mark><span class="context">' + after + "</span></pre>")
        else:
            excerpt = escape(display_work_references(source["excerpt"]))
            marked = '<mark id="passage">' + excerpt + '</mark>' if source.get("location") else excerpt
            lines.append("<pre>" + marked + "</pre>")
    lines[0] += moves + "</header>"
    return shell("".join(lines) + "</section>",reader=True,continuation=continuation)


class Portal(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = False
    request_queue_size = 8

    def __init__(self, get_snapshot, name, *, idle=_IDLE_SECONDS, lifetime=None, scope_manager=None, scope_hints=None, ui_home=None):
        self.get_snapshot = get_snapshot
        self.folder_index = FolderIndex()
        self.ui_home = ui_home
        self.scope_manager = scope_manager
        self.scope_hints = scope_hints
        self.scope_previews = PreviewTickets(16 * 1024 * 1024)
        self.search_queries = {}  # Long form text lives only in this listener.
        self.search_query_bytes = 0
        self.continuation = knowledge_continue.Confirmation()
        self.continuation_namespace = secrets.token_hex(12) if scope_manager is not None else ""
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

    def route_query(self, query):
        checked_query(query)
        if len(urlencode({"q":query})) <= 640 and not _QUERY_REF.fullmatch(query):
            return query
        with self.state:
            for key, (previous,_) in self.search_queries.items():
                if previous == query:
                    return key
            size = len(query.encode("utf-8"))
            while self.search_query_bytes+size > _QUERY_HISTORY_BYTES:
                _,removed_bytes = self.search_queries.pop(next(iter(self.search_queries)))
                self.search_query_bytes -= removed_bytes
            key = "@q-" + secrets.token_urlsafe(18)
            self.search_queries[key] = (query,size)
            self.search_query_bytes += size
            return key

    def search_query(self, route):
        if not _QUERY_REF.fullmatch(route):
            return checked_query(route)
        with self.state:
            entry = self.search_queries.pop(route, None)
            require(entry is not None, "knowledge-query-expired")
            self.search_queries[route] = entry
            return entry[0]

    def server_bind(self):
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # This IPv4-only listener advertises its literal address. Avoid
        # HTTPServer's reverse lookup before handing off to the browser.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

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
        try:
            super().process_request_thread(request, address)
        finally:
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
            if self.lifetime is not None and now - self.started >= self.lifetime:
                self.finish("lifetime")
                break
            if now - self.last >= self.idle:
                self.finish("idle")
                break
            self.handle_request()
        return self.reason


class BrowserDisconnected(Exception):
    """The browser abandoned a read before the portal had to send its result."""


class Handler(BaseHTTPRequestHandler):
    def display_language(self):
        from .knowledge_ui import _view
        from .ui_language import ui_language, ui_scope

        try:
            cookies = SimpleCookie(self.headers.get("Cookie", ""))
            chosen = cookies[self.server.cookie_name + "_language"].value
        except (CookieError, KeyError):
            chosen = ""
        chosen = chosen if chosen in ("en","ko") else ""
        with ui_scope(self.server.ui_home) if self.server.ui_home is not None else nullcontext():
            return _view.set((chosen, None, chosen or ui_language()))

    def display_route(self, route):
        from .knowledge_ui import _view

        selected, _, effective = _view.get()
        _view.set((selected, route, effective))

    def language_post(self):
        from .knowledge_ui import _view

        try:
            lengths = self.headers.get_all("Content-Length") or []
            require(len(lengths)==1 and lengths[0].isdigit() and 0<int(lengths[0])<=8192
                    and not self.headers.get_all("Transfer-Encoding") and len(str(self.headers))<=8192
                    and self.headers.get_content_type()=="application/x-www-form-urlencoded",
                    "knowledge-view-language-invalid")
            fields = parse_qs(self.rfile.read(int(lengths[0])).decode("utf-8"),
                              max_num_fields=4, errors="strict", keep_blank_values=True)
            require(set(fields) in ({"return","language"},{"return","language","ticket","q"})
                    and all(len(values)==1 for values in fields.values()),"knowledge-view-language-invalid")
            chosen, target = fields["language"][0], fields["return"][0]
            url = urlsplit(target)
            require(chosen in ("auto","ko","en") and len(target)<=4096 and not target.startswith("//")
                    and not url.scheme and not url.netloc and url.path in ("/","/source","/scope")
                    and not any(ord(char)<32 or ord(char)==127 or char=="\\" for char in target),
                    "knowledge-view-language-invalid")
            value = "" if chosen=="auto" else chosen
            cookie = f"{self.server.cookie_name}_language={chosen}; Path=/; HttpOnly; SameSite=Strict"
            if "ticket" not in fields:
                return self.respond(303, **{"Location":target,"Set-Cookie":cookie})
            ticket, query = fields["ticket"][0], fields["q"][0]
            self.server.search_query(query)
            require(url.path=="/scope" and self.server.scope_manager is not None,
                    "knowledge-view-language-invalid")
            with self.server.lookup_lock:
                item = self.server.scope_previews.get(ticket)
                require(item is not None,"knowledge-view-language-invalid")
            from .ui_language import ui_language, ui_scope

            with ui_scope(self.server.ui_home):
                _view.set((value,target,value or ui_language()))
            self.language_cookie = cookie
            return self.scope_page(preview=item,ticket=ticket,query=query)
        except (ValueError,RecordError,UnicodeError):
            return self.respond(400, text("표시 언어를 변경할 수 없습니다.", "The display language could not be changed."))
    def setup(self):
        self.request.settimeout(3)
        super().setup()
        self.socket_deadline = self.start_deadline(_REQUEST_INPUT_SECONDS)

    def finish(self):
        self.socket_deadline.cancel()
        super().finish()

    def start_deadline(self, seconds):
        deadline = threading.Timer(seconds, self.end_request)
        deadline.daemon = True
        deadline.start()
        return deadline

    def end_request(self):
        try:
            self.request.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def browser_checkpoint(self):
        now = monotonic()
        if now < self.next_browser_check:
            return
        self.next_browser_check = now + .025
        try:
            if not select([self.connection], [], [], 0)[0] or self.connection.recv(1, socket.MSG_PEEK):
                return
        except (OSError, ValueError):
            pass
        raise BrowserDisconnected

    def allow_query_response(self):
        # Continue to bound every socket read and write. Only authenticated
        # lookups with parsed input get time to verify the installed runtime.
        self.socket_deadline.cancel()
        self.socket_deadline = self.start_deadline(_QUERY_RESPONSE_SECONDS)

    def log_message(self, *args):
        pass

    def send_error(self, code, message=None, explain=None):
        self.respond(code, text("요청을 처리할 수 없습니다.", "The request could not be processed."))

    def respond(self, code, content="", media="text/plain", **headers):
        data = content.encode("utf-8")
        self.send_response(code)
        for name, value in {
            "Content-Type": media + "; charset=utf-8",
            "Content-Length": str(len(data)),
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Connection": "close",
            **({"Set-Cookie":self.language_cookie} if hasattr(self,"language_cookie") else {}),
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
        from .knowledge_ui import _view

        previous = self.display_language()
        try:
            return self.get_view()
        finally:
            _view.reset(previous)

    def get_view(self):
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
        if url.path == "/search/access" and not url.query and server.scope_manager is not None:
            self.allow_query_response()
            return self.search_access()
        if url.path == "/style.css":
            return self.respond(200, STYLE + knowledge_reader.STYLE + knowledge_decisions.STYLE
                                + knowledge_journey_view.STYLE + knowledge_continue_view.STYLE, "text/css")
        if url.path == "/reader.js" and not url.query:
            return self.respond(200, knowledge_reader.SCRIPT, "text/javascript")
        if url.path == "/continue.js" and not url.query and server.continuation_namespace:
            return self.respond(200, knowledge_continue_view.SCRIPT, "text/javascript")
        if url.path == "/scope" and server.scope_manager is not None:
            try:
                query = parse_qs(url.query,max_num_fields=1,errors="strict").get("q",[""])[0]
                server.search_query(query)
            except (ValueError,RecordError):
                return self.query_error("knowledge-query-expired")
            self.allow_query_response()
            return self.scope_page(query=query)
        if url.path == "/stop":
            return self.respond(405)
        if url.path not in {"/", "/api/search", "/source", "/api/source"}:
            return self.respond(404)
        query = ""
        try:
            parameters = parse_qs(url.query, max_num_fields=7, keep_blank_values=True, errors="strict")
            route_query = parameters.get("q", [""])[0]
            query = server.search_query(route_query)
            selected_scope = parameters.get("scope", [""])[0]
            document_page = int(parameters.get("page", ["1"])[0])
            scan_from = int(parameters.get("from", ["0"])[0])
            cursor = parameters.get("accepted_after", [None])[0]
            anchor = parameters.get("back", [None])[0]
            require(anchor is None or re.fullmatch(r"result-(?:[0-9a-f]{24}|[0-9]{1,2}-[0-9]{1,3})",anchor),"knowledge-source-not-found")
            self.allow_query_response()
            with server.state:
                server.last = monotonic()
            from .knowledge import access_stamp, portal_read, read_checkpoint
            deadline = monotonic() + _QUERY_RESPONSE_SECONDS - 2
            browser = (url.path in ("/","/source") and
                       (self.headers.get("Sec-Fetch-Mode")=="navigate" or self.headers.get("X-Colvia-Read")=="1"))
            self.next_browser_check = 0
            with server.lookup_lock:
                opening_source = url.path.endswith("/source")
                identifier = parameters.get("id", [""])[0] if opening_source else None
                search_window = bool(query) and not opening_source
                with portal_read(deadline, scope=selected_scope if search_window else "",
                                 search_window=search_window, scan_from=scan_from if search_window else 0,
                                 folder_index=server.folder_index, source=identifier,
                                 checkpoint=self.browser_checkpoint if browser else None):
                    read_checkpoint()
                    snapshot = server.get_snapshot()
                    scope_rows = []
                    first_acceptance_page = None
                    show_scope = server.scope_manager and url.path == "/"
                    if show_scope:
                        if not query and cursor is None and selected_scope in ("", "work"):
                            scope_rows, first_acceptance_page = snapshot.scope_rows_and_acceptance()
                        else:
                            scope_rows = snapshot.scope_rows()
                    if opening_source:
                        value = snapshot.open(identifier, document=True) if url.path == "/source" else snapshot.open(identifier)
                    else:
                        if selected_scope and snapshot.selected_scope != selected_scope:
                            snapshot.filter_scope(selected_scope)
                        value = snapshot.lookup(query, accepted_cursor=cursor, page=document_page,
                                                _first_acceptance_page=first_acceptance_page,decision_view=url.path=="/")
                    read_checkpoint()
            if url.path.startswith("/api/"):
                return self.respond(200, json.dumps(value, ensure_ascii=True), "application/json")
            fragment = ("#passage" if url.path=="/source" and value.get("location") else
                        "#" + anchor if url.path=="/" and anchor else "")
            self.display_route(self.path+fragment)
            access = access_stamp(snapshot.profile_bytes,snapshot.boundary) if server.scope_manager is not None else ""
            content = (source_page(value, query, document_page, cursor, anchor, selected_scope, scan_from,
                                   continuation=server.continuation_namespace, route_query=route_query, access=access) if url.path == "/source"
                       else page(value, server.name, scope_rows=scope_rows, scope_manager=server.scope_manager is not None,
                                 selected_scope=selected_scope,back_anchor=anchor,
                                 continuation=server.continuation_namespace, route_query=route_query,
                                 access=access))
            # Keep the browser's form Origin on same-origin POSTs. Bootstrap and
            # every non-HTML response still use no-referrer.
            return self.respond(200, content, "text/html", **{"Referrer-Policy": "same-origin"})
        except BrowserDisconnected:
            return
        except (OSError, RecordError) as exc:
            code = exc.code if isinstance(exc, RecordError) else "knowledge-unavailable"
            if url.path.startswith("/api/"):
                body = {"error": code}
                if code == PROTECTION_UNAVAILABLE:
                    body["message"] = protection_message(text)
                return self.respond(409, json.dumps(body), "application/json")
            if code in ("knowledge-query-invalid", "knowledge-query-expired"):
                return self.query_error(code)
            if url.path=="/source":
                unavailable = {"status":code, "title":text("원문 확인 필요","Check the source")}
                return self.respond(409,source_page(unavailable, query, document_page, cursor,
                                                    anchor, selected_scope,scan_from,route_query=route_query),
                                    "text/html", **{"Referrer-Policy":"same-origin"})
            back = search_url(route_query)
            message = text("문서나 연결이 변경됐을 수 있습니다. 다시 검색해 현재 출처를 확인하세요.",
                           "A document or link may have changed. Search again to check the current source.")
            if code == PROTECTION_UNAVAILABLE:
                message = protection_message(text)
            return self.respond(409,shell(brand() + text('<h1>조회 확인이 필요합니다</h1>'
                                f'<p class="state-note">{message}</p>'
                                f'<p class="lead"><a class="button" href="{back}">검색으로 돌아가기</a></p>', '<h1>The search needs your attention</h1>'
                                f'<p class="state-note">{message}</p>'
                                f'<p class="lead"><a class="button" href="{back}">Back to search</a></p>')),"text/html")
        except (UnicodeError, ValueError):
            return self.respond(400)
        except Exception:
            return self.respond(500, text("포털 조회를 완료하지 못했습니다.", "The portal could not complete the search."))

    def search_access(self):
        from .knowledge import access_stamp
        from .knowledge_protection import ProtectedSources

        manager = self.server.scope_manager
        try:
            with self.server.lookup_lock:
                _,_,profile,_ = manager.context()
                boundary = ProtectedSources(manager.entry.home.root, manager.entry.home.files)
            return self.respond(200,json.dumps({"access":access_stamp(profile,boundary)}),"application/json")
        except (OSError,RecordError) as error:
            if isinstance(error,RecordError) and error.code == PROTECTION_UNAVAILABLE:
                body = {"error":error.code,"message":protection_message(text)}
                return self.respond(409,json.dumps(body),"application/json")
            return self.respond(409)

    def query_error(self, code, *, query="", scope="", status=400):
        body = (brand() + f'<h1>{escape(self.server.name)}</h1>'
                + search_form(query,scope,focus=True,problem=search_problem(code)))
        self.display_route("/")
        return self.respond(status,shell(body,reader=True),"text/html",**{"Referrer-Policy":"same-origin"})

    def query_post(self):
        query = scope = ""
        invalid = "knowledge-query-invalid"
        try:
            lengths = self.headers.get_all("Content-Length") or []
            require(len(lengths)==1 and lengths[0].isdigit() and 0<int(lengths[0])
                    and not self.headers.get_all("Transfer-Encoding") and len(str(self.headers))<=8192
                    and self.headers.get_content_type()=="application/x-www-form-urlencoded",invalid)
            require(int(lengths[0])<=_SEARCH_FORM_BYTES,"knowledge-query-size")
            form = parse_qs(self.rfile.read(int(lengths[0])).decode("utf-8"),max_num_fields=2,
                            errors="strict",keep_blank_values=True)
            require("q" in form and set(form)<={"q","scope"} and all(len(values)==1 for values in form.values()),invalid)
            requested_scope = form.get("scope", [""])[0]
            require(len(requested_scope)<=128,invalid)
            scope = requested_scope
            query = form["q"][0].replace("\r\n","\n").replace("\r","\n")
            require(query.strip(),"knowledge-query-empty")
        except (ValueError,OSError) as error:
            code = error.code if isinstance(error,RecordError) else invalid
            return self.query_error(code,query=query,scope=scope)
        try:
            route = self.server.route_query(query)
        except RecordError as error:
            if error.code=="knowledge-query-invalid":
                return self.query_error("knowledge-query-size",query=query,scope=scope)
            return self.query_error(error.code,query=query,scope=scope,status=503)
        except OSError:
            return self.query_error("knowledge-query-unavailable",query=query,scope=scope,status=503)
        state = {"q":route}
        if scope:
            state["scope"] = scope
        return self.respond(303, **{"Location":"/?"+urlencode(state)})

    def scope_page(self, **state):
        from .knowledge_scope_view import manage_page
        server = self.server
        with server.state:
            server.last = monotonic()
            preferred = server.scope_hints or ()
        self.display_route("/scope?" + urlencode({"q":state["query"]}) if state.get("query") else "/scope")
        try:
            content = manage_page(server.scope_manager.view(preferred),project_name=server.name,**state)
            return self.respond(200,content,"text/html",**{"Referrer-Policy":"same-origin"})
        except (OSError,RecordError) as error:
            back = search_url(state.get("query",""))
            message = (protection_message(text) if isinstance(error,RecordError) and error.code == PROTECTION_UNAVAILABLE
                       else text("프로젝트 연결과 파일 위치를 확인한 뒤 다시 열어 주세요.",
                                 "Check the project connection and file location, then try again."))
            return self.respond(409,shell(brand() + text('<h1>검색 범위를 열 수 없습니다</h1>'
                                f'<p class="state-note">{message}</p>'
                                f'<p class="lead"><a class="button" href="{back}">검색으로 돌아가기</a></p>', '<h1>The search scope could not be opened</h1>'
                                f'<p class="state-note">{message}</p>'
                                f'<p class="lead"><a class="button" href="{back}">Back to search</a></p>')),"text/html")

    def scope_retry(self, draft, code):
        if not draft:
            return {}
        path = draft["path"]
        if not path and draft["operation"]=="exclude" and len(draft["choices"])==1:
            path = draft["choices"][0]
        return dict(draft,path=self.server.scope_manager.retry_path(path,code))

    def store_scope_preview(self, preview, *, replaces=None):
        size = len(preview["before"] or b"") + len(json.dumps({key:value for key,value in preview.items()
                                                             if key!="before"}))
        return self.server.scope_previews.put(preview,size,replaces=replaces)

    def scope_post(self):
        server = self.server
        if self.headers.get_all("Transfer-Encoding") or len(str(self.headers)) > 8192:
            return self.respond(400)
        query = ""
        draft = {}
        try:
            lengths = self.headers.get_all("Content-Length") or []
            require(len(lengths)==1 and lengths[0].isdigit() and 0<int(lengths[0]),"knowledge-scope-invalid")
            require(int(lengths[0])<=_SCOPE_FORM_BYTES,"knowledge-scope-form-size")
            require(self.headers.get_content_type()=="application/x-www-form-urlencoded","knowledge-scope-invalid")
            form = parse_qs(self.rfile.read(int(lengths[0])).decode("utf-8"),
                            max_num_fields=_SCOPE_FORM_BYTES//4,errors="strict",keep_blank_values=True)
            self.allow_query_response()
            queries = form.pop("q",[""])
            require(len(queries)==1,"knowledge-query-invalid")
            server.search_query(queries[0])
            query = queries[0]
            if self.path == "/scope/preview":
                formats = form.pop("format",[])
                paths = form.pop("path",[])
                choices = form.pop("choice",[])
                require(set(form)=={"operation"} and len(form["operation"])==1 and len(paths)<=1
                        and len(formats)<=2,"knowledge-scope-invalid")
                operation = form["operation"][0]
                typed_path = paths[0] if paths else ""
                if operation in ("add","add-external","exclude"):
                    typed = bool(typed_path.strip()) or bool(paths and operation=="exclude") or not choices
                    draft = dict(operation=operation,path=typed_path,typed=typed,choices=choices,formats=formats)
                require(not paths or operation in ("add","add-external","exclude"),"knowledge-scope-invalid")
                selection = [value for value in choices + paths if value.strip()]
                require(operation=="add" or len(selection)<=1,"knowledge-scope-invalid")
                with server.lookup_lock:
                    preview = server.scope_manager.preview(operation,selection,formats)
                    if preview["operation"]=="later":
                        server.scope_manager.apply(preview)
                        return self.respond(303, **{"Location":"/?" + urlencode({"q":query}) if query else "/"})
                    preview["previous_pages"] = ()
                    preview["draft"] = draft
                    ticket = self.store_scope_preview(preview)
                return self.scope_page(preview=preview,ticket=ticket,query=query)
            fields = {"ticket","direction"} if self.path=="/scope/preview-page" else {"ticket"}
            require(set(form)==fields and all(len(values)==1 for values in form.values()),"knowledge-scope-invalid")
            ticket = form["ticket"][0]
            if self.path=="/scope/cancel":
                with server.lookup_lock:
                    selected = server.scope_previews.take(ticket)
                if selected is not None:
                    draft = self.scope_retry(selected.get("draft",{}),"")
                return self.scope_page(cancelled=True,query=query,draft=draft)
            with server.lookup_lock:
                if self.path=="/scope/commit":
                    selected = server.scope_previews.take(ticket)
                    require(selected is not None,"knowledge-selection-stale")
                    draft = dict(selected.get("draft",{}))
                    server.scope_manager.apply(selected)
                else:
                    current = server.scope_previews.get(ticket)
                    require(current is not None,"knowledge-selection-stale")
                    previous = current["previous_pages"]
                    direction = form["direction"][0]
                    if direction=="previous":
                        require(bool(previous),"knowledge-scope-invalid")
                        start,previous = previous[-1],previous[:-1]
                    else:
                        start = current["folder_preview_next"]
                        require(direction=="next" and start is not None,"knowledge-scope-invalid")
                        previous = (*previous,current["folder_preview_from"])
                    preview = server.scope_manager.preview(current["operation"],current["choices"],
                                                           current["data"]["formats"],preview_from=start)
                    require(preview["before"]==current["before"],"knowledge-selection-stale")
                    preview["previous_pages"] = previous
                    preview["draft"] = current.get("draft",{})
                    ticket = self.store_scope_preview(preview,replaces=ticket)
            if self.path=="/scope/commit":
                return self.scope_page(applied=selected["operation"],query=query)
            return self.scope_page(preview=preview,ticket=ticket,query=query)
        except (OSError,RecordError,ValueError,UnicodeError) as error:
            if isinstance(error,RecordError):
                code = error.code
            elif isinstance(error,PermissionError):
                code = "knowledge-scope-permission-denied"
            elif isinstance(error,OSError) and draft:
                code = "knowledge-selection-folder-unavailable"
            else:
                code = "scope-stale"
            return self.scope_page(error=code,query=query,draft=self.scope_retry(draft,code))

    def continue_post(self, action):
        server = self.server
        if self.headers.get("Sec-Fetch-Site") not in (None,"same-origin") or not server.continuation_namespace:
            return self.respond(403)
        try:
            lengths = self.headers.get_all("Content-Length") or []
            require(len(lengths)==1 and lengths[0].isdigit() and 0<int(lengths[0])<=98304
                    and not self.headers.get_all("Transfer-Encoding") and len(str(self.headers))<=8192
                    and self.headers.get_content_type()=="application/json","knowledge-continue-invalid")
            data = json.loads(self.rfile.read(int(lengths[0])).decode("utf-8"))
            key = "ids" if action=="preview" else "ticket"
            optional = {"surroundings","replaces"} if action=="preview" else set()
            require(type(data) is dict and key in data and set(data)-{key}<=optional,"knowledge-continue-invalid")
            self.allow_query_response()
            with server.lookup_lock:
                require(not server.done.is_set(),"knowledge-continue-stale")
                now = monotonic()
                with server.state:
                    require(now-server.last<server.idle,"knowledge-continue-stale")
                    server.last = now
                if action=="preview":
                    ids = data[key]
                    require(type(ids) is list, "knowledge-continue-invalid")
                    ids = [dict(item,query=server.search_query(item["query"]))
                           if type(item) is dict and isinstance(item.get("query"),str) else item for item in ids]
                    reply = server.continuation.preview(server.scope_manager,ids,data.get("surroundings",False),
                                                        replaces=data.get("replaces"))
                elif action=="confirm":
                    reply = server.continuation.confirm(server.scope_manager,data[key])
                else:
                    reply = server.continuation.cancel(data[key])
            return self.respond(200,json.dumps(reply,ensure_ascii=True),"application/json")
        except (OSError,RecordError,ValueError,UnicodeError,RecursionError) as error:
            status = {"knowledge-continue-read-limited":"read-limited",
                      "knowledge-preview-capacity":"preview-capacity"}.get(str(error),"selection-unavailable")
            body = {"status":status}
            if isinstance(error,RecordError) and error.code == PROTECTION_UNAVAILABLE:
                body["message"] = protection_message(text)
            elif isinstance(error,RecordError) and error.code == "knowledge-pseudonym-local-only":
                body["message"] = pseudonym_local_only()
            elif isinstance(error,RecordError) and error.code == "knowledge-continue-excerpt-too-large":
                body["message"] = text("선택한 내용이 너무 깁니다. 한 문장씩 선택하거나 앞뒤 문장을 빼고 다시 확인하세요.",
                                       "The selection is too long. Select one sentence or leave out the surrounding text.")
            elif isinstance(error,RecordError) and error.code == "knowledge-continue-selection-invalid":
                body["message"] = text("복사할 구절을 확인할 수 없습니다. 같은 구절은 한 번만 고르고 다시 확인하세요.",
                                       "This selection could not be checked. Select each passage once and review it again.")
            elif isinstance(error,RecordError) and error.code == "knowledge-large-local-only":
                body["message"] = text("이 파일은 채팅 발췌 검사 범위를 넘습니다. 포털에서 전체를 읽고 공유할 수 있는 요지만 정리하세요.",
                                       "This file exceeds the chat excerpt checks. Read the full source in the portal and summarize only what you can share.")
            return self.respond(409,json.dumps(body),"application/json")

    def unsupported(self):
        return self.respond(405)

    do_HEAD = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_TRACE = unsupported

    def do_POST(self):
        from .knowledge_ui import _view

        previous = self.display_language()
        try:
            return self.post_view()
        finally:
            _view.reset(previous)

    def post_view(self):
        if not self.authorized_host() or not self.authorized_session() or self.headers.get_all("Origin") != [self.server.origin]:
            return self.respond(403)
        if self.path == "/view-language":
            if self.headers.get("Sec-Fetch-Site") not in (None,"same-origin"):
                return self.respond(403)
            return self.language_post()
        if self.path == "/search":
            if self.headers.get("Sec-Fetch-Site") not in (None,"same-origin"):
                return self.respond(403)
            return self.query_post()
        if self.path == "/activity":
            if (self.headers.get("Sec-Fetch-Site") not in (None,"same-origin") or
                    self.headers.get_all("Content-Length") not in (None,["0"]) or
                    self.headers.get_all("Transfer-Encoding") or len(str(self.headers))>8192):
                return self.respond(403)
            with self.server.state:
                if self.server.done.is_set():
                    return self.respond(410)
                self.server.last = monotonic()
            return self.respond(204)
        if self.path in ("/continue/preview","/continue/confirm","/continue/cancel"):
            return self.continue_post(self.path.rsplit("/",1)[-1])
        if self.path in ("/scope/preview","/scope/preview-page","/scope/commit","/scope/cancel") and self.server.scope_manager is not None:
            if self.headers.get("Sec-Fetch-Site") not in (None,"same-origin"):
                return self.respond(403)
            return self.scope_post()
        if self.path != "/stop":
            return self.respond(405)
        if (self.headers.get_all("Content-Length") not in (None, ["0"]) or
                self.headers.get_all("Transfer-Encoding") or len(str(self.headers)) > 8192):
            return self.respond(400)
        self.respond(200, closed_page(), "text/html",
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


def serve(get_snapshot, name, *, launch=open_browser, notify=lambda _: None, idle=_IDLE_SECONDS, lifetime=None,
          scope_manager=None, ui_home=None):
    with Portal(get_snapshot, name, idle=idle, lifetime=lifetime,scope_manager=scope_manager,ui_home=ui_home) as portal:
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
