"""Read only the reference files already approved for this protected Work."""
from ..codec import require
from ..scoped_git_records import check_reference_metadata
from .windows_codex_edit_calls import FileEditCalls, _call_id, _READ_TOOL
from .windows_codex_startup_channel import mark_work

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
        self.active = None
        self.seen, self.requests, self.read = set(), set(), set()

    @property
    def pending(self):
        return self.active is not None or self.edits.pending

    def _route(self, arguments):
        if type(arguments) is not dict or type(arguments.get('file_id')) is not str:
            return None
        return self.routes.get(arguments['file_id'])

    def notification(self, method, item):
        ident = _call_id(item.get('id'))
        if method == 'item/started':
            require(ident not in self.seen, _ERROR)
            self.seen.add(ident)
        route = self._route(item.get('arguments'))
        if route is None:
            require(self.active is None, _ERROR)
            return self.edits.notification(method,item)
        require(item.get('tool') == _READ_TOOL, _ERROR)
        if method == 'item/started':
            require(not self.pending, _ERROR)
            route.notification(method,item)
            self.active = route, ident
        else:
            require(self.active == (route,ident), _ERROR)
            completed_read = route.notification(method,item)
            self.active = None
            if route.read_next is None:
                self.read.add(route.file_id)
                mark_work(self.channel,approved_reference_reads=len(self.read))
            return completed_read

    def request(self, frame, turn):
        params, ident = frame.get('params'), frame.get('id')
        require(type(params) is dict and type(ident) in (int,str) and ident not in self.requests, _ERROR)
        self.requests.add(ident)
        route = self._route(params.get('arguments'))
        if route is None:
            require(self.active is None, _ERROR)
            return self.edits.request(frame,turn)
        require(params.get('tool') == _READ_TOOL and self.active == (route,params.get('callId')), _ERROR)
        return route.request(frame,turn)

    def postimages(self):
        require(self.active is None, _ERROR)
        return self.edits.postimages()

    def closed_digest(self, members):
        require(self.active is None, _ERROR)
        return self.edits.closed_digest(members)
