"""Dynamic edits of approved files in a single Work turn."""

from dataclasses import dataclass
from hashlib import sha256
import json

from ..codec import RecordError, canonical_list_digest, require
from ..execution import schema
from .windows_codex_file_editor import (
    EDIT_ANCHOR_BYTES, EDIT_BYTES, EDIT_TOOL, EXPANDED_EDIT_BYTES, FileEditBinding, FileEditReceipt,
)
from .windows_codex_startup_channel import watch_work
from .windows_pseudonym_work import (EDIT_SIZE_ERROR, EMPTY_EDIT_SHA256, PSEUDONYM_EDIT_LIMIT,
                                     PSEUDONYM_RESULT_LIMIT, RESULT_SIZE_ERROR, SINGLE_EDIT_FILE_ID)

_ERROR = 'scoped-git-codex-file-callback-unproven'
_FIELDS = {'file_id','before_sha256','new_text'}
_READ_TOOL = 'colvia_read_approved_file'
_READ_PAGE_BYTES = 2048
MAX_ACTIVE_READS = 64
COLVIA_TOOL_NAMESPACE = 'colvia'
_CALLBACK_FIELDS = {'threadId', 'turnId', 'callId', 'tool', 'arguments'}


def callback_fields(params, namespace):
    if type(params) is not dict or params.get('namespace') != namespace:
        return False
    keys = set(params) - {'namespace'}
    if 'supportedResultFormat' in keys:
        if params['supportedResultFormat'] != 'structuredContent':
            return False
        keys.remove('supportedResultFormat')
    return keys == _CALLBACK_FIELDS


def approved_file_read_tool(file_ids=('approved-file',), *, paged=False):
    properties = {'file_id': {'type': 'string', 'enum': list(file_ids)}}
    description = 'Read the approved editing copy and its current SHA-256.'
    if paged:
        properties['offset_bytes'] = {'type':'integer','minimum':0,'maximum':EXPANDED_EDIT_BYTES - 1}
        description += ' For a large file, pass each returned next byte offset to continue.'
    return {'type': 'function', 'name': _READ_TOOL, 'description': description,
            'inputSchema': {'type': 'object', 'additionalProperties': False,
                            'required': ['file_id'], 'properties': properties}}


def _reply_bytes(reply):
    return len(json.dumps(reply, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))


def _utf8(value):
    require(type(value) is str, _ERROR)
    try:
        raw = value.encode('utf-8')
    except UnicodeError as error:
        raise RecordError(_ERROR) from error
    require(b'\0' not in raw, _ERROR)
    return raw


def _edit_arguments(value, file_id, *, channel, stage, partial, replacement_limit=EDIT_BYTES,
                    segment_limit=EDIT_ANCHOR_BYTES, size_error=_ERROR, allow_empty_anchor=False):
    watch_work(channel, stage + '-fields')
    require(type(value) is dict and (value.keys() == _FIELDS or
            (partial and value.keys() == _FIELDS | {'old_text'})), _ERROR)
    watch_work(channel, stage + '-file-id')
    require(value['file_id'] == file_id, _ERROR)
    watch_work(channel, stage + '-digest')
    before = value['before_sha256']
    schema.sha(before)
    watch_work(channel, stage + '-replacement')
    replacement = _utf8(value['new_text'])
    if 'old_text' not in value:
        require(bool(replacement), _ERROR)
        require(len(replacement) <= replacement_limit, size_error)
        return before, None, replacement
    watch_work(channel, stage + '-anchor')
    anchor = _utf8(value['old_text'])
    if anchor == b'':
        require(allow_empty_anchor and before == EMPTY_EDIT_SHA256 and bool(replacement), _ERROR)
        require(len(replacement) <= replacement_limit, size_error)
        return before, anchor, replacement
    require(len(anchor) <= EDIT_ANCHOR_BYTES, _ERROR)
    require(len(anchor) + len(replacement) <= segment_limit, size_error)
    return before, anchor, replacement


def _anchored_replacement(current, anchor, replacement, *, limit=EXPANDED_EDIT_BYTES,
                          error=_ERROR, size_error=None):
    require(type(current) is bytes and len(current) <= limit and b'\0' not in current, error)
    start = current.find(anchor)
    require(start >= 0 and current.find(anchor, start + 1) < 0, error)
    raw = current[:start] + replacement + current[start + len(anchor):]
    require(bool(raw), error)
    require(len(raw) <= limit, size_error or error)
    return raw


def _call_id(value):
    require(type(value) is str and 0 < len(value) <= 128 and value.isascii() and
            all(character.isalnum() or character in '-_' for character in value),_ERROR)
    return value


@dataclass(frozen=True)
class _ReadReply:
    version: int
    items: list
    eof: bool


@dataclass
class _ReadCall:
    args: dict
    continuation_version: int | None
    reply: _ReadReply | None = None

    def matches(self, args):
        # Dict equality alone would let a JSON false echo a zero byte offset.
        return type(args) is dict and type(args.get('offset_bytes', 0)) is int and args == self.args


class FileEditCalls:
    def __init__(self, channel, thread, target, read_projection, editor, *, authorize_write=None,
                 pseudonym_work=None, arm64=False, namespace=None, file_id=SINGLE_EDIT_FILE_ID,
                 preimage_sha256=None, partial=False):
        self.channel, self.thread, self.target = channel, thread, target
        self.read_projection, self.editor = read_projection, editor
        require(authorize_write is None or callable(authorize_write), _ERROR)
        require(pseudonym_work is None or authorize_write is None, _ERROR)
        self.authorize_write = authorize_write
        self.pseudonym_work = pseudonym_work
        require(type(arm64) is bool and namespace in (None, COLVIA_TOOL_NAMESPACE), _ERROR)
        self.namespace = namespace
        if preimage_sha256 is not None:
            schema.sha(preimage_sha256)
            require(pseudonym_work is None, _ERROR)
        self.preimage_sha256 = preimage_sha256
        self.file_id = file_id
        require(type(partial) is bool and (not partial or preimage_sha256 is not None), _ERROR)
        self.partial = partial
        self.partial_edit = partial or pseudonym_work is not None
        self.replacement_limit = PSEUDONYM_EDIT_LIMIT if pseudonym_work is not None else EDIT_BYTES
        self.segment_limit = PSEUDONYM_EDIT_LIMIT if pseudonym_work is not None else EDIT_ANCHOR_BYTES
        self.size_error = EDIT_SIZE_ERROR if pseudonym_work is not None else _ERROR
        self._read_offsets = set()
        require(not arm64 or pseudonym_work is not None or preimage_sha256 is not None, _ERROR)
        self.bound_worker = arm64 or pseudonym_work is not None or partial
        self.approved_read = preimage_sha256 is not None
        self.seen, self.requests, self.receipts = set(), set(), []
        self._edit_pending = None
        self.read_verified = False
        self.read_seen = set()
        self._reads = {}

    @property
    def writing(self):
        return self._edit_pending is not None

    @property
    def active_read_count(self):
        return len(self._reads)

    @property
    def pending(self):
        return self.writing or bool(self._reads)

    def read_notification(self, method, item):
        watch_work(self.channel, 'approved-read-identity')
        ident = _call_id(item.get('id'))
        args = item.get('arguments')
        require(self.approved_read and item.get('namespace') == self.namespace and type(args) is dict
                and args.get('file_id') == self.file_id, _ERROR)
        if method == 'item/started':
            watch_work(self.channel, 'approved-read-call-reused')
            require(ident not in self.read_seen and ident not in self.seen, _ERROR)
            watch_work(self.channel, 'approved-read-order')
            offset = args.get('offset_bytes', 0)
            require(type(offset) is int and (offset == 0 or offset in self._read_offsets)
                    and (args.keys() == {'file_id'} or
                         self.partial and args.keys() == {'file_id', 'offset_bytes'})
                    and item.get('status') == 'inProgress' and item.get('success') is None, _ERROR)
            watch_work(self.channel, 'approved-read-active-limit')
            require(self.active_read_count < MAX_ACTIVE_READS, _ERROR)
            self.read_seen.add(ident)
            self._reads[ident] = _ReadCall(dict(args), len(self.receipts) if offset else None)
            return
        watch_work(self.channel, 'approved-read-completion')
        call = self._reads.get(ident)
        require(method == 'item/completed' and call is not None and call.matches(args)
                and call.reply is not None and item.get('status') == 'completed'
                and item.get('success') is True and item.get('contentItems') == call.reply.items
                and call.continuation_version in (None, call.reply.version), _ERROR)
        del self._reads[ident]
        return call.reply

    def _read_request(self, params, request):
        watch_work(self.channel, 'approved-read-request')
        call = self._reads.get(_call_id(params.get('callId')))
        require(self.approved_read and call is not None and call.reply is None
                and call.matches(params.get('arguments')), _ERROR)
        version = len(self.receipts)
        # A new read sees the verified version at dispatch. A continuation must
        # still belong to the version that issued its offset.
        require(call.continuation_version in (None, version), _ERROR)
        watch_work(self.channel, 'approved-read-digest')
        raw = self.read_projection(self.target)
        limit = EXPANDED_EDIT_BYTES if self.partial else EDIT_BYTES
        require(type(raw) is bytes and len(raw) <= limit and b'\0' not in raw, _ERROR)
        try:
            text = raw.decode('utf-8')
        except UnicodeError as error:
            raise RecordError(_ERROR) from error
        read_sha = sha256(raw).hexdigest()
        expected = self.receipts[-1][1].after if self.receipts else self.preimage_sha256
        require(read_sha == expected, _ERROR)
        header = {'type':'inputText','text':'Approved copy SHA-256 ' + read_sha}

        def reply_for(items):
            return {'jsonrpc':'2.0','id':request,'result':{'success':True,'contentItems':items}}

        items = [header, {'type':'inputText','text':text}]
        reply = reply_for(items)
        offset = call.args.get('offset_bytes')
        next_offset = None
        if self.partial and (offset is not None or len(raw) > EDIT_BYTES or _reply_bytes(reply) >= 16384):
            offset = 0 if offset is None else offset
            end = min(offset + _READ_PAGE_BYTES, len(raw))
            while end < len(raw) and raw[end] & 0xc0 == 0x80:
                end -= 1
            next_offset = end if end < len(raw) else None
            paging = f'Bytes {offset} through {end} (exclusive) of {len(raw)}. '
            paging += f'Next byte offset: {end}' if next_offset is not None else 'End of file.'
            items = [header, {'type':'inputText','text':paging},
                     {'type':'inputText','text':raw[offset:end].decode('utf-8')}]
            reply = reply_for(items)
        require(_reply_bytes(reply) < 16384, _ERROR)
        self.requests.add(request)
        self.channel._send(reply)
        call.reply = _ReadReply(version, items, next_offset is None)
        self.read_verified = True
        if next_offset is not None:
            self._read_offsets.add(next_offset)

    def notification(self, method, item):
        if item.get('tool') == _READ_TOOL:
            if self.read_notification(method, item) is not None:
                return True
            return None
        watch_work(self.channel, 'edit-notification-prerequisite')
        require(not self.approved_read or self.read_verified or self._reads, _ERROR)
        watch_work(self.channel, 'edit-notification-tool')
        require(self.editor is not None and item.get('tool')==EDIT_TOOL
                and item.get('namespace') == self.namespace,_ERROR)
        watch_work(self.channel, 'edit-notification-id')
        ident = _call_id(item.get('id'))
        before, anchor, replacement = _edit_arguments(
            item.get('arguments'), self.file_id, channel=self.channel, stage='edit-notification-arguments',
            partial=self.partial_edit, allow_empty_anchor=self.pseudonym_work is not None,
            replacement_limit=self.replacement_limit, segment_limit=self.segment_limit,
            size_error=self.size_error)
        binding = (ident,before,anchor,replacement)
        if method=='item/started':
            watch_work(self.channel, 'edit-notification-start-binding')
            require(not self.writing and ident not in self.read_seen and
                    ident not in self.seen and
                    item.get('status')=='inProgress' and item.get('success') is None,_ERROR)
            self._edit_pending = binding
            self.seen.add(ident)
            return
        watch_work(self.channel, 'edit-notification-completion-binding')
        require(method=='item/completed' and self._edit_pending == binding, _ERROR)
        watch_work(self.channel, 'edit-notification-completion-result')
        require(item.get('status')=='completed' and item.get('success') is True and
                len(self.receipts)==len(self.seen),_ERROR)
        self._edit_pending = None
        return True

    def request(self, frame, turn):
        fields={'id','method','params'}
        require((frame.keys()==fields or (frame.keys()==fields|{'jsonrpc'} and frame['jsonrpc']=='2.0'))
                and frame.get('method')=='item/tool/call',_ERROR)
        params = frame.get('params')
        request = frame.get('id')
        require((type(request) is int and 0 <= request < 2**53) or
                (type(request) is str and request.isascii() and 0 < len(request) <= 128),_ERROR)
        watch_work(self.channel, 'approved-file-request-id')
        require(request not in self.requests, _ERROR)
        watch_work(self.channel, 'approved-file-request-binding')
        require(callback_fields(params,self.namespace) and
                params['threadId']==self.thread and params['turnId']==turn, _ERROR)
        if params['tool'] == _READ_TOOL:
            return self._read_request(params, request)
        require(self.editor is not None and params['tool'] == EDIT_TOOL
                and (not self.approved_read or self.read_verified), _ERROR)
        watch_work(self.channel, 'edit-arguments')
        ident = _call_id(params['callId'])
        before, anchor, replacement = _edit_arguments(
            params['arguments'], self.file_id, channel=self.channel, stage='edit-arguments',
            partial=self.partial_edit, allow_empty_anchor=self.pseudonym_work is not None,
            replacement_limit=self.replacement_limit, segment_limit=self.segment_limit,
            size_error=self.size_error)
        require(self._edit_pending == (ident,before,anchor,replacement)
                and len(self.receipts)+1 == len(self.seen), _ERROR)
        watch_work(self.channel, 'edit-preimage')
        if self.approved_read:
            expected = self.receipts[-1][1].after if self.receipts else self.preimage_sha256
            require(before == expected, _ERROR)
        current = self.read_projection(self.target)
        require(sha256(current).hexdigest() == before, _ERROR)
        if anchor == b'':
            require(current == b'', _ERROR)
        elif anchor is not None:
            limit = PSEUDONYM_RESULT_LIMIT if self.pseudonym_work is not None else EXPANDED_EDIT_BYTES
            size_error = RESULT_SIZE_ERROR if self.pseudonym_work is not None else _ERROR
            replacement = _anchored_replacement(current, anchor, replacement, limit=limit, size_error=size_error)
        after = sha256(replacement).hexdigest()
        require(before != after, _ERROR)
        self.requests.add(request)  # A failed or uncertain write is never retried in this turn.
        watch_work(self.channel, 'edit-native-proof')
        binding_sha = None
        if self.bound_worker:
            launch = self.editor.launch
            work = self.pseudonym_work
            binding = FileEditBinding(launch.digest(),launch.work_sha256,self.thread,turn,ident,request,
                                      work.commitment if work is not None else None,str(self.target),before,after)
            binding_sha = binding.digest()

            def authorize_bound_input():
                if work is not None:
                    work.authorize_edit(self.thread,turn,self.target)
                    work.check_text(replacement.decode('utf-8'))
                else:
                    require(self.read_verified and self.channel.thread_id == self.thread and
                            self.channel.work_turn_id == turn and
                            sha256(self.read_projection(self.target)).hexdigest() == before, _ERROR)
                    if self.authorize_write is not None:
                        self.authorize_write(self.thread,turn,self.target)

            authorize_bound_input()
            receipt = self.editor.apply(before,replacement,authorize_input=authorize_bound_input,
                                        binding=binding)
        elif self.authorize_write is None:
            receipt = self.editor.apply(before,replacement)
        else:
            def authorize_input():
                self.authorize_write(self.thread, turn, self.target)

            authorize_input()
            receipt = self.editor.apply(before,replacement,authorize_input=authorize_input)
        watch_work(self.channel, 'edit-effect-confirmation')
        require(type(receipt) is FileEditReceipt and (receipt.before,receipt.after)==(before,after) and
                receipt.binding_sha256 == binding_sha and sha256(self.read_projection(self.target)).hexdigest()==after,_ERROR)
        self.receipts.append((ident,receipt))
        self._read_offsets.clear()
        watch_work(self.channel, 'edit-reply')
        self.channel._send({'jsonrpc':'2.0','id':request,'result':{'success':True,'contentItems':[
            {'type':'inputText','text':'Edit applied to approved copy. SHA-256 '+after}]}})

    def postimages(self):
        watch_work(self.channel, 'approved-file-turn-pending')
        require(not self.pending, _ERROR)
        watch_work(self.channel, 'approved-file-postimage')
        require(self.receipts and len(self.receipts) == len(self.seen), _ERROR)
        after = self.receipts[-1][1].after
        require(sha256(self.read_projection(self.target)).hexdigest()==after,_ERROR)
        return {str(self.target):after}

    def closed_digest(self, members):
        self.postimages()
        children = {receipt.child for _,receipt in self.receipts}
        require(len(children)==len(self.receipts) and children.issubset(members),_ERROR)
        if self.bound_worker:
            bindings = {receipt.binding_sha256 for _,receipt in self.receipts}
            require(None not in bindings and len(bindings) == len(self.receipts),_ERROR)
        return canonical_list_digest({'call_sha256':schema.digest(ident),'native':receipt.record()}
                                     for ident,receipt in self.receipts)


class PlannedFileEdits:
    """Bind each call to its approved file; native edits run synchronously at dispatch."""

    def __init__(self, channel, thread, targets, read_projection, editor, *, namespace=None):
        self.channel = channel
        self.routes = {
            file_id: FileEditCalls(channel, thread, target, read_projection, editor(target),
                                   file_id=file_id, preimage_sha256=before, namespace=namespace, partial=True)
            for file_id, (target, before) in targets.items()
        }
        require(self.routes and len({route.target for route in self.routes.values()}) == len(self.routes), _ERROR)
        self._active = {}
        self.seen, self.requests = set(), set()

    @property
    def writing(self):
        return any(route.writing for route in self.routes.values())

    @property
    def active_read_count(self):
        return sum(route.active_read_count for route in self.routes.values())

    @property
    def pending(self):
        return bool(self._active)

    def _route(self, arguments):
        require(type(arguments) is dict and type(arguments.get('file_id')) is str
                and arguments['file_id'] in self.routes, _ERROR)
        return self.routes[arguments['file_id']]

    def notification(self, method, item):
        watch_work(self.channel, 'planned-file-notification-route')
        route = self._route(item.get('arguments'))
        watch_work(self.channel, 'planned-file-notification-id')
        ident = _call_id(item.get('id'))
        tool = item.get('tool')
        if method == 'item/started':
            watch_work(self.channel, 'planned-file-call-reused')
            require(ident not in self.seen, _ERROR)
            watch_work(self.channel, 'planned-file-call-overlap')
            if tool == _READ_TOOL:
                require(self.active_read_count < MAX_ACTIVE_READS, _ERROR)
            else:
                require(tool == EDIT_TOOL and not route.writing, _ERROR)
            route.notification(method, item)
            self._active[ident] = (route,tool)
            self.seen.add(ident)
            return
        watch_work(self.channel, 'planned-file-completion-unmatched')
        require(method == 'item/completed' and self._active.get(ident) == (route,tool), _ERROR)
        completed = route.notification(method, item)
        del self._active[ident]
        return completed

    def request(self, frame, turn):
        params, ident = frame.get('params'), frame.get('id')
        watch_work(self.channel, 'planned-file-request-id')
        require(type(ident) in (int, str) and ident not in self.requests, _ERROR)
        watch_work(self.channel, 'planned-file-request-route')
        require(type(params) is dict, _ERROR)
        route = self._route(params.get('arguments'))
        watch_work(self.channel, 'planned-file-request-order')
        call = _call_id(params.get('callId'))
        require(self._active.get(call) == (route,params.get('tool')), _ERROR)
        self.requests.add(ident)
        return route.request(frame, turn)

    def postimages(self):
        watch_work(self.channel, 'planned-file-turn-pending')
        require(not self.pending, _ERROR)
        watch_work(self.channel, 'planned-file-postimages')
        require(any(route.receipts for route in self.routes.values()), _ERROR)
        output = {}
        for route in self.routes.values():
            if route.receipts:
                output.update(route.postimages())
            else:
                actual = sha256(route.read_projection(route.target)).hexdigest()
                require(actual == route.preimage_sha256, _ERROR)
                output[str(route.target)] = actual
        return output

    def closed_digest(self, members):
        output = self.postimages()
        edited = {file_id: route for file_id, route in self.routes.items() if route.receipts}
        identities = [receipt.child for route in edited.values() for _, receipt in route.receipts]
        require(len(identities) == len(set(identities)), _ERROR)
        return schema.digest({'postimages':output,
                              'edits':{file_id:route.closed_digest(members)
                                       for file_id,route in edited.items()}})
