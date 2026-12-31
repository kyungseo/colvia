"""Correlate a Mac copy turn's moderation notices. No provider data leaves this check."""
from hashlib import sha256
import re

from ..codec import canonical_bytes, require
from .codex_moderation import has_moderation_restriction, is_final_show_decision, is_show_display

NOTICE = 'turn/moderationMetadata'
_PREFIX = 'scoped-git-codex-moderation-'
ORDER = _PREFIX + 'order'
_ENVELOPE = _PREFIX + 'envelope'
_BINDING = _PREFIX + 'binding'
_RESTRICTED = _PREFIX + 'restricted'
_SHAPE = _PREFIX + 'shape'
_METADATA_LIMIT = _PREFIX + 'metadata-limit'
_UNCLASSIFIED = _PREFIX + 'unclassified-notice'
_MIXED = _PREFIX + 'mixed-notice'
_DECISION = _PREFIX + 'decision-format'
_MISPLACED = _PREFIX + 'misplaced'
_CONFLICT = _PREFIX + 'conflict'
_FINAL = _PREFIX + 'final'
_MESSAGE_FIELDS = {'type','id','text','phase','moderation','memoryCitation','questions','delivery',
                   'startedAtMs','completedAtMs'}
_TURN_FIELDS = {'id','items','itemsView','status','error','startedAt','completedAt',
                'durationMs','clientTurnId','rootTurnId'}


def _stamp(value):
    return type(value) is int and 0 <= value < 2**63


def _envelope(frame):
    return (set(frame) == {'method','params','emittedAtMs'} and _stamp(frame['emittedAtMs'])
            and type(frame['params']) is dict)


def _identifier(value):
    if type(value) is str and re.fullmatch('[A-Za-z0-9_-]{1,128}', value):
        return sha256(value.encode('ascii')).digest()
    return None


def _check_restrictions(*records):
    require(not has_moderation_restriction(*records, error=_METADATA_LIMIT), _RESTRICTED)


def check_control(frame):
    """Reject explicit restrictions before dispatch, including a turn's initial items."""
    payload = frame.get('params', frame.get('result'))
    if type(payload) is not dict:
        _check_restrictions(frame)
        return
    turn = payload.get('turn')
    _check_restrictions(frame, payload, payload.get('status'), payload.get('thread'),
                        payload.get('item'), turn)
    if type(turn) is dict and type(turn.get('items')) is list:
        for item in turn['items']:
            _check_restrictions(item)


def _permit_target(decision):
    require(type(decision) is dict and set(decision) == {'moderated','display','item_id'}
            and decision['moderated'] is False and is_show_display(decision['display']), _DECISION)


def _message(item):
    require(item.keys() <= _MESSAGE_FIELDS and item.get('type') == 'agentMessage'
            and item.get('phase') == 'final_answer' and item.get('questions') is None
            and item.get('memoryCitation') is None and item.get('delivery') is None
            and type(item.get('text')) is str and bool(item['text'].strip()), _FINAL)
    require(is_final_show_decision(item.get('moderation')), _SHAPE)
    return sha256(canonical_bytes(item)).digest()


def _opening(frame, item):
    p = frame['params']
    return (_envelope(frame) and set(p) == {'threadId','turnId','startedAtMs','item'}
            and _stamp(p['startedAtMs']) and item.keys() <= _MESSAGE_FIELDS
            and _stamp(item.get('startedAtMs')) and item['startedAtMs'] == p['startedAtMs']
            and 'completedAtMs' in item and item['completedAtMs'] is None
            and type(item.get('text')) is str and item.get('delivery') is None
            and item.get('questions') is None and item.get('memoryCitation') is None)


class TurnModeration:
    """Keep only turn-local fingerprints. An inline hint never authorizes a final answer."""

    def __init__(self):
        self.notified = False
        self.target = self.opened = self.final = None
        self.finished = False
        self.other_items = set()
        self.null_answer = None

    def notice(self, frame, thread, turn, *, started, tool_active):
        require(started and not self.finished and self.null_answer is None, ORDER)
        require(_envelope(frame) and frame['method'] == NOTICE, _ENVELOPE)
        p = frame['params']
        require(set(p) == {'threadId','turnId','metadata'} and type(p['metadata']) is dict, _ENVELOPE)
        require(p['threadId'] == thread and p['turnId'] == turn, _BINDING)
        metadata = p['metadata']
        _check_restrictions(p)
        require(self.target is None, _CONFLICT)
        self.notified = True
        if metadata == {'presentation':'inline'}:
            return
        require('final_answer_moderation' in metadata, _UNCLASSIFIED)
        require(len(metadata) == 1, _MIXED)
        decision = metadata['final_answer_moderation']
        _permit_target(decision)
        target = _identifier(decision['item_id'])
        require(target is not None and target not in self.other_items
                and self.opened in (None,target), _BINDING)
        require(not tool_active, ORDER)
        self.target = target

    def allow_work(self):
        require(not self.finished and self.target is None and self.opened is None, ORDER)

    def item(self, frame):
        p = frame['params']
        item = p['item']
        key = _identifier(item.get('id'))
        message = item.get('type') == 'agentMessage'
        answer = message and item.get('phase') == 'final_answer'
        unmarked = not self.notified and message and 'phase' in item and item['phase'] is None
        opening = frame['method'] == 'item/started'
        if opening or not answer:
            require(item.get('moderation') is None, _MISPLACED)
        if not (answer or unmarked):
            self.allow_work()
            if key is not None:
                self.other_items.add(key)
            return

        # Both verdict paths need exactly one matched answer. A one-item
        # summary cannot rule out a second answer that was left unfinished.
        if opening:
            require(not self.finished and self.opened is None, ORDER)
            require(key is not None and key not in self.other_items
                    and self.target in (None,key), _BINDING)
            require(_opening(frame,item), _ENVELOPE)
            self.opened, self._phase, self._started_at = key, item['phase'], p['startedAtMs']
            return
        require(not self.finished, _CONFLICT)
        self.finished = True
        if not self.notified and item.get('moderation') is None:
            # A notice-free completion carries no provider verdict.
            require('moderation' in item, _FINAL)
            require(key is not None and self.opened == key and self._phase == item['phase'], _BINDING)
            require(item.keys() <= _MESSAGE_FIELDS and item.get('delivery') is None
                    and item.get('memoryCitation') is None and item.get('questions') is None
                    and type(item.get('text')) is str and bool(item['text'].strip()), _FINAL)
            self.null_answer = sha256(canonical_bytes(item)).digest()
            return
        require(self.target is not None, _FINAL)
        require(self.opened == key == self.target and self._phase == 'final_answer', _BINDING)
        fields = {'threadId','turnId','completedAtMs','item'}
        count = p.get('contentTokenCount')
        require(_envelope(frame) and set(p) in (fields,fields | {'contentTokenCount'})
                and _stamp(p['completedAtMs']) and (count is None or _stamp(count))
                and _stamp(item.get('startedAtMs')) and _stamp(item.get('completedAtMs'))
                and self._started_at == item['startedAtMs'] <= item['completedAtMs'] == p['completedAtMs'],
                _ENVELOPE)
        self.final = _message(item)

    def complete(self, frame):
        p = frame['params']
        turn = p['turn']
        items = turn.get('items')
        require(_envelope(frame) and set(p) == {'threadId','turn'} and turn.keys() <= _TURN_FIELDS, _ENVELOPE)
        require(turn.get('itemsView') == 'summary' and type(items) is list and len(items) == 1
                and type(items[0]) is dict, _FINAL)
        if not self.notified:
            require(items[0].get('moderation') is None, _MISPLACED)
            require(self.null_answer is not None and self.null_answer == sha256(canonical_bytes(items[0])).digest(),
                    _FINAL)
            return 'unconfirmed'
        require(self.target is not None and self.final is not None, _FINAL)
        require(_identifier(items[0].get('id')) == self.target, _BINDING)
        # Validate both copies before comparing them. Python equates False to
        # 0 and True to 1, which is not valid equivalence for policy fields.
        require(_message(items[0]) == self.final, _CONFLICT)
        return 'confirmed'
