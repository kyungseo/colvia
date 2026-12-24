"""Render verified local Markdown as inert HTML."""
import re
from html import escape

from .knowledge_relations import acceptance_note
from .knowledge_ui import text

HEADING = re.compile(r"^(#{1,6})\s+(.+)$")
ITEM = re.compile(r"^\s*(?:([-*+])|(\d+)[.)])\s+(.+)$")
FENCE = re.compile(r"^\s*(\x60{3,}|~{3,})(.*)$")
TABLE_RULE = re.compile(r":?-{3,}:?")
INLINE_CODE = re.compile(r"\x60([^\x60]+)\x60")


def inline(line):
    return "".join("<code>" + escape(value) + "</code>" if index % 2 else escape(value)
                   for index, value in enumerate(INLINE_CODE.split(line)))


def cells(line):
    return [value.strip() for value in line.strip().strip("|").split("|")]


def document_view(body, marks, current, *, plain=False):
    rendered = []
    lines = body.splitlines()
    format_text = escape if plain else inline

    def decorate(line, number, *, document=True):
        if document and (note := acceptance_note(line)):
            line = line[:note.start()].rstrip()
        if number not in marks:
            return format_text(line)
        match = marks[number]
        start = line.find(match) if match else -1
        anchor = ' id="passage"' if number == current else f' id="line-{number}"'
        if start >= 0:
            return (format_text(line[:start]) + f'<mark{anchor} tabindex="-1">' + escape(match)
                    + '</mark>' + format_text(line[start + len(match):]))
        return f'<mark{anchor} tabindex="-1">' + format_text(line) + "</mark>"

    if plain:
        return "<pre>"+"\n".join(decorate(line,number,document=False) for number,line in enumerate(lines,1))+"</pre>"

    i = 0
    while i < len(lines):
        if fence := FENCE.match(lines[i]):
            end = i + 1
            while end < len(lines):
                candidate = FENCE.match(lines[end])
                if (candidate and candidate[1][0] == fence[1][0]
                        and len(candidate[1]) >= len(fence[1]) and not candidate[2].strip()):
                    break
                end += 1
            chunks = [decorate(lines[index], index + 1, document=False) if index + 1 in marks else escape(lines[index])
                      for index in range(i + 1, end)]
            rendered.append("<pre><code>" + "\n".join(chunks) + "</code></pre>")
            i = end + 1
        elif heading := HEADING.match(lines[i]):
            level = min(len(heading[1]) + 1, 6)
            rendered.append(f"<h{level}>" + decorate(heading[2], i + 1) + f"</h{level}>")
            i += 1
        elif (i + 1 < len(lines) and "|" in lines[i] and "|" in lines[i + 1]
                and all(TABLE_RULE.fullmatch(value) for value in cells(lines[i + 1]))):
            headers = cells(lines[i])
            if not headers:
                headers = [""]
            rendered.append('<div class="table-scroll"><table><thead><tr>' +
                            "".join('<th scope="col">' + (decorate(value, i+1) if index == 0 else inline(value)) +
                                    "</th>" for index, value in enumerate(headers)) + "</tr></thead><tbody>")
            end = i + 2
            while end < len(lines) and "|" in lines[end] and lines[end].strip():
                row = cells(lines[end])
                column = next((idx for idx, value in enumerate(row)
                               if marks.get(end+1) and marks[end+1] in value), 0)
                rendered.append("<tr>" + "".join("<td>" + (decorate(value, end+1) if idx == column else inline(value))
                                               + "</td>" for idx, value in enumerate(row)) + "</tr>")
                end += 1
            rendered.append("</tbody></table></div>")
            i = end
        elif item := ITEM.match(lines[i]):
            tag = "ol" if item[2] else "ul"
            rendered.append(f"<{tag}>")
            while item and ("ol" if item[2] else "ul") == tag:
                rendered.append("<li>" + decorate(item[3], i + 1) + "</li>")
                i += 1
                item = ITEM.match(lines[i]) if i < len(lines) else None
            rendered.append(f"</{tag}>")
        elif lines[i].strip():
            rendered.append("<p>" + decorate(lines[i], i + 1) + "</p>")
            i += 1
        else:
            i += 1
    return "".join(rendered)


def navigation(marks, *, windowed=False):
    if not marks:
        return ""
    previous = text("이전 일치", "Previous match")
    following = text("다음 일치", "Next match")
    count_english = f"{len(marks)} matching " + ("line" if len(marks)==1 else "lines")
    count = (text(f"이 구간의 일치 위치 {len(marks)}개", count_english+" in this section") if windowed else
             text(f"일치 위치 {len(marks)}개", count_english))
    return ('<nav class="match-nav" aria-label="' + text("문서 내 검색", "Matches in document") + '">'
            f'<button type="button" data-match-step="-1">{previous}</button>'
            f'<button type="button" data-match-step="1">{following}</button> <span>{count}</span></nav>')


STYLE = """
.knowledge-checking :is(.search-results, #source-reader, #continue-dialog) { visibility: hidden; }
.knowledge-split, .reader-pane { min-width: 0; }
.reader-pane[hidden], .split-back[hidden] { display: none; }
.reader-pane { border: 1px solid var(--line); border-radius: .85rem; padding: 1.25rem; }
.reader-pane header h1 { font-size: 1.45rem; }
.reader-pane .reader-header { position: sticky; top: 0; z-index: 3; padding: .6rem 0; flex-wrap: wrap; gap: .3rem;
  background: var(--paper, #fff); border-bottom: 1px solid var(--line); }
.reader-actions { display: flex; flex-wrap: wrap; gap: .5rem; }
.reader-links { margin-block: .85rem; }
.document-body { overflow-wrap: anywhere; }
.document-body mark { scroll-margin-block: 5rem; }
.document-body p { white-space: pre-wrap; margin-block: .55rem; }
.document-body h2, .document-body h3 { margin-top: 1.65rem; }
.document-body pre { white-space: pre; overflow: auto; }
.document-body .table-scroll { overflow-x: auto; }
.document-body table { width: 100%; border-collapse: collapse; }
.document-body th, .document-body td { padding: .45rem .6rem; text-align: start; border: 1px solid var(--line); }
.match-nav { flex: 1 0 100%; background: var(--paper, #fff); display: flex; flex-wrap: wrap;
  align-items: center; gap: .5rem; padding-block: .55rem; z-index: 2; }
@media (min-width: 70rem) {
  main.reading { width: min(96vw, 112rem); }
  .reading .knowledge-split { display: grid; grid-template-columns: minmax(18rem, .7fr) minmax(0, 1fr);
    align-items: start; gap: 1.2rem; }
  .reading .search-results, .reading .reader-pane { max-height: 78vh; overflow: auto; }
  .reading .reader-pane { padding-top: 0; }
}
@media (max-width: 69.999rem) {
  .reading .search-results { display: none; }
}
"""

SCRIPT = r"""
(() => {
  const root = document.querySelector('main');
  const list = document.querySelector('.search-results');
  const panel = document.querySelector('.reader-pane');
  const live = document.querySelector('.reader-status');
  const query = document.querySelector('#query');
  const progress = document.querySelector('.search-progress');
  const readHeaders = {'X-Colvia-Read':'1'};
  let origin, sourceRead, activeMatch, searchRead, searchTimer;
  let searchScroll = 0;
  let back = [];
  let accessCheck = 0;
  let accessRead, suspended = false, resuming = false, lostFocus = false;

  // Reading and navigating locally keep the live listener available.
  let lastActivity = -Infinity;
  function activity() {
    if (document.hidden || performance.now() - lastActivity < 30000) return;
    lastActivity = performance.now();
    fetch('/activity', {method:'POST', credentials:'same-origin'}).catch(() => {});
  }
  for (const event of ['scroll', 'pointerdown', 'keydown', 'visibilitychange']) {
    document.addEventListener(event, activity, {capture:true, passive:true});
  }
  window.addEventListener('focus', activity);

  function focusMatch(view, initial) {
    activeMatch = initial;
    view.querySelector('[data-active-match]')?.removeAttribute('data-active-match');
    initial?.setAttribute('data-active-match', '');
    view.dispatchEvent(new Event('colvia-reader-match', {bubbles:true}));
    const target = initial || view.querySelector('h1');
    if (!target) return;
    target.focus({preventScroll: true});
    target.scrollIntoView({block: initial ? 'center' : 'start'});
  }

  function stopSearch() {
    window.clearTimeout(searchTimer);
    searchRead?.abort();
    searchRead = null;
  }

  function showRefresh(url, unavailable = '') {
    stopSearch();
    if (!list) return;
    list.replaceChildren();
    const note = document.createElement('p');
    if (unavailable) {
      note.textContent = unavailable;
      progress.replaceChildren(note);
      return;
    }
    note.append(live.dataset.refresh, ' ');
    const again = document.createElement('a');
    const fresh = new URL(url,location.origin);
    for (const key of ['from','page','accepted_after','back']) fresh.searchParams.delete(key);
    fresh.hash = '';
    again.href = fresh;
    again.textContent = live.dataset.searchAgain;
    note.append(again);
    progress.replaceChildren(note);
  }

  function currentAccess() {
    if (!accessRead) {
      accessRead = fetch('/search/access', {cache:'no-store'})
        .then(response => response.json())
        .catch(() => ({}))
        .finally(() => { accessRead = null; });
    }
    return accessRead;
  }

  async function revealResults() {
    const check = ++accessCheck;
    const stamp = list.dataset.access;
    if (stamp && list.childElementCount) {
      list.hidden = true;
      const current = await currentAccess();
      if (check !== accessCheck) return;
      if (current.access !== stamp) {
        root.dispatchEvent(new Event('colvia-access-changed'));
        showRefresh(location.href, current.message);
      }
    }
    if (check !== accessCheck) return;
    list.hidden = false;
    window.scrollTo(0, searchScroll);
    if (origin?.isConnected) origin.focus({preventScroll:true});
    scheduleSearch();
  }

  async function showSource(url, {push, restore, previous} = {}) {
    stopSearch();
    if (sourceRead?.url === url) return;
    sourceRead?.abort();
    const request = new AbortController();
    request.url = url;
    sourceRead = request;
    live.textContent = live.dataset.loading;
    try {
      const response = await fetch(url, {signal:request.signal, cache:'no-store', headers:readHeaders});
      const html = new DOMParser().parseFromString(await response.text(), 'text/html');
      if (sourceRead !== request) return;
      const view = html.querySelector('#source-reader');
      if (!view) {
        live.textContent = live.dataset.unavailable;
        return;
      }
      const valid = !view.hasAttribute('data-source-unavailable');
      const card = origin?.closest('article');
      if (valid && card) {
        const related = [...card.querySelectorAll('a[href^="/source?"]')].filter(link =>
          !link.hash && link.href !== url);
        if (related.length) {
          const links = document.createElement('details');
          const heading = document.createElement('summary');
          heading.textContent = panel.dataset.related;
          links.append(heading, ...related.map(link => link.cloneNode(true)));
          links.className = 'reader-links';
          view.querySelector('header').after(links);
        }
      }
      if (push && previous) back.push(previous);
      panel.replaceChildren(view);
      if (back.length) view.querySelector('[data-reader-back]').hidden = false;
      root.classList.add('reading');
      panel.hidden = false;
      if (!valid) showRefresh(view.querySelector('[data-search-back]').href);
      if (push) history.pushState({reader:true}, '', url);
      focusMatch(view, view.querySelector('#passage'));
      if (restore) {
        panel.scrollTop = restore.scroll;
        window.scrollTo(0, restore.windowScroll);
      }
      live.textContent = '';
    } catch (error) {
      if (sourceRead === request && error.name !== 'AbortError') live.textContent = live.dataset.unavailable;
    } finally {
      if (sourceRead === request) sourceRead = null;
    }
  }

  document.addEventListener('click', event => {
    const control = event.target.closest('[data-match-step]');
    if (control) {
      const view = control.closest('#source-reader');
      const marks = [...view.querySelectorAll('.document-body mark')];
      if (!marks.length) return;
      const index = activeMatch ? marks.indexOf(activeMatch) : -1;
      const step = Number(control.dataset.matchStep);
      const next = index < 0 && step < 0 ? marks.length - 1 : (index + step + marks.length) % marks.length;
      focusMatch(view, marks[next]);
      return;
    }
    if (!panel || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const link = event.target.closest('a');
    if (!link) return;
    if (list.contains(link) && link.matches('[data-continue]')) {
      if (query.value !== query.defaultValue) return;
      event.preventDefault();
      window.clearTimeout(searchTimer);
      if (searchRead) searchRead.requested = true;
      else followSearch(link, true);
      return;
    }
    if (link.matches('[data-reader-back]')) {
      event.preventDefault();
      history.back();
      return;
    }
    if (link.matches('[data-search-back]') && panel.contains(link)) {
      event.preventDefault();
      history.go(-(back.length + 1));
      return;
    }
    if (link.pathname !== '/source' || link.origin !== location.origin) return;
    if (!list.contains(link) && !panel.contains(link)) return;
    event.preventDefault();
    let previous;
    if (!panel.hidden) {
      previous = {scroll:panel.scrollTop, windowScroll:window.scrollY};
    } else {
      origin = link;
      searchScroll = window.scrollY;
    }
    showSource(link.href, {push:true, previous});
  });

  window.addEventListener('popstate', event => {
    if (!panel) return;
    if (event.state?.reader) {
      showSource(location.href, {restore:back.pop()});
    } else if (sourceRead || !panel.hidden) {
      sourceRead?.abort();
      sourceRead = null;
      panel.hidden = true;
      panel.replaceChildren();
      root.classList.remove('reading');
      back = [];
      revealResults();
    }
  });

  function scheduleSearch(requested = false) {
    window.clearTimeout(searchTimer);
    const next = list?.querySelector('[data-continue]');
    if (next && !suspended && !document.hidden && panel.hidden && !list.hidden && !searchRead &&
        query.value === query.defaultValue && (requested || document.activeElement !== next)) {
      searchTimer = window.setTimeout(() => followSearch(next, requested), 0);
    }
  }

  async function followSearch(next, requested = false) {
    if (searchRead || suspended || document.hidden || !panel.hidden || !list.contains(next)) return;
    const request = new AbortController();
    request.requested = requested;
    searchRead = request;
    try {
      const response = await fetch(next.href, {cache:'no-store', signal:request.signal, headers:readHeaders});
      if (!response.ok) return;
      const html = new DOMParser().parseFromString(await response.text(), 'text/html');
      const results = html.querySelector('.search-results');
      const status = html.querySelector('.search-progress');
      if (searchRead !== request || !panel.hidden || !results || !status || !list.contains(next)) return;
      const focused = document.activeElement === next;
      list.dataset.access = results.dataset.access;
      list.replaceChildren(...results.childNodes);
      progress.replaceChildren(...status.childNodes);
      history.replaceState(null, '', next.href);
      searchRead = null;
      if (focused) (list.querySelector('[data-continue], a') || query).focus({preventScroll:true});
      scheduleSearch(request.requested);
    } catch (_) {
      // Keep the visible continuation link available for a retry.
    } finally {
      if (searchRead === request) searchRead = null;
    }
  }

  const searchProblem = document.querySelector('#search-problem');
  query?.addEventListener('input', () => {
    stopSearch();
    if (searchProblem && !searchProblem.hidden) {
      searchProblem.hidden = true;
      query.removeAttribute('aria-invalid');
      query.removeAttribute('aria-describedby');
    }
    if (query.value === query.defaultValue) scheduleSearch();
  });
  query?.form.addEventListener('submit', event => {
    stopSearch();
    const form = event.currentTarget;
    const limit = Number(form.dataset.transportLimit);
    if (!searchProblem || !limit) return;
    // Form submission uses CRLF before percent-encoding. At least one
    // transport byte is needed per input code unit.
    if (query.value.length <= limit) {
      const fields = new URLSearchParams();
      for (const [name, value] of new FormData(form)) {
        fields.append(name, value.replace(/\r\n|\r|\n/g, '\r\n'));
      }
      if (fields.toString().length <= limit) return;
    }
    event.preventDefault();
    searchProblem.textContent = form.dataset.transportError;
    searchProblem.hidden = false;
    query.setAttribute('aria-invalid','true');
    query.setAttribute('aria-describedby',searchProblem.id);
    query.focus();
  });
  function suspendTab() {
    if (suspended) return;
    suspended = true;
    stopSearch();
    root.classList.add('knowledge-checking');
  }

  async function resumeTab() {
    if (!suspended || resuming || document.hidden) return;
    resuming = true;
    try {
      const source = document.querySelector('#source-reader');
      const fromSource = source?.dataset.access;
      const fromList = list?.dataset.access;
      if (fromSource || fromList) {
        const {access: actual, message} = await currentAccess();
        if (document.hidden) return;
        const changedSource = fromSource && actual !== fromSource;
        const changedList = fromList && actual !== fromList;
        if (changedSource || changedList) {
          root.dispatchEvent(new Event('colvia-access-changed'));
          if (changedList) showRefresh(source?.querySelector('[data-search-back]')?.href || location.href,actual ? '' : message || live.dataset.reopen);
          if (changedSource) {
            const note = document.createElement('p');
            note.className = 'state-note';
            note.textContent = message || source.dataset.reopen;
            source.replaceWith(note);
            if (actual) location.reload();
          }
        }
      }
      suspended = false;
      root.classList.remove('knowledge-checking');
      scheduleSearch();
    } finally {
      resuming = false;
    }
  }

  window.addEventListener('pagehide', suspendTab);
  window.addEventListener('blur', () => { lostFocus = true; });
  window.addEventListener('focus', () => {
    if (lostFocus) suspendTab();
    lostFocus = false;
    resumeTab();
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) suspendTab();
    else resumeTab();
  });
  window.addEventListener('pageshow', event => {
    if (event.persisted) resumeTab();
  });
  scheduleSearch();
  activeMatch = document.querySelector('#passage');
  if (activeMatch) focusMatch(activeMatch.closest('#source-reader'), activeMatch);
})();
"""
