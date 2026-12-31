"""Bind the approved pseudonym copy tool to its App Server thread and turn."""

from dataclasses import dataclass
from hashlib import sha256

from ..codec import canonical_bytes, require
from .windows_codex_edit_calls import COLVIA_TOOL_NAMESPACE, MAX_ACTIVE_READS, _call_id, callback_fields
from .windows_codex_file_editor import EDIT_TOOL
from .windows_codex_startup_channel import mark_work, watch_work
from .windows_pseudonym_work import COPY_PART_MAXIMUM, ERROR, READ_RESULT, ReadPartUnavailable

_NAMESPACE = COLVIA_TOOL_NAMESPACE
_PREPARE = 'prepare_copy'
_KEYS = ('project_id', 'document_id', 'copy_id')
# One parallel batch can exhaust the whole allowance before the first reply is seen.
_MAX_READ_CORRECTIONS = MAX_ACTIVE_READS


def pseudonym_tool_spec(grant):
    identifiers = {key:{'type':'string','enum':[grant[key]]} for key in _KEYS}
    part = {'type':'integer','minimum':1,'maximum':COPY_PART_MAXIMUM}
    tools = [
        (_PREPARE, 'Read the approved copy as JSON text. Wait for each edit to finish. Once ready, omit part or '
                   'use part 1 for the beginning. Request any approved part again as needed. '
                   'Cite source page or slide headings and report any marked omissions.', {}),
        (READ_RESULT, 'Before the first edit, read the approved previous review if the ready response includes '
                      'previous_result_sha256. Supply that exact SHA-256. After a confirmed edit, '
                      'wait for the edit to finish and pass its after_sha256 as sha256. The reply is JSON text. '
                      'Start with part 1, then request any part as needed.',
         {'sha256':{'type':'string','pattern':'^[a-f0-9]{64}$'}}),
    ]
    return {'type':'namespace','name':_NAMESPACE,'description':'Read the approved pseudonym copy and edited result.',
            'tools':[{'type':'function','name':name,'description':description,'deferLoading':False,
                      'inputSchema':{'type':'object','additionalProperties':False,
                                     'required':[*_KEYS,*extra],
                                     'properties':identifiers | {'part':part} | extra}}
                     for name,description,extra in tools]}


@dataclass
class _Read:
    name: str
    arguments: bytes
    problem: str | None
    result_epoch: int
    items: list | None = None
    status: str | None = None

    def matches(self, name, arguments):
        # Keep JSON booleans distinct from integer part numbers.
        return self.name == name and self.arguments == canonical_bytes(arguments)


class PseudonymCalls:
    def __init__(self, channel, thread, work, edits):
        self.channel, self.thread, self.work, self.edits = channel, thread, work, edits
        self.active = {}
        self.copy_ready = False
        self.corrections = []
        self._result_epoch = 0
        self._verified_version = None
        self.requests, self.seen = set(), set()

    @property
    def pending(self):
        return bool(self.active) or self.edits.pending

    def _read_problem(self, name, args):
        watch_work(self.channel, 'copy-read-binding')
        require(name in (_PREPARE, READ_RESULT) and type(args) is dict, ERROR)
        require(all(args.get(k) == self.work.grant[k] for k in _KEYS), ERROR)
        require(args.keys() <= {*_KEYS, 'part'} | ({'sha256'} if name == READ_RESULT else set()), ERROR)
        if self.edits.pending:
            return 'edit_pending'
        part = args.get('part', 1)
        if type(part) is not int or not 1 <= part <= COPY_PART_MAXIMUM:
            return 'invalid_part'
        if name == READ_RESULT:
            value = args.get('sha256')
            if type(value) is not str or len(value) != 64 or not all(c in '0123456789abcdef' for c in value):
                return 'invalid_digest'
        return None

    def notification(self, method, item):
        if item.get('namespace') != _NAMESPACE or item.get('tool') == EDIT_TOOL:
            # A refused overlapping read must not consume or obstruct the edit's own receipt.
            require(item.get('id') not in self.seen, ERROR)
            if self.active:
                require(item.get('namespace') == _NAMESPACE and item.get('tool') == EDIT_TOOL
                        and self.copy_ready, ERROR)
                for read in self.active.values():
                    require(read.items is None or read.status == 'read_rejected', ERROR)
                    read.problem = 'edit_pending'
            return self.edits.notification(method,item)
        call = _call_id(item.get('id'))
        name = item.get('tool')
        arguments = item.get('arguments')
        if method == 'item/started':
            problem = self._read_problem(name, arguments)
            watch_work(self.channel, 'copy-read-start')
            require((self.copy_ready or (problem is None and not self.active))
                    and len(self.active) < MAX_ACTIVE_READS and call not in self.seen
                    and call not in self.edits.seen and item.get('status') == 'inProgress'
                    and item.get('success') is None, ERROR)
            self.active[call] = _Read(name, canonical_bytes(arguments), problem, self._result_epoch)
            self.seen.add(call)
            return
        watch_work(self.channel, 'copy-read-confirmation')
        active = self.active.get(call)
        require(method == 'item/completed' and active is not None and active.matches(name, arguments)
                and active.items is not None and item.get('contentItems') == active.items, ERROR)
        success = active.status != 'read_rejected'
        require(item.get('status') == ('completed' if success else 'failed')
                and item.get('success') is success, ERROR)
        del self.active[call]
        if active.status == 'ready':
            self.copy_ready = True
        if active.status == 'result' and active.result_epoch == self._result_epoch:
            self._verified_version = len(self.edits.receipts)
        return active.status in ('ready', 'section', 'result')

    def _latest(self):
        if self.edits.receipts:
            return self.edits.receipts[-1][1].after
        previous = self.work.previous_result_sha256
        require(previous is None or previous == self.work.initial, ERROR)
        return previous

    def _reject(self, turn, problem):
        watch_work(self.channel, 'copy-read-correction-limit')
        require(self.copy_ready and len(self.corrections) < _MAX_READ_CORRECTIONS, ERROR)
        watch_work(self.channel, 'copy-read-approval')
        self.work.verify_delivery(self.thread, turn)
        latest = self._latest()
        watch_work(self.channel, 'copy-read-file')
        expected = latest if latest is not None else self.work.initial
        require(sha256(self.work.read_edit()).hexdigest() == expected, ERROR)
        response = {'status':'read_rejected', 'reason':problem,
                    'guidance':'Wait for edits to finish. Use the approved IDs. Omit part or use part 1. '
                               'For read_result pass the latest confirmed after_sha256 as sha256.'}
        if latest is not None and not self.edits.pending:
            response['sha256'] = latest
        self.corrections.append(problem)
        mark_work(self.channel, read_corrections=list(self.corrections))
        return response

    def _read(self, active, arguments, turn):
        result = active.name == READ_RESULT
        problem = active.problem
        if result and problem != 'edit_pending':
            watch_work(self.channel, 'copy-read-eligibility')
            require(self.copy_ready and self.edits.settled, ERROR)
            latest = self._latest()
            require(latest is not None, ERROR)
            if not problem and arguments['sha256'] != latest:
                problem = 'stale_digest'
        if not problem:
            part = arguments.get('part', 1)
            watch_work(self.channel, 'copy-read-projection')
            try:
                if result:
                    return self.work.read_result(self.thread,turn,latest,latest,part)
                return self.work.copy_response(self.thread,turn,part)
            except ReadPartUnavailable:
                problem = 'invalid_part'
        if result:
            # An older concurrent read cannot acknowledge this rejection.
            self._result_epoch += 1
            self._verified_version = None
        return self._reject(turn, problem)

    def request(self, frame, turn):
        params, request = frame.get('params'), frame.get('id')
        require(type(params) is dict and (
                type(request) is int and 0 <= request < 2**53 or
                type(request) is str and request.isascii() and 0 < len(request) <= 128), ERROR)
        require(request not in self.requests, ERROR)
        if params.get('namespace') != _NAMESPACE or params.get('tool') == EDIT_TOOL:
            require(not self.active or (self.edits.writing and
                    all(r.problem for r in self.active.values())), ERROR)
            return self.edits.request(frame,turn)
        require(request not in self.edits.requests
                and frame.get('method') == 'item/tool/call'
                and (frame.keys() == {'id','method','params'} or
                     frame.keys() == {'jsonrpc','id','method','params'} and frame['jsonrpc'] == '2.0')
                and callback_fields(params,_NAMESPACE)
                and (params['threadId'],params['turnId']) == (self.thread,turn), ERROR)
        name = params['tool']
        arguments = params['arguments']
        call = _call_id(params.get('callId'))
        active = self.active.get(call)
        watch_work(self.channel, 'copy-read-request')
        require(active is not None and active.items is None and active.matches(name, arguments), ERROR)
        self.requests.add(request)
        response = self._read(active, arguments, turn)
        text = canonical_bytes(response).decode('utf-8')
        require(len(text.encode('utf-8')) <= 12288, ERROR)
        result = {'success':response['status'] != 'read_rejected','contentItems':[{'type':'inputText','text':text}]}
        self.channel._send({'jsonrpc':'2.0','id':request,'result':result})
        if response['status'] == 'pending_review':
            mark_work(self.channel, pseudonym_review_pending=True)
        if response['status'] == 'ready':
            self.work.delivered_to(self.thread,turn)
            mark_work(self.channel, pseudonym_copy_delivered=True)
        active.items, active.status = result['contentItems'], response['status']

    def postimages(self):
        require(not self.pending, ERROR)
        if self._result_epoch:
            # Reading the result is optional. Never treat it as evidence of a write.
            mark_work(self.channel, result_read_unconfirmed=self._verified_version != len(self.edits.receipts))
        postimages = self.edits.postimages()
        observed, = postimages.values()
        self.work.finish(observed)
        return postimages

    def closed_digest(self, members):
        require(not self.pending, ERROR)
        return self.edits.closed_digest(members)
