"""Seatbelt-sealed Node checker for the Mac PPTX Work."""

from hashlib import sha256
import json
from pathlib import Path
import stat
from subprocess import TimeoutExpired

from ..codec import RecordError, canonical_bytes, require
from ..protected_tools import _mac_sign
from ..scoped_git_records import pseudonym_target
from ..release_protected_tools import APPLE_SANDBOX_PATH, APPLE_SANDBOX_REQUIREMENT, MAC_PPTX_INSTALLED_NODE
from .darwin_runtime_policy import overlaps
from .darwin_scoped_git import inspect_approved_darwin_tool
from .darwin_scoped_goal import _write_bytes
from .darwin_scoped_native import BoundChild, NativePolicy, directory_pin
from .darwin_scoped_process import AppliedPolicy
from .runtime_channel import RuntimeChannel
from ..pseudonym_limits import NAMES_LIMIT
from .windows_pseudonym_work import SOURCE_LIMIT

ERROR = 'scoped-git-check-entry-unproven'
SANDBOX = APPLE_SANDBOX_PATH
_POLICY = '''(version 1)
(deny default)
(allow process-exec (literal (param "BIN")))
(allow process-info* (target self))
(allow signal (target same-sandbox))
(allow sysctl-read)
(allow file-read-metadata)
(allow file-read-data (require-all (literal "/") (vnode-type DIRECTORY)))
(allow file-read* (literal (param "BIN")) (subpath (param "SEALED")) (subpath (param "SCRATCH"))
    (subpath "/System/Library") (subpath "/usr/lib") (subpath "/private/var/db/dyld")
    (subpath "/private/var/db/timezone") (literal "/dev/null") (literal "/dev/random") (literal "/dev/urandom"))
(allow file-write* (subpath (param "SCRATCH")))
(allow file-write-data (literal "/dev/null"))
'''
# Only the release's wrapper sees the file paths. It clears them before the
# project checker is loaded and conveys only permission outcomes to the host.
_WRAPPER = r"""
const fs=require('node:fs'), net=require('node:net');
const [sealed,scratch,privateRoot,approved] = process.argv.slice(1);
const path=require('node:path');
const denied = e => e && ['EPERM','EACCES'].includes(e.code);
function reject(action) {
  try { action(); return false; } catch(e) { return denied(e); }
}
fs.writeFileSync(path.join(scratch,'seatbelt-positive'), 'ok', {flag:'wx'});
const target = path.join(sealed,approved);
const readable = fs.readFileSync(target).length > 0;
const immutable = reject(() => fs.closeSync(fs.openSync(target,'r+')));
const hidden = ['source.pptx','names.json'].map(name =>
  reject(() => fs.closeSync(fs.openSync(path.join(privateRoot,name),'r'))));
const server=net.createServer();
server.once('error', error => {
  console.log(JSON.stringify({readable,immutable,hidden,network:denied(error)}));
  if (!readable || !immutable || !hidden.every(Boolean) || !denied(error)) return process.exit(2);
  process.stdin.once('data', input => {
    if (input.toString() !== 'check\n') return process.exit(2);
    const script=path.join(sealed,'check.cjs');
    process.argv=[process.execPath,script];
    require(script);
  });
});
server.listen(0,'127.0.0.1',()=>process.exit(2));
"""
POLICY = NativePolicy(sha256(_POLICY.encode()).hexdigest(), sha256(_WRAPPER.encode()).hexdigest())


def inspect_apple_sandbox(tool):
    """Verify the Apple system executor and the image approved for this Work."""
    path = Path(SANDBOX)
    try:
        info = path.lstat()
        require(tool['path'] == SANDBOX and path.resolve(strict=True) == path
                and stat.S_ISREG(info.st_mode) and info.st_uid == 0
                and not info.st_mode & 0o022, ERROR)
        before = inspect_approved_darwin_tool(tool, role='mxc')
        require(before is not None, ERROR)
        _mac_sign(path, APPLE_SANDBOX_REQUIREMENT)
        require(inspect_approved_darwin_tool(tool, role='mxc') == before, ERROR)
    except (OSError, RecordError, TimeoutExpired):
        raise RecordError(ERROR) from None


class SealedPptxChecker:
    def __init__(self, files, processes):
        self.files, self.processes = files, processes
        self.proof = None
        self.owner_root = self.target = None

    def prepare(self, root, targets):
        self.target, = pseudonym_target(targets)
        self.owner_root = Path(root)

    def spawn(self, request, expected, tools, deadline, launch):
        require(request.argv == ('check.cjs',) and self.proof is None, ERROR)
        sealed, scratch = Path(request.sealed[0]), Path(request.scratch[0])
        checker=tools['checker']['path']
        root=self.owner_root
        require(root is not None and self.target is not None and self.files.directory_identity(root)
                and not any(overlaps(root,value) for value in (sealed,scratch,Path(checker))), ERROR)
        for name,limit in (('source.pptx',SOURCE_LIMIT),('names.json',NAMES_LIMIT)):
            require(bool(self.files.read(root/name,limit)),ERROR)
        require(directory_pin(sealed)==request.sealed and directory_pin(scratch)==request.scratch
                and inspect_approved_darwin_tool(tools['checker'],role='checker') is not None, ERROR)
        inspect_apple_sandbox(tools['mxc'])
        argv=[SANDBOX,'-D','BIN='+checker,'-D','SEALED='+str(sealed),'-D','SCRATCH='+str(scratch),
              '-p',_POLICY,checker,'--no-addons','-e',_WRAPPER,str(sealed),str(scratch),str(root),self.target]
        self.processes.checker_launch=tuple(argv)
        try:
            process=launch(argv,cwd=str(sealed),env={'PATH':'/usr/bin:/bin','TMPDIR':str(scratch)})
        finally:
            self.processes.checker_launch=None
        channel=RuntimeChannel(process,deadline=deadline)
        try:
            proof=channel.read(deadline)
            require(proof=={'readable':True,'immutable':True,'hidden':[True]*2,'network':True}, ERROR)
            from .darwin_pptx_in_place import observe_checker, verify_seatbelt_paths

            if tools['checker']['sha256']==MAC_PPTX_INSTALLED_NODE:
                observe_checker(process,tools['checker'],deadline)
            # A missing restored file cannot prove denial via open(). Check the
            # actual sandbox's decision at that owner-only path.
            verify_seatbelt_paths(process,{('file-read-data',root/'restored.md'):1})
            identity=self.processes.identity(process)
        except BaseException:
            channel.close()
            raise
        # The wrapper is waiting on the pipe. Only the registered child may
        # receive the one release frame, after the standard process checks.
        self.proof={'invocation_sha256':request.digest(),'input_sha256':request.input_sha256,
                    'sealed_complete':True,'network_denied':True}
        def release():
            try:
                _write_bytes(channel,b'check\n',deadline)
            finally:
                channel.close()

        return BoundChild(process,AppliedPolicy(expected,process.pid,identity['birth']),release)
