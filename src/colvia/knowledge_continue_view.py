"""Browser controls for deliberately copying selected evidence into a chat."""
from html import escape
from .knowledge_ui import text


def selection_hint():
    return text(
        '<p class="continue-hint" data-continue-hint>인용할 구절을 고르고 복사할 내용을 확인하세요. 한 구절에 여러 문장이 들어갈 수 있어요. 채팅에는 직접 붙여넣고 보내세요.</p>',
        '<p class="continue-hint" data-continue-hint>Select passages and review the text before copying. A passage can contain several sentences. Paste it into your chat and send it yourself.</p>')


def controls(tab_namespace):
    labels = {
        "select": text("구절 선택","Select passage"),
        "selected": text("구절 선택 해제","Deselect passage"),
        "selected-opening": text("원문 앞부분 선택 해제","Deselect opening excerpt"),
        "count": text("구절 {count}개 선택됨","{count} passages selected"),
        "count-one": text("구절 1개 선택됨","1 passage selected"),
        "size": text("복사할 내용 · 본문 {used}자","Text to copy · {used} excerpt characters"),
        "remaining": text("나머지 {count}개는 선택에 남습니다. 이 묶음을 먼저 복사하세요.",
                          "{count} more will stay selected. Copy this batch first."),
        "storage": text("이 브라우저에 선택을 저장하지 못했습니다. 다른 페이지로 이동하기 전에 이 화면에서 복사하세요.",
                        "The browser could not save your selection. Copy it from this page before navigating away."),
        "more": text("남은 구절 확인","Review remaining passages"),
        "opening": text("원문 앞부분 선택","Select the opening passage"),
        "omitted": text("일부 생략 · 이대로는 복사할 수 없어요. 더 짧은 문장을 선택하거나 앞뒤 문장을 빼세요.",
                        "Some text is missing. Choose a shorter sentence or leave out the surrounding text before copying."),
        "range": text("인용 범위", "Quote"),
        "sentence": text("{number}번째 문장", "Sentence {number}"),
        "whole": text("이 줄 전체", "Entire line"),
        "match": text("검색에 일치한 구절", "Matched passage"),
        "lines": text("{first}~{last}행", "lines {first}–{last}"),
        "expanded": text("강조한 구절과 함께 표시된 앞뒤 문장도 복사합니다.",
                         "The surrounding sentences shown with your highlighted selection will also be copied."),
        "capacity": text("열린 근거 미리보기가 많습니다. 쓰지 않는 미리보기를 닫은 뒤 다시 시도하세요.",
                         "Several large evidence previews are open. Close a preview you no longer need and try again."),
        "access": text("읽을 수 있는 자료가 달라졌어요. 새 검색 결과에서 구절을 다시 골라 주세요.",
                       "The available sources have changed. Search again and select the passages you need."),
        "unavailable": text("원문이나 권한이 달라졌거나 근거를 확인할 수 없습니다. 닫고 이전 선택을 해제한 뒤 원문을 다시 검색해 선택하세요.",
                            "A source or permission may have changed. Close this view, clear the old selection, then search for the source and select the new match."),
        "read-limited": text("근거 확인이 오래 걸렸습니다. 선택을 유지했습니다. 다시 시도하거나 근거를 나눠 복사하세요.",
                             "Checking the evidence took too long. Your selection is saved. Try again or copy fewer items at a time."),
        "copied": text("출처와 함께 복사했어요. 채팅에 붙여넣고 질문을 적어 보내세요.",
                       "Copied with sources. Paste into your chat, add your question, and send it yourself."),
        "manual": text("자동 복사를 할 수 없습니다. 아래 내용을 직접 복사하세요. 선택은 유지했습니다.",
                       "Automatic copy is unavailable. Copy the text below yourself. Your selection is still there."),
        "details": text("출처·판 상세", "Source and revision details"),
        "retry": text("다시 미리보기", "Preview again"),
        "close": text("닫기","Close"),
        "reselect": text("닫고 다시 선택","Close and reselect"),
        "revision":text("수락한 {revision}판","Accepted revision {revision}"),
        "line":text("{line}행","line {line}"),
        "version":text("문서 버전","Document version"),
        "location":text("출처","Source"),
    }
    attrs = " ".join(f'data-{key}="{escape(value,quote=True)}"' for key,value in labels.items())
    return (f'<section id="continue-shelf" data-namespace="{tab_namespace}" {attrs}>'
            +'<div id="continue-bar" hidden><span id="continue-count" role="status"></span>'
            +text('<button type="button" id="continue-clear">모두 선택 해제</button>',
                  '<button type="button" id="continue-clear">Clear all</button>')
            +text('<button type="button" id="continue-preview" class="primary">복사할 내용 확인</button>',
                  '<button type="button" id="continue-preview" class="primary">Review text to copy</button>')
            +'</div><p id="continue-status" role="status"></p><p id="continue-copy-note"></p></section>'
            +'<dialog id="continue-dialog" aria-labelledby="continue-title">'
            +text('<h2 id="continue-title">채팅에 붙여넣을 내용 확인</h2>',
                  '<h2 id="continue-title">Review what to paste into chat</h2>')
            +'<div id="continue-review-options">'
            +text('<p>복사할 근거를 확인하세요. 복사 직전에 원문과 권한을 다시 확인합니다. 전송한 내용은 포털에서 지울 수 없습니다.</p>',
                  '<p>Review the evidence you want to copy. Colvia rechecks sources and permissions when you copy. The portal cannot remove a message you send in a chat.</p>')
            +text('<label><input type="checkbox" id="continue-context"> 앞뒤 문장 포함</label>',
                  '<label><input type="checkbox" id="continue-context"> Include adjacent sentences</label>')
            +'</div><p id="continue-size" aria-live="polite"></p><p id="continue-remaining"></p>'
            +text('<div id="continue-items" tabindex="0" role="region" aria-label="선택한 구절"></div>',
                  '<div id="continue-items" tabindex="0" role="region" aria-label="Selected passages"></div>')
            +'<p id="continue-dialog-status" role="status"></p>'
            +text('<label for="continue-manual" id="continue-manual-label" hidden>복사할 발췌</label>',
                  '<label for="continue-manual" id="continue-manual-label" hidden>Excerpts to copy</label>')
            +'<textarea id="continue-manual" rows="8" readonly hidden></textarea><div class="continue-actions">'
            +text('<button type="button" id="continue-retry" class="primary" hidden>다시 미리보기</button>',
                  '<button type="button" id="continue-retry" class="primary" hidden>Preview again</button>')
            +text('<button type="button" id="continue-manual-done" class="primary" hidden>복사했어요. 이 묶음 비우기</button>',
                  '<button type="button" id="continue-manual-done" class="primary" hidden>I copied this batch. Clear it</button>')
            +text('<button type="button" id="continue-confirm" class="primary">출처와 함께 복사</button> '
                  '<button type="button" id="continue-cancel">닫기</button>',
                  '<button type="button" id="continue-confirm" class="primary">Copy with sources</button> '
                  '<button type="button" id="continue-cancel">Close</button>')
            +'</div>'
            +text('<p id="continue-help" hidden>클립보드는 다른 앱이나 기기와 공유될 수 있어요. 복사해도 채팅에 보내거나 에이전트에 발췌를 허용하지 않습니다.</p>',
                  '<p id="continue-help" hidden>Other apps or devices may share your clipboard. Copying does not send a chat message or grant agent access to excerpts.</p>')
            +'</dialog>')


STYLE = """
:root { scroll-padding-block-end: calc(var(--continue-height, 0px) + .5rem); }
body { padding-block-end: var(--continue-height, 0px); }
#continue-shelf { position: fixed; z-index: 5; inset: auto 0 0; background: var(--surface); }
#continue-bar, #continue-status:not(:empty), #continue-copy-note:not(:empty) {
  border-block-start: 1px solid var(--line); padding: .55rem max(.75rem, env(safe-area-inset-right))
    max(.55rem, env(safe-area-inset-bottom)) max(.75rem, env(safe-area-inset-left)); }
#continue-bar { display: flex; justify-content: center; align-items: center; flex-wrap: wrap; gap: .4rem .7rem; }
#continue-count { font-weight: 700; }
#continue-status, #continue-copy-note { text-align: center; color: var(--dim); }
#continue-shelf [hidden], #continue-dialog [hidden], [data-continue-hint][hidden] { display: none; }
#continue-status:empty, #continue-dialog-status:empty, #continue-copy-note:empty { display: none; }
.continue-hint { color: var(--dim); margin-block: .6rem; }
#continue-dialog { width: min(92vw, 48rem); max-height: 88dvh; border: 1px solid var(--line);
  border-radius: .8rem; color: var(--ink); background: var(--surface); padding: 1rem; }
#continue-review-options { margin-block-start: .5rem; }
#continue-dialog-status:not(:empty) { margin-block-start: .65rem; }
.continue-actions { display: flex; flex-wrap: wrap; gap: .5rem; margin-block-start: .75rem; }
#continue-help { color: var(--dim); margin-block-start: .65rem; }
#continue-dialog::backdrop { background: rgb(20 37 35 / 55%); }
#continue-items { max-height: min(48vh, 30rem); overflow: auto; margin-block-end: .5rem; }
#continue-items select { font: inherit; color: var(--ink); background: var(--surface);
  padding: .4rem; max-inline-size: 100%; border: 1px solid var(--line); border-radius: .4rem; }
#continue-items label { display: flex; gap: .5rem; align-items: center; flex-wrap: wrap; }
#continue-items article { border: 1px solid var(--line); border-radius: .65rem; padding: .7rem; margin: .5rem 0; }
#continue-items h3, #continue-items p { margin: .15rem 0 .35rem; }
#continue-items blockquote { margin: .6rem 0; border-left: 3px solid var(--line); padding-left: .65rem;
  white-space: pre-wrap; overflow-wrap: anywhere; }
#continue-items details { overflow-wrap: anywhere; }
#continue-manual { width: 100%; }
[data-continue-pick] { margin: .2rem .45rem; font-size: .875em; }
[data-continue-pick][aria-pressed="true"] { background: var(--soft); border-color: var(--accent); }
"""


SCRIPT = r"""
(() => {
  const shelf = document.querySelector('#continue-shelf');
  if (!shelf || !window.HTMLDialogElement) return;
  const labels = shelf.dataset;
  const dialog = document.querySelector('#continue-dialog');
  const bar = document.querySelector('#continue-bar');
  const manualDone = document.querySelector('#continue-manual-done');
  const cancel = document.querySelector('#continue-cancel');
  const preview = document.querySelector('#continue-preview');
  const confirm = document.querySelector('#continue-confirm');
  const count = document.querySelector('#continue-count');
  const clear = document.querySelector('#continue-clear');
  const status = document.querySelector('#continue-status');
  const copiedNote = document.querySelector('#continue-copy-note');
  const dialogStatus = document.querySelector('#continue-dialog-status');
  const help = document.querySelector('#continue-help');
  const reviewOptions = document.querySelector('#continue-review-options');
  const cards = document.querySelector('#continue-items');
  const size = document.querySelector('#continue-size');
  const remaining = document.querySelector('#continue-remaining');
  const context = document.querySelector('#continue-context');
  const retry = document.querySelector('#continue-retry');
  const manual = document.querySelector('#continue-manual');
  const manualLabel = document.querySelector('#continue-manual-label');
  const storageKey = 'colvia-continue-' + labels.namespace;
  const spans = new Map();
  let selected = [];
  let ticket = '';
  let prepared = 0;
  let busy = false;
  let generation = 0;
  let lastPick = null;
  try {
    selected = JSON.parse(sessionStorage.getItem(storageKey) || '[]');
  } catch (_) {}
  if (!Array.isArray(selected)) selected = [];

  function eligible(id) {
    return typeof id === 'string' && /^(passage|accepted|work-body)-/.test(id);
  }

  function button(id) {
    const pick = document.createElement('button');
    pick.type = 'button';
    pick.dataset.continuePick = id;
    return pick;
  }

  function reflect() {
    for (const item of document.querySelectorAll('[data-continue-pick]')) {
      const picked = selected.includes(item.dataset.continuePick);
      const opening = item.dataset.pickLabel === 'opening';
      const label = picked ? (opening ? labels.selectedOpening : labels.selected)
        : (opening ? labels.opening : labels.select);
      if (item.textContent !== label) item.textContent = label;
      item.setAttribute('aria-pressed', String(picked));
    }
    const shownCount = !selected.length ? '' : selected.length === 1 ? labels.countOne
      : labels.count.replace('{count}',selected.length);
    if (count.textContent !== shownCount) count.textContent = shownCount;
    bar.hidden = !selected.length;
    preview.disabled = busy;
    clear.disabled = busy;
  }

  function hydrate() {
    for (const link of document.querySelectorAll('.search-results a[href^="/source?"]')) {
      const id = new URL(link.href).searchParams.get('id');
      if (!link.hasAttribute('data-no-continue') && eligible(id) && !id.startsWith('accepted-') && !link.nextElementSibling?.matches('[data-continue-pick]')) {
        link.after(button(id));
      }
    }
    const reader = document.querySelector('#source-reader');
    const actions = reader?.querySelector('.reader-actions');
    if (actions && !reader.hasAttribute('data-no-continue') && reader.querySelector('.document-body, mark, pre')) {
      const url = new URL(location.href);
      const id = url.searchParams.get('id');
      if (eligible(id)) {
        const mark = reader.querySelector('[data-active-match]');
        const query = url.searchParams.get('q');
        const line = Number(mark?.id.match(/^line-(\d+)$/)?.[1]) + Number(reader.dataset.windowLine) - 1;
        const key = line > 0 && query && mark.id !== 'passage' ? JSON.stringify({id,line,query}) : id;
        const pick = reader.querySelector('[data-reader-pick]') || button(key);
        pick.dataset.readerPick = '';
        pick.dataset.continuePick = key;
        pick.dataset.pickLabel = id.startsWith('accepted-') && key === id ? 'opening' : 'select';
        const paragraph = mark?.closest('.document-body p, .document-body li');
        const anchor = mark?.closest('.document-body pre') ? mark : mark?.closest('#source-reader > pre') ||
          (pick.dataset.pickLabel === 'opening' ? reader.querySelector(':scope > .document-body, :scope > pre') : null);
        if (paragraph) {
          if (pick.parentElement !== paragraph) paragraph.append(pick);
        } else if (anchor) {
          if (anchor.nextElementSibling !== pick) anchor.after(pick);
        } else if (pick.parentElement !== actions) {
          actions.append(pick);
        }
      }
    }
    reflect();
  }

  function save() {
    try {
      if (selected.length) sessionStorage.setItem(storageKey,JSON.stringify(selected));
      else sessionStorage.removeItem(storageKey);
    } catch (_) {
      status.textContent = labels.storage;
    }
    reflect();
  }

  async function post(action, data, keepalive = false) {
    const response = await fetch('/continue/' + action, {
      method: 'POST', credentials: 'same-origin', cache: 'no-store', keepalive,
      headers: {'Content-Type':'application/json'}, body: JSON.stringify(data),
    });
    const value = await response.json();
    if (!response.ok) {
      const error = Error(value.status);
      error.guidance = value.message;
      throw error;
    }
    return value;
  }

  function wireSelection() {
    const encoded = new TextEncoder();
    const batch = [];
    let bytes = 0;
    for (const key of selected) {
      let item = key.startsWith('{') ? JSON.parse(key) : key;
      if (spans.has(key)) {
        item = typeof item === 'string' ? {id:item} : item;
        item.span = spans.get(key);
      }
      bytes += encoded.encode(JSON.stringify(item)).length + 1;
      if (bytes > 90000) break;
      batch.push(item);
    }
    return batch;
  }

  function sourceText(item) {
    const revision = item.kind === 'accepted-work' ? labels.revision.replace('{revision}',item.revision)
      : item.version && labels.version + ' ' + item.version;
    const line = item.lines[0] === item.lines[1] ? labels.line.replace('{line}',item.line)
      : labels.lines.replace('{first}',item.lines[0]).replace('{last}',item.lines[1]);
    return [labels.location + ' ' + item.source, line, revision].filter(Boolean).join(' · ');
  }

  function copyText(items) {
    return items.map(item => {
      const quote = item.excerpt.split('\n').map(line => '> ' + line).join('\n');
      return item.title + '\n' + sourceText(item) + '\n' + quote + (item.omitted ? '\n(' + labels.omitted + ')' : '');
    }).join('\n\n');
  }

  function element(tag, value) {
    const node = document.createElement(tag);
    node.textContent = value;
    return node;
  }

  function rangePicker(item, key, index) {
    const label = element('label',labels.range);
    const picker = element('select','');
    picker.dataset.index = index;
    const options = item.sentences.map(([number,start,end]) =>
      [labels.sentence.replace('{number}',number),start,end]);
    options.push([labels.whole,0,item.width]);
    if (!options.some(([,a,b]) => a === item.span[0] && b === item.span[1])) {
      options.unshift([labels.match,...item.span]);
    }
    for (const [title,start,end] of options) {
      const option = element('option',title);
      option.value = title === labels.match ? '' : JSON.stringify([start,end]);
      option.selected = start === item.span[0] && end === item.span[1];
      picker.append(option);
    }
    picker.addEventListener('change', () => {
      if (busy || !ticket) return;
      if (picker.value === '') spans.delete(key);
      else spans.set(key,JSON.parse(picker.value));
      openPreview().then(() => {
        if (dialog.open) cards.querySelector('select[data-index="' + index + '"]')?.focus();
      });
    });
    label.append(picker);
    return label;
  }

  function quoteText(item) {
    if (!item.highlight) return element('blockquote',item.excerpt);
    // Highlight the server's Unicode offsets in the *displayed* copy, never
    // derive a source position from browser selection or Markdown nodes.
    const [start,end] = item.highlight;
    const quoted = Array.from(item.excerpt);
    const block = element('blockquote','');
    block.append(quoted.slice(0,start).join(''), element('mark',quoted.slice(start,end).join('')),
                 quoted.slice(end).join(''));
    return block;
  }

  function showItems(items) {
    cards.scrollTop = 0;
    cards.replaceChildren(...items.map((item,index) => {
      const card = element('article','');
      const meta = element('details','');
      const proofs = ['SHA-256 ' + item.digest];
      if (item.kind === 'accepted-work') proofs.push('Work ' + item.work, item.submission, item.decision);
      meta.append(element('summary',labels.details),...proofs.map(value => element('p',value)));
      card.append(element('h3',item.title),element('p',sourceText(item)));
      if (item.sentences.length > 1) card.append(rangePicker(item,selected[index],index));
      if (item.highlight) card.append(element('p',labels.expanded));
      card.append(quoteText(item));
      if (item.omitted) card.append(element('p',labels.omitted));
      card.append(meta);
      return card;
    }));
  }

  document.addEventListener('click', event => {
    const pick = event.target.closest('[data-continue-pick]');
    if (!pick || busy) return;
    lastPick = pick;
    const id = pick.dataset.continuePick;
    selected = selected.includes(id) ? selected.filter(value => value !== id) : [...selected,id];
    status.textContent = copiedNote.textContent = '';
    save();
    keepFocusVisible(pick);
  });
  clear.addEventListener('click', () => {
    selected = [];
    status.textContent = copiedNote.textContent = '';
    save();
    restorePickFocus();
  });

  function restorePickFocus() {
    const target = lastPick?.getClientRects().length ? lastPick
      : (document.querySelector('#source-reader h1') || document.querySelector('#query') || document.querySelector('#content'));
    target?.focus({preventScroll:true});
  }

  function keepFocusVisible(target) {
    if (!shelf.contains(target) && !dialog.contains(target) && !target.closest('.skip')) {
      const top = shelf.getBoundingClientRect().top;
      const bottom = target.getBoundingClientRect().bottom;
      if (bottom > top && top < innerHeight) window.scrollBy(0,bottom - top + 8);
    }
  }
  new ResizeObserver(() => {
    const height = shelf.getBoundingClientRect().height;
    document.documentElement.style.setProperty('--continue-height', height + 'px');
  }).observe(shelf);
  document.addEventListener('focusin', event => keepFocusVisible(event.target));

  function recoveryButton(error) {
    reviewOptions.hidden = true;
    const retryable = ['read-limited','preview-capacity'].includes(error.message);
    retry.textContent = labels.retry;
    retry.hidden = !retryable;
    cancel.textContent = retryable ? labels.close : labels.reselect;
    cancel.classList.toggle('primary',!retryable);
    return retryable ? retry : cancel;
  }

  async function openPreview() {
    if (busy || !selected.length) return;
    const opened = generation;
    busy = true;
    reflect();
    status.textContent = copiedNote.textContent = '';
    dialogStatus.textContent = '';
    help.hidden = true;
    reviewOptions.hidden = false;
    confirm.disabled = true;
    retry.hidden = true;
    cancel.classList.remove('primary');
    cancel.textContent = labels.close;
    context.disabled = true;
    cards.querySelectorAll('select').forEach(picker => { picker.disabled = true; });
    manual.hidden = manualLabel.hidden = manualDone.hidden = true;
    manual.value = '';
    try {
      const value = await post('preview',{ids:wireSelection(),surroundings:context.checked,replaces:ticket});
      if (opened !== generation) {
        post('cancel',{ticket:value.ticket}).catch(() => {});
        return;
      }
      ticket = value.ticket;
      prepared = value.items.length;
      showItems(value.items);
      size.textContent = labels.size.replace('{used}',value.used.toLocaleString(document.documentElement.lang));
      const left = selected.length - prepared;
      remaining.textContent = left ? labels.remaining.replace('{count}',left) : '';
      confirm.hidden = false;
      confirm.disabled = value.items.some(item => item.omitted);
      help.hidden = false;
      if (!dialog.open) dialog.showModal();
    } catch (error) {
      confirm.hidden = true;
      showItems([]);
      size.textContent = remaining.textContent = '';
      (dialog.open ? dialogStatus : status).textContent =
        error.message === 'read-limited' ? labels.readLimited :
          error.message === 'preview-capacity' ? labels.capacity : error.guidance || labels.unavailable;
      if (dialog.open) recoveryButton(error).focus();
    } finally {
      busy = false;
      context.disabled = false;
      reflect();
      if (opened === generation && !dialog.open && status.textContent && !bar.hidden) preview.focus();
    }
  }

  preview.addEventListener('click',openPreview);
  retry.addEventListener('click',openPreview);
  context.addEventListener('change',openPreview);

  confirm.addEventListener('click', async () => {
    const pending = ticket;
    const opened = generation;
    ticket = '';
    busy = true;
    reflect();
    context.disabled = confirm.disabled = true;
    cards.querySelectorAll('select').forEach(picker => { picker.disabled = true; });
    help.hidden = true;
    try {
      const value = await post('confirm',{ticket:pending});
      if (opened !== generation || !dialog.open) return;
      const contents = copyText(value.items);
      confirm.hidden = true;
      context.disabled = true;
      try {
        await navigator.clipboard.writeText(contents);
        if (opened !== generation) return;
        finishBatch();
        dialogStatus.textContent = labels.copied;
      } catch (_) {
        if (opened !== generation) return;
        manual.value = contents;
        manualDone.hidden = manualLabel.hidden = manual.hidden = false;
        manual.focus();
        manual.select();
        dialogStatus.textContent = labels.manual;
      }
    } catch (error) {
      if (opened !== generation) return;
      confirm.hidden = true;
      showItems([]);
      size.textContent = remaining.textContent = '';
      dialogStatus.textContent = error.message === 'read-limited' ? labels.readLimited : error.guidance || labels.unavailable;
      context.disabled = false;
      recoveryButton(error).focus();
    } finally {
      busy = false;
      reflect();
    }
  });

  function finishBatch() {
    for (const key of selected.slice(0,prepared)) spans.delete(key);
    selected = selected.slice(prepared);
    save();
    retry.textContent = labels.more;
    retry.hidden = !selected.length;
    (retry.hidden ? cancel : retry).focus();
  }
  manualDone.addEventListener('click', () => {
    manual.hidden = manualLabel.hidden = manualDone.hidden = true;
    manual.value = '';
    dialogStatus.textContent = '';
    finishBatch();
  });

  function clearPreview() {
    generation++;
    spans.clear();
    context.checked = false;
    if (ticket) post('cancel',{ticket},true).catch(() => {});
    ticket = '';
    showItems([]);
    size.textContent = remaining.textContent = '';
    manual.hidden = manualLabel.hidden = manualDone.hidden = true;
    manual.value = '';
  }
  function closePreview(announceCopy = true) {
    const copied = dialog.open && dialogStatus.textContent === labels.copied;
    clearPreview();
    if (dialog.open) {
      dialog.close();
      if (bar.hidden) restorePickFocus();
    }
    if (copied && announceCopy) copiedNote.textContent = labels.copied;
  }
  cancel.addEventListener('click', () => closePreview());
  dialog.addEventListener('cancel', event => {
    event.preventDefault();
    closePreview();
  });
  window.addEventListener('pagehide', () => closePreview(false));
  document.querySelector('#content').addEventListener('colvia-access-changed', () => {
    closePreview(false);
    selected = [];
    save();
    copiedNote.textContent = '';
    status.textContent = labels.access;
  });
  document.addEventListener('colvia-reader-match',hydrate);
  new MutationObserver(hydrate).observe(document.querySelector('#content'), {subtree:true,childList:true});
  hydrate();
})();
"""
