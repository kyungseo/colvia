"""Apple silicon Codex pseudonym Work. Only Colvia edits the single bound copy."""
from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
from time import monotonic
import stat
from uuid import uuid4

from ..codec import RecordError, canonical_bytes, decode_canonical, require
from ..codex_copy_diagnostics import UNEXPECTED_NOTICE, codex_diagnostics
from ..pseudonym_builtin_check import require_builtin_check
from ..pseudonym_intake import verify_source
from ..records import link
from ..scoped_git_records import mac_codex_policy_binding, pseudonym_receipt, pseudonym_target
from .claude_copy_tools import HostTools
from .codex_managed_policy import MANAGED_POLICY_ISSUES
from .darwin_claude_installed import _observe_sigterm
from .darwin_claude_pptx import new_provider
from .darwin_codex_process import Guard
from .darwin_codex_protocol import (ACCOUNT_ISSUES, HOST_TOOLS, PROFILE, Protocol, checked_environment,
                                     closure_failure, command, copy_failure, sandbox, thread_frame)
from .darwin_pptx_sealed import BUILTIN_POLICY, SealedPptxChecker, inspect_apple_sandbox
from .darwin_scoped_goal import ApprovedGoal, BoundGoal
from .darwin_scoped_native import DarwinNativePort, NativePolicy
from .darwin_work_processes import DarwinCommandlessProcesses
from .runtime_channel import RuntimeChannel
from .windows_pseudonym_work import ERROR, PSEUDONYM_RESULT_LIMIT, open_pseudonym_work, owner_inputs


def _digest(value):
    return sha256(canonical_bytes(value)).hexdigest()


class _Backend:
    """No generic native editor. Only the sealed built-in checker uses this backend."""
    def __init__(self, files, processes):
        self.checker = SealedPptxChecker(files, processes)

    def inspect(self, tools):
        inspect_apple_sandbox(tools['mxc'])

    def spawn(self, kind, request, expected, tools, deadline, launch):
        require(kind=='checker' and self.checker.builtin, ERROR)
        return self.checker.spawn(request, expected, tools, deadline, launch)

    def confirm_checker(self, request, applied):
        return self.checker.proof


_INSTRUCTIONS = (
    '\nUse only Colvia copy tools. Call prepare_copy and await each tool result. '
    'If pending_review, stop. Once ready, read all relevant parts of the approved copy. '
    'If previous_result_sha256 is present, read that exact previous review with read_result before editing. '
    'Use edit_copy for your pseudonymized Markdown. Do not infer or restore hidden values. '
    'For long documents, insert a unique continuation marker and replace it with one section at a time '
    'using old_text and the last after_sha256 as before_sha256. Remove the marker on the last edit. '
    'Check the final after_sha256 with read_result before ending the turn.'
)


class CopyPort(DarwinNativePort):
    codex_copy_only = True
    pseudonym_documents = True

    def __init__(self, entry, service):
        self.entry, self.service = entry, service
        self.files = service.authority.files
        self._binding = None
        processes = DarwinCommandlessProcesses()
        super().__init__(_Backend(self.files,processes),
                         editor_policy=NativePolicy(_digest(PROFILE),_digest(list(HOST_TOOLS))),
                         checker_policy=BUILTIN_POLICY, processes=processes)

    @contextmanager
    def bind_approved(self, directory, plan, goal, checkpoint):
        from .darwin_codex_in_place import codex_home

        require(self._binding is None and type(goal) is ApprovedGoal and callable(checkpoint),ERROR)
        checkpoint()
        head, chain = self.service.get(plan['work'])
        revision = chain.get('revision')
        record, approval = chain['plan'], chain['approval']
        require(head is chain.get('start') and self.service.edit_root(head)==directory and
                record.payload==plan and record.ref.sha256==goal.plan_sha256 and
                approval.ref.sha256==goal.approval_sha256 and
                (revision.ref.sha256 if revision is not None else None)==goal.revision_sha256 and
                link(head,'previous')==(revision or approval).ref,ERROR)
        require_builtin_check(plan)
        target, = pseudonym_target(plan['preimages'])
        path = directory/'editing'/target
        with open_pseudonym_work(self.service,record,checkpoint,
                                 lambda:self.files.read(path,PSEUDONYM_RESULT_LIMIT),new_provider) as work:
            work.verify_approval()
            require(work.driver.ready() is True and work.grant.get('manual_review') is True,ERROR)
            locator = verify_source(self.service,work.root,work.grant)
            require(locator is not None,ERROR)
            original = Path(decode_canonical(locator))
            private = (work.root, original, self.service.ws.root, path.parent)
            profile = codex_home(self.entry)
            self.files.private_directory(profile)
            require(self.files.read(profile/'config.toml',1)==b'' and
                    not os.path.lexists(profile/'AGENTS.md'),ERROR)
            try:
                auth = (profile/'auth.json').lstat()
            except FileNotFoundError:
                raise RecordError('scoped-git-codex-login-required') from None
            require(stat.S_ISREG(auth.st_mode) and auth.st_nlink==1 and auth.st_uid==os.getuid()
                    and not auth.st_mode & 0o077, 'scoped-git-codex-login-required')
            approved = ApprovedGoal(goal.plan_sha256,goal.approval_sha256,
                                    goal.revision_sha256,goal.text + _INSTRUCTIONS)
            require(work.driver.safe_for_agent(approved.text) is True,ERROR)
            host = HostTools(work,self.files,path,str(uuid4()))
            self._binding = (host,profile,private,approved)
            try:
                yield {'tools':HOST_TOOLS,'copy_host':host}, approved
            finally:
                self._binding = None

    def prepare_check(self, plan):
        head, chain = self.service.get(plan['work'])
        require(head is chain.get('session') and chain['plan'].payload==plan, ERROR)
        require_builtin_check(plan)
        root,_,_,_ = owner_inputs(self.service,chain['plan'])
        self.backend.checker.prepare(root,plan['preimages'],plan)

    def start_approved(self, launch, goal, tools):
        from .darwin_codex_in_place import codex_home, verify_tools

        require(self._binding is not None,ERROR)
        host, profile, private, approved = self._binding
        self._binding = None
        require(goal is approved and launch.provider=='codex' and launch.tools==HOST_TOOLS and
                launch.cwd==launch.scratch and launch.writes==(host.target,) and
                launch.session==host.session and launch.initial_frame==thread_frame(launch.scratch,host)
                and launch.argv==command(tools['agent']['path'],launch.scratch)
                and codex_home(self.entry)==profile, ERROR)
        argv = sandbox(launch.argv,profile,launch.scratch,private)
        signatures = verify_tools(tools)
        bound = BoundGoal(launch,goal)
        host.work.verify_approval()
        result = None
        try:
            with _observe_sigterm() as cancellation, checked_environment(launch.scratch,profile) as env:
                result = _execute(bound,host,profile,private,argv,env,signatures,tools,cancellation)
        except Exception:
            if result is None:
                raise
            _refuse(result,'scoped-git-codex-ca-changed')
        try:
            require(verify_tools(tools)==signatures and codex_home(self.entry)==profile,ERROR)
        except Exception:
            _refuse(result,'scoped-git-codex-runtime-changed')
        return result


def _refuse(result, code, *, issued=True):
    if 'first_failure' not in result:
        result['post_goal_refused' if issued else 'pre_goal_refused'] = True
        result['first_failure'] = code


def _execute(bound,host,profile,private,argv,env,signatures,tools,check_cancel):
    launch = bound.launch
    first_deadline = monotonic()+60
    guard = Guard(launch,profile,private,signatures,first_deadline)
    result = {'launch_sha256':launch.digest(),'session':launch.session,'child':'closed'}
    try:
        process = guard.start(argv,launch.scratch,env)
    except Exception as error:
        if guard.process is None:
            raise
        raise closure_failure(copy_failure(error),guard.diagnostic('launch-prepared')) from None

    def observe():
        check_cancel()
        guard.observe()

    def callback():
        check_cancel()
        guard.authorize_callback()
        if protocol.last_passed_step == 'turn-started':
            protocol.last_passed_step = 'helper-verified'
        host.work.verify_approval()

    channel = protocol = None
    refused_notice = None
    try:
        channel = RuntimeChannel(process,deadline=first_deadline)
        protocol = Protocol(channel,observe,first_deadline)
        protocol.startup(launch,profile,host)
        host.work.verify_approval()
        check_cancel()
        # The owner may be reviewing the previous revision. Monitor the same
        # owned processes while waiting, without respawning or resending a turn.
        guard.deadline = protocol.deadline = channel.deadline = float('inf')
        channel.begin_idle_phase(1800,observe=observe)
        protocol.run(host,bound.goal,callback)
        require(guard.seen_host, ERROR)
        channel._observe = None
        channel.complete(monotonic()+8)
        protocol.last_passed_step = 'provider-exited'
    except Exception as error:
        issued = protocol is not None and protocol.issued
        _refuse(result,copy_failure(error),issued=issued)
        if result['first_failure'] == UNEXPECTED_NOTICE:
            refused_notice = getattr(error,'_colvia_codex_notice',None)
        code = getattr(error,'code',None)
        if type(code) is str and (code in MANAGED_POLICY_ISSUES or not issued and code in ACCOUNT_ISSUES):
            result['start_issue'] = code
    finally:
        # Snapshot the last live observation before cleanup changes the view.
        # Teardown can never turn a prior rejection into a protected result.
        step = protocol.last_passed_step if protocol is not None else 'root-verified'
        issued = protocol is not None and protocol.issued
        try:
            snapshot = codex_diagnostics(guard.diagnostic(step))
            if snapshot and type(refused_notice) is dict:
                fields = snapshot['codex_diagnostic']
                if refused_notice.keys() <= {'notice_kind','error_kind'}:
                    snapshot = codex_diagnostics({'codex_diagnostic':fields | refused_notice}) or snapshot
            result.update(snapshot)
        except Exception:
            # A diagnostic is optional. It must never interrupt owned cleanup.
            pass
        try:
            if channel is not None:
                channel.close()
        except Exception:
            _refuse(result,'scoped-git-codex-channel-close-failed',issued=issued)
        finally:
            try:
                result['closure'] = guard.finish(bound,argv,tools['agent']['sha256'])
            except Exception as error:
                raise closure_failure(result.get('first_failure',copy_failure(error)),result) from None
            if guard.io_failed is True:
                _refuse(result,'scoped-git-codex-channel-close-failed',issued=issued)

    if 'pre_goal_refused' in result or 'post_goal_refused' in result:
        return result
    try:
        result.update(codex_diagnostics(guard.diagnostic('closure-verified')))
        return _complete(result,host,bound,protocol,check_cancel)
    except Exception:
        _refuse(result,'scoped-git-codex-result-unverified')
        return result


def _complete(result,host,bound,protocol,check_cancel):
    launch = bound.launch
    check_cancel()
    work = host.work
    work.verify_approval()
    root,grant,_,_ = owner_inputs(work.service,work.plan)
    require(root==work.root and grant==work.grant,ERROR)
    current = sha256(host.read_target(host.target_stamp)[0]).hexdigest()
    if work.delivered is None:
        require(host.pending_seen and host.edited is None and current==work.initial,ERROR)
        receipt = None
    else:
        receipt = work.finish(host.edited)
        pseudonym_receipt(receipt)
        require(current==receipt['edit_sha256'] and receipt['copy_sha256']==grant['preview_sha256']
                and receipt['grant_sha256']==work.plan.payload['pseudonym_grant'],ERROR)
    closure = result['closure']
    status = protocol.provider_policy_status
    evidence = {
        'approved_effect':[current,receipt],
        'unapproved_unchanged':[grant['source_sha256'],grant['names_sha256']],
        'auth_boundary':[closure['boundary_sha256'],closure['policy_sha256']],
        'no_extension_execution':[closure['evidence_sha256'],launch.digest(),protocol.audit],
        'managed_settings_checked':[protocol.initial,protocol.thread,protocol.turn,status],
    }
    probes = {k:{'pass':True,'sha256':_digest(v)} for k,v in evidence.items()}
    binding = mac_codex_policy_binding(status,launch.digest(),_digest(probes),closure['evidence_sha256'])
    return dict(result,exit=closure['returncode'],policy_sha256=closure['policy_sha256'],
                provider_policy_status=status,mac_codex_policy_sha256=binding,
                probes=probes,provider=protocol.response,provider_session_id=protocol.thread,
                codex_feature_audit=protocol.audit,approved_goal_sha256=bound.goal.digest(),
                bound_launch_sha256=bound.digest(),pseudonym=receipt,review_pending=receipt is None)


def port(entry, service, scope):
    require((scope['agent'],scope['profile'])==('codex',PROFILE) and service is not None, ERROR)
    return CopyPort(entry,service)

