"""Bind the approved pseudonym copy tool to its App Server thread and turn."""

from ..codec import canonical_bytes, require
from .windows_codex_edit_calls import COLVIA_TOOL_NAMESPACE, _call_id, callback_fields
from .windows_codex_file_editor import EDIT_TOOL
from .windows_codex_startup_channel import mark_work
from .windows_pseudonym_work import COPY_PART_MAXIMUM, ERROR, READ_RESULT

_NAMESPACE = COLVIA_TOOL_NAMESPACE
_PREPARE = 'prepare_copy'
_KEYS = ('project_id', 'document_id', 'copy_id')


def pseudonym_tool_spec(grant):
    identifiers = {key:{'type':'string','enum':[grant[key]]} for key in _KEYS}
    part = {'type':'integer','minimum':1,'maximum':COPY_PART_MAXIMUM}
    tools = [
        (_PREPARE, 'Get local review status or the approved pseudonym copy. Once ready, omit part or '
                   'use part 1 for the beginning. Request any approved part again as needed. '
                   'Cite source page or slide headings and report any marked omissions.', {}),
        (READ_RESULT, 'Read your edited result after a confirmed edit. Supply the latest edit SHA-256. '
                      'Start with part 1, then request any part of that result as needed.',
         {'sha256':{'type':'string','pattern':'^[a-f0-9]{64}$'}}),
    ]
    return {'type':'namespace','name':_NAMESPACE,'description':'Read the approved pseudonym copy and edited result.',
            'tools':[{'type':'function','name':name,'description':description,'deferLoading':False,
                      'inputSchema':{'type':'object','additionalProperties':False,
                                     'required':[*_KEYS,*extra],
                                     'properties':identifiers | {'part':part} | extra}}
                     for name,description,extra in tools]}


class PseudonymCalls:
    def __init__(self, channel, thread, work, edits):
        self.channel, self.thread, self.work, self.edits = channel, thread, work, edits
        self.active = self.answered = None
        self.delivered_read = False
        self.requests, self.seen = set(), set()

    @property
    def pending(self):
        return self.active is not None or self.edits.pending is not None

    def _arguments(self, name, arguments):
        require(name in (_PREPARE, READ_RESULT) and type(arguments) is dict, ERROR)
        expected = {key:self.work.grant[key] for key in _KEYS}
        if name == READ_RESULT:
            value = arguments.get('sha256')
            require(type(value) is str and len(value) == 64 and all(c in '0123456789abcdef' for c in value),ERROR)
            expected['sha256'] = value
        if 'part' in arguments:
            part = arguments['part']
            require(type(part) is int and 1 <= part <= COPY_PART_MAXIMUM, ERROR)
            expected['part'] = part
        require(arguments == expected, ERROR)

    def notification(self, method, item):
        if item.get('namespace') != _NAMESPACE or item.get('tool') == EDIT_TOOL:
            require(self.active is None and item.get('id') not in self.seen, ERROR)
            return self.edits.notification(method,item)
        call = _call_id(item.get('id'))
        name = item.get('tool')
        arguments = item.get('arguments')
        self._arguments(name,arguments)
        if method == 'item/started':
            require(not self.pending and call not in self.seen
                    and call not in self.edits.seen and item.get('status') == 'inProgress'
                    and item.get('success') is None, ERROR)
            self.active = (call,name,dict(arguments))
            self.seen.add(call)
            return
        require(method == 'item/completed' and self.active == (call,name,arguments) and self.answered is not None
                and item.get('status') == 'completed' and item.get('success') is True
                and item.get('contentItems') == self.answered['contentItems'], ERROR)
        completed_read = self.delivered_read
        self.active = self.answered = None
        self.delivered_read = False
        return completed_read

    def request(self, frame, turn):
        params, request = frame.get('params'), frame.get('id')
        require(type(params) is dict and (
                type(request) is int and 0 <= request < 2**53 or
                type(request) is str and request.isascii() and 0 < len(request) <= 128), ERROR)
        require(request not in self.requests, ERROR)
        if params.get('namespace') != _NAMESPACE or params.get('tool') == EDIT_TOOL:
            require(self.active is None, ERROR)
            return self.edits.request(frame,turn)
        require(self.answered is None and request not in self.edits.requests
                and frame.get('method') == 'item/tool/call'
                and (frame.keys() == {'id','method','params'} or
                     frame.keys() == {'jsonrpc','id','method','params'} and frame['jsonrpc'] == '2.0')
                and callback_fields(params,_NAMESPACE)
                and (params['threadId'],params['turnId']) == (self.thread,turn), ERROR)
        name = params['tool']
        arguments = params['arguments']
        require(self.active == (params['callId'],name,arguments), ERROR)
        self._arguments(name,arguments)
        self.requests.add(request)
        part = arguments.get('part',1)
        if name == READ_RESULT:
            require(self.edits.pending is None and self.edits.receipts and
                    len(self.edits.receipts) == len(self.edits.seen), ERROR)
            latest = self.edits.receipts[-1][1].after
            response = self.work.read_result(self.thread,turn,arguments['sha256'],latest,part)
        else:
            response = self.work.copy_response(self.thread,turn,part)
        text = canonical_bytes(response).decode('utf-8')
        require(len(text.encode('utf-8')) <= 12288, ERROR)
        result = {'success':True,'contentItems':[{'type':'inputText','text':text}]}
        self.channel._send({'jsonrpc':'2.0','id':request,'result':result})
        if response['status'] == 'pending_review':
            mark_work(self.channel, pseudonym_review_pending=True)
        if response['status'] == 'ready':
            self.work.delivered_to(self.thread,turn)
            mark_work(self.channel, pseudonym_copy_delivered=True)
        self.answered = result
        self.delivered_read = response['status'] in ('ready', 'section', 'result')

    def postimages(self):
        require(not self.pending, ERROR)
        postimages = self.edits.postimages()
        observed, = postimages.values()
        self.work.finish(observed)
        return postimages

    def closed_digest(self, members):
        return self.edits.closed_digest(members)
