"""Read only the reference files already approved for this protected Work."""
from ..codec import require
from ..scoped_git_records import check_reference_metadata
from .windows_codex_edit_calls import FileEditCalls, MAX_ACTIVE_READS, _call_id, _READ_TOOL
from .windows_codex_file_editor import NAMESPACE_TOOL
from .windows_codex_namespace_plan import NamespacePlanCalls
from .windows_codex_startup_channel import mark_work, watch_work

_ERROR = 'scoped-git-codex-file-callback-unproven'


def reference_labels(launch, approved):
    require(launch.file_worker and not launch.pseudonym and type(approved) is dict and
            bool(approved), _ERROR)
    paths = [path for path, _ in approved.values()]
    require(len(set(paths)) == len(paths) and all(path != launch.edit and
            path.is_relative_to(launch.edit) and path not in launch.writes for path in paths), _ERROR)
    labels = {ident:path.relative_to(launch.edit).as_posix() for ident,(path,_) in approved.items()}
    require(list(labels) == [f'approved-reference-{i}' for i in range(1, len(labels) + 1)], _ERROR)
    check_reference_metadata(labels.values())
    return labels


class ReferenceReadCalls:
    def __init__(self, channel, thread, launch, approved, read_projection, edits):
        reference_labels(launch, approved)
        self.channel = channel
        self.edits = edits
        self.routes = {
            ident:FileEditCalls(channel,thread,path,read_projection,None,file_id=ident,
                                namespace=launch.tool_namespace,preimage_sha256=digest,partial=True)
            for ident,(path,digest) in approved.items()
        }
        self.active = {}
        self.seen, self.requests, self.read = set(), set(), set()

    @property
    def pending(self):
        return bool(self.active) or self.edits.pending

    def _namespace_active(self):
        return isinstance(self.edits, NamespacePlanCalls) and self.edits.writing

    def _route(self, arguments):
        if type(arguments) is not dict or type(arguments.get('file_id')) is not str:
            return None
        return self.routes.get(arguments['file_id'])

    def notification(self, method, item):
        ident = _call_id(item.get('id'))
        route = self._route(item.get('arguments'))
        tool = item.get('tool')
        if method == 'item/started':
            watch_work(self.channel, 'reference-call-reused')
            require(ident not in self.seen, _ERROR)
            watch_work(self.channel, 'reference-call-overlap')
            if tool == _READ_TOOL:
                require(not self._namespace_active() and
                        len(self.active)+self.edits.active_read_count < MAX_ACTIVE_READS, _ERROR)
            else:
                require(route is None and (tool != NAMESPACE_TOOL or not self.active), _ERROR)
        if route is None:
            require(ident not in self.active, _ERROR)
            completed = self.edits.notification(method,item)
        else:
            require(tool == _READ_TOOL, _ERROR)
            if method == 'item/started':
                route.read_notification(method,item)
                self.active[ident] = route
                completed = None
            else:
                require(self.active.get(ident) is route, _ERROR)
                reply = route.read_notification(method,item)
                del self.active[ident]
                if reply.eof:
                    self.read.add(route.file_id)
                    mark_work(self.channel,approved_reference_reads=len(self.read))
                completed = True
        if method == 'item/started':
            self.seen.add(ident)
        return completed

    def request(self, frame, turn):
        params, ident = frame.get('params'), frame.get('id')
        watch_work(self.channel, 'reference-request-id')
        require(type(ident) in (int,str) and ident not in self.requests, _ERROR)
        watch_work(self.channel, 'reference-request-binding')
        require(type(params) is dict, _ERROR)
        self.requests.add(ident)
        route = self._route(params.get('arguments'))
        call = _call_id(params.get('callId'))
        if route is None:
            require(call not in self.active and
                    (params.get('tool') != NAMESPACE_TOOL or not self.active), _ERROR)
            return self.edits.request(frame,turn)
        require(params.get('tool') == _READ_TOOL and self.active.get(call) is route
                and not self._namespace_active(), _ERROR)
        return route.request(frame,turn)

    def postimages(self):
        watch_work(self.channel, 'reference-turn-pending')
        require(not self.active, _ERROR)
        return self.edits.postimages()

    def closed_digest(self, members):
        watch_work(self.channel, 'reference-turn-pending')
        require(not self.active, _ERROR)
        return self.edits.closed_digest(members)
