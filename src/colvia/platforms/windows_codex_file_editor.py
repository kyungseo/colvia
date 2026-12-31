"""Only the approved editing copy is writable by this release-owned worker."""

from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from ..codec import require
from ..execution import schema
from ..scoped_git_records import LIMIT
from .windows_codex_mxc_check import observe_job_file_edit
from .windows_codex_sealed_check import _CodexChecker
from .windows_job import JobMemberIdentity, PrimaryTokenObservation
from .windows_pseudonym_work import PSEUDONYM_EDIT_LIMIT, PSEUDONYM_RESULT_LIMIT, SINGLE_EDIT_FILE_ID

EDIT_TOOL = 'colvia_propose_file_edit'
NAMESPACE_TOOL = 'colvia_confirm_file_plan'
EDIT_BYTES = 8192
EXPANDED_EDIT_BYTES = 64 * 1024
EDIT_ANCHOR_BYTES = 2048
_ERROR = 'scoped-git-codex-file-edit-unproven'
_ACK = b'COLVIA_EDIT_APPLIED'

# The model controls the input bytes only. Pin the image, path and preimage
# outside the worker. Hold stdin until the native observer admits the policy.
_REPLACE_TEMPLATE = """
const fs = require('node:fs');
const {createHash} = require('node:crypto');
const [path, expected, denied_probe] = process.argv.slice(1);
const digest = data => createHash('sha256').update(data).digest('hex');
let size = 0;
const chunks = [];
process.stdin.on('data', chunk => {
    size += chunk.length;
    if (size > __EDIT_BYTES__) process.exit(2);
    chunks.push(chunk);
});
process.stdin.on('end', () => {
    if (!size) process.exit(2);
    try {
        fs.writeFileSync(denied_probe, 'unexpected permission', {flag:'r+'});
        process.exit(2);
    } catch (error) {
        if (error.code !== 'EPERM' && error.code !== 'EACCES') throw error;
    }
    const fd = fs.openSync(path, 'r+');
    try {
        if (fs.fstatSync(fd).size > __FILE_LIMIT__ || digest(fs.readFileSync(fd)) !== expected)
            process.exitCode = 2;
        else {
            const raw = Buffer.concat(chunks);
            for (let offset = 0; offset < raw.length;) {
                const count = fs.writeSync(fd, raw, offset, raw.length - offset, offset);
                if (count <= 0) throw Error('write stalled');
                offset += count;
            }
            fs.ftruncateSync(fd, raw.length);
            fs.fsyncSync(fd);
        }
    } finally {
        fs.closeSync(fd);
    }
    if (!process.exitCode) console.log('COLVIA_EDIT_APPLIED');
});
""".replace('__FILE_LIMIT__',str(LIMIT))
_REPLACE = _REPLACE_TEMPLATE.replace('__EDIT_BYTES__',str(EXPANDED_EDIT_BYTES))
_PSEUDONYM_REPLACE = _REPLACE_TEMPLATE.replace('__EDIT_BYTES__',str(PSEUDONYM_RESULT_LIMIT))


def approved_file_ids(targets):
    return {f'approved-file-{number}': target for number, target in enumerate(targets, 1)}


def edit_tool_spec(file_ids=(SINGLE_EDIT_FILE_ID,), *, partial=False, pseudonym=False,
                   empty_pseudonym_target=False):
    limit = PSEUDONYM_EDIT_LIMIT if pseudonym else EDIT_BYTES
    properties = {
        'file_id': {'type':'string','enum':list(file_ids)},
        'before_sha256': {'type':'string','pattern':'^[a-f0-9]{64}$'},
        'new_text': {'type':'string','minLength':0 if partial or pseudonym else 1,'maxLength':limit},
    }
    description = 'Request a replacement of an approved file ID using its current SHA-256.'
    if pseudonym:
        description += (f' Keep old_text within {EDIT_ANCHOR_BYTES} UTF-8 bytes and '
                        f'old_text plus new_text within {limit} UTF-8 bytes. '
                        'Await each result. Parse the JSON text. On success, use after_sha256 as '
                        'sha256 for read_result or before_sha256 for the next edit. '
                        'If the edit was rejected, follow the guidance and retry with the returned before_sha256.')
    if partial or pseudonym:
        properties['old_text'] = {'type':'string',
                                  'minLength':0 if pseudonym and empty_pseudonym_target else 1,
                                  'maxLength':EDIT_ANCHOR_BYTES}
        description += (' For a complete replacement, omit old_text and give non-empty new_text. '
                        'For one portion, give literal, unique old_text from the output file and its replacement new_text.')
    if pseudonym and empty_pseudonym_target:
        description += ' An explicitly empty old_text means a complete replacement only while the output file is empty.'
    return {'type':'function','name':EDIT_TOOL,'description':description,
            'inputSchema':{'type':'object','additionalProperties':False,
                           'required':['file_id','before_sha256','new_text'],'properties':properties}}


@dataclass(frozen=True)
class FileEditBinding:
    launch_sha256: str
    work_sha256: str
    thread: str
    turn: str
    tool_call: str
    tool_request: int | str
    grant_sha256: str | None
    target: str
    before: str
    after: str
    tool = EDIT_TOOL

    def digest(self):
        return schema.digest({'launch':self.launch_sha256,'work':self.work_sha256,'thread':self.thread,
                              'turn':self.turn,'tool':self.tool,'call':self.tool_call,
                              'request':self.tool_request,'grant':self.grant_sha256,'target':self.target,
                              'before':self.before,'after':self.after})

    def verify(self, launch, channel, target, before, replacement):
        require((self.grant_sha256 is not None) is launch.pseudonym, _ERROR)
        if launch.pseudonym:
            schema.sha(self.grant_sha256)
        require((launch.architecture == 'arm64' or launch.expanded_file_worker or
                 launch.x64_pseudonym_in_place) and
                launch.file_worker and launch.code_mode_host and
                (self.launch_sha256,self.work_sha256) == (launch.digest(),launch.work_sha256) and
                (self.thread,self.target,self.before,self.after) ==
                    (channel.thread_id,str(target),before,sha256(replacement).hexdigest()) and
                self.turn == channel.work_turn_id,_ERROR)


class NamespacePlanBinding(FileEditBinding):
    tool = NAMESPACE_TOOL

    def verify(self, launch, channel, target, before, replacement):
        require(launch.namespace_plan_sha256 is not None and
                str(launch.namespace_marker) == str(target) and self.grant_sha256 is None,_ERROR)
        super().verify(launch,channel,target,before,replacement)


@dataclass(frozen=True)
class FileEditReceipt:
    before: str
    after: str
    policy: str
    child: JobMemberIdentity
    token: PrimaryTokenObservation
    binding_sha256: str | None = None

    def record(self):
        return {'before':self.before,'after':self.after,'policy':self.policy,
                'child':self.child.record(),'token':self.token.record(),'closed':True,
                **({'binding':self.binding_sha256} if self.binding_sha256 is not None else {})}


class NamespacePlanReceipt(FileEditReceipt):
    """A private attestation write, separate from any project file receipt."""
    pass


class WindowsFileEditor:
    def __init__(self, files, launch, tools, node_sha256, channel, checkpoint, *,
                 target=None, verified_runtime=None):
        self.files, self.launch, self.tools = files, launch, tools
        self.channel, self.checkpoint = channel, checkpoint
        require((verified_runtime is not None) == launch.portable_in_place, _ERROR)
        self.runner = _CodexChecker(files,node_sha256,Path(str(launch.home)),
                                    architecture=launch.architecture,
                                    verified_runtime=verified_runtime)
        self.namespace_proof = launch.namespace_plan_sha256 is not None
        if self.namespace_proof:
            require(target is None and launch.expanded_file_worker, _ERROR)
            target = launch.namespace_marker
        elif target is None:
            target, = launch.writes
        else:
            require(launch.expanded_file_worker and target in launch.writes, _ERROR)
        self.target = Path(str(target))

    def apply(self, before, replacement, *, authorize_input=None, binding=None):
        schema.sha(before)
        pseudonym = getattr(self.launch, 'pseudonym', False)
        if pseudonym:
            limit = PSEUDONYM_RESULT_LIMIT
        else:
            limit = EXPANDED_EDIT_BYTES if self.launch.expanded_file_worker and not self.namespace_proof else EDIT_BYTES
        require(type(replacement) is bytes and 0 < len(replacement) <= limit,_ERROR)
        self.checkpoint()
        self.channel._guard()
        parent = self.channel.child
        require(self.launch.file_worker and (authorize_input is None or callable(authorize_input)), _ERROR)
        binding_sha = None
        if self.launch.architecture == 'arm64' or self.launch.expanded_file_worker or self.launch.x64_pseudonym_in_place:
            from .windows_codex_job_monitor import JobMonitor

            monitor = self.channel.job_monitor
            binding_type = NamespacePlanBinding if self.namespace_proof else FileEditBinding
            require(self.launch.code_mode_host and callable(authorize_input) and type(binding) is binding_type and
                    type(monitor) is JobMonitor and monitor.handles.pid == parent.pid, _ERROR)
            binding.verify(self.launch,self.channel,self.target,before,replacement)
            binding_sha = binding.digest()
        else:
            require(self.launch.architecture == 'x64' and self.launch.code_mode_host and binding is None, _ERROR)
        if authorize_input is not None:
            authorize_input()
        checker = self.runner
        paths = checker.inspect_tools(self.tools)
        # Only system executable paths go into the policy. The runner/Node
        # images are pinned below and no model path becomes an argv value.
        shell = Path(dict(self.launch.environment)['SYSTEMROOT'])/'System32'/'WindowsPowerShell'/'v1.0'/'powershell.exe'
        requests = Path(str(self.launch.scratch.parent))/'edit-worker-requests'
        if not requests.exists():
            self.files.create_directory(requests)
        self.files.private_directory(requests)
        settings = {'tools':self.tools,'shell':shell,'requests':requests,'auth_root':str(self.launch.home)}
        edit = self.target.parent if self.namespace_proof else Path(str(self.launch.edit))
        scratch = Path(str(self.launch.scratch))
        invocation = binding_sha[:32] if binding_sha is not None else uuid4().hex
        probe = requests/(invocation+'.outside')
        probe_original = b'colvia file worker off-scope sentinel'
        create_output = getattr(self.files,'create_private_output',self.files.create)
        create_output(probe,probe_original)
        script = _PSEUDONYM_REPLACE if pseudonym else _REPLACE
        args = [paths['checker'],'-e',script,self.target,before,probe]
        # The directory and file stay pinned against rename/delete while
        # the worker opens the same NTFS file for modification.
        api = self.files.api
        with api.ancestors(self.target),api.opened(self.target,access=0x20080,share=3) as handle:
            initial = api.state(handle,self.target)
            api.private(handle)
            require(not initial['directory'] and initial['links']==1 and
                    sha256(self.files.read(self.target,LIMIT)).hexdigest()==before,_ERROR)
            observe_parent = nullcontext(monitor.handles) if binding_sha is not None else parent_observation(parent)
            with observe_parent as outer:
                audit = retained = None

                def before_file_input():
                    self.checkpoint()
                    if authorize_input is not None:
                        authorize_input()

                @contextmanager
                def observe(files, request, raw, node):
                    def admit():
                        nonlocal retained
                        before_file_input()
                        if binding_sha is not None:
                            binding.verify(self.launch,self.channel,self.target,before,replacement)
                            require(retained is None and self.channel.job_monitor is monitor and
                                    observed.work_job is outer and observed.work_child is not None, _ERROR)
                            retained = monitor.retain_edit_worker(observed.work_child)

                    with observe_job_file_edit(files,request,raw,node,outer,self.target,receive,
                                               before_file_input=admit) as (log,observed):
                        yield log,observed

                def receive(sealed):
                    nonlocal audit
                    require(audit is None,_ERROR)
                    audit = sealed

                with self.channel.quiet_work(17):
                    result = checker.request(edit,scratch,settings,args,allowed=(self.target,),
                        seconds=15,request_id=invocation,observe_final=observe,parent_job=parent.job,
                        input_bytes=replacement,observe_health=self.channel._guard)
            require(result.code==0 and result.stdout.strip()==_ACK and not result.stderr and audit is not None,_ERROR)
            current = api.state(handle,self.target)
            require(current['identity']==initial['identity'] and not current['directory'] and current['links']==1,_ERROR)
            written = self.files.read(self.target,LIMIT)
            require(written==replacement and self.files.read(probe,len(probe_original))==probe_original,_ERROR)
        self.checkpoint()
        self.channel._guard()
        policy, member, token = audit
        if binding_sha is not None:
            require(retained is not None and retained.identity == member and
                    retained.observed_token == token and retained.exit_code() == 0, _ERROR)
            monitor.release_edit_worker(retained)
        receipt_type = NamespacePlanReceipt if self.namespace_proof else FileEditReceipt
        return receipt_type(before,sha256(written).hexdigest(),policy,member,token,binding_sha)


@contextmanager
def parent_observation(child):
    handles = child.duplicate_observation_handles()
    try:
        require(handles.matches_assigned_child() and not handles.snapshot().root_exited,_ERROR)
        yield handles
    finally:
        handles.close()

