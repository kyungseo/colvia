"""Bind the approved pseudonym copy tool to its App Server thread and turn."""

from ..codec import canonical_bytes, require
from .windows_codex_edit_calls import COLVIA_TOOL_NAMESPACE, _call_id, callback_fields
from .windows_codex_file_editor import EDIT_TOOL
from .windows_codex_startup_channel import mark_work
from .windows_pseudonym_work import COPY_PART_MAXIMUM, ERROR

_NAMESPACE = COLVIA_TOOL_NAMESPACE
_PREPARE = 'prepare_copy'
_KEYS = ('project_id', 'document_id', 'copy_id')


def pseudonym_tool_spec(grant):
    return {
        'type': 'namespace',
        'name': _NAMESPACE,
        'description': 'Read the approved pseudonym copy.',
        'tools': [{
            'type': 'function',
            'name': _PREPARE,
            'description': ('Get the approved pseudonym copy or local review status. If ready includes parts, '
                            'request part from 2 through parts in order before using the copy as a whole. '
                            'Cite the original slide or page headings and report any marked omissions.'),
            'deferLoading': False,
            'inputSchema': {
                'type': 'object',
                'additionalProperties': False,
                'required': list(_KEYS),
                'properties': ({key: {'type': 'string', 'enum': [grant[key]]} for key in _KEYS}
                               | {'part': {'type': 'integer', 'minimum': 2, 'maximum': COPY_PART_MAXIMUM}}),
            },
        }],
    }


class PseudonymCalls:
    def __init__(self, channel, thread, work, edits):
        self.channel, self.thread, self.work, self.edits = channel, thread, work, edits
        self.active = self.answered = None
        self.requests, self.seen = set(), set()
        self.call_limit = 16

    @property
    def pending(self):
        return self.active is not None or self.edits.pending is not None

    def _arguments(self, name, arguments):
        require(name == _PREPARE and type(arguments) is dict, ERROR)
        expected = {key:self.work.grant[key] for key in _KEYS}
        if 'part' in arguments:
            part = arguments['part']
            require(type(part) is int and 2 <= part <= COPY_PART_MAXIMUM, ERROR)
            expected['part'] = part
        require(arguments == expected, ERROR)

    def notification(self, method, item):
        if item.get('namespace') != _NAMESPACE or item.get('tool') == EDIT_TOOL:
            require(self.active is None and item.get('id') not in self.seen, ERROR)
            return self.edits.notification(method,item)
        call = _call_id(item.get('id'))
        name = item.get('tool')
        self._arguments(name,item.get('arguments'))
        if method == 'item/started':
            require(not self.pending and len(self.seen) < self.call_limit and call not in self.seen
                    and call not in self.edits.seen and item.get('status') == 'inProgress'
                    and item.get('success') is None, ERROR)
            self.active = (call,name)
            self.seen.add(call)
            return
        require(method == 'item/completed' and self.active == (call,name) and self.answered is not None
                and item.get('status') == 'completed' and item.get('success') is True
                and item.get('contentItems') == self.answered['contentItems'], ERROR)
        self.active = self.answered = None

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
        require(self.active == (params['callId'],name), ERROR)
        self._arguments(name,params['arguments'])
        self.requests.add(request)
        part = params['arguments'].get('part')
        response = self.work.prepare() if part is None else self.work.read_part(self.thread,turn,part)
        text = canonical_bytes(response).decode('utf-8')
        require(len(text.encode('utf-8')) <= 12288, ERROR)
        result = {'success':True,'contentItems':[{'type':'inputText','text':text}]}
        self.channel._send({'jsonrpc':'2.0','id':request,'result':result})
        if response['status'] == 'pending_review':
            mark_work(self.channel, pseudonym_review_pending=True)
        if response['status'] == 'ready':
            self.work.delivered_to(self.thread,turn)
            # Keep the small-copy budget and allow each approved long-copy part.
            self.call_limit = max(self.call_limit,min(response.get('parts',1),COPY_PART_MAXIMUM)+4)
            mark_work(self.channel, pseudonym_copy_delivered=True)
        self.answered = result

    def postimages(self):
        require(not self.pending, ERROR)
        postimages = self.edits.postimages()
        observed, = postimages.values()
        self.work.finish(observed)
        return postimages

    def closed_digest(self, members):
        return self.edits.closed_digest(members)
