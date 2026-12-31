"""Source candidate for reviewed, approval-scoped Git file changes."""

import base64
import io
import json
import os
from contextlib import contextmanager
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
import re
from subprocess import TimeoutExpired
import sys
from uuid import uuid4

from .adapters.git import HeadUnavailable, PENDING_OPERATIONS, inspect_executable, read_file
from .bodies import body_bytes, ingest_body
from .codec import RecordError, canonical_bytes, require
from .platforms.owned_install_files import checked_directory, directory_pin, present
from .connection import PROJECT_KEY, workspace_key
from .effects import PENDING, ExternalEffectPending, guard
from .managed_inputs import metadata, read_input
from .records import application_registry, link, record, text
from .pseudonym_builtin_check import (CHECK_ENV, CHECK_FILE, CONFLICT_ERROR, builtin_inputs,
                                      default_requested, is_builtin_check)
from .scoped_copy_retention import EDITING_COPY_PIN, EditingCopies
from .scoped_git_interruption import Interruption, claude_failure_step, claude_frame_failure, first_failure, observation
from .scoped_git_attributes import attribute_evidence, explicit_line_endings, require_line_endings
from .scoped_git_records import (SESSION_ABANDONED, CLOSED_SESSION_REQUIRED,
                                 LIMIT, MODE, PREFIX, REVISION_STATEMENT_LIMIT, TOTAL_LIMIT,
                                 CODEX_PROVIDER_POLICY_STATES, NODE_INPUT_ENV, NODE_INPUT_MANIFEST, PSEUDONYM_ADMISSIONS, PSEUDONYM_NEW_TARGET_PLAN, PSEUDONYM_PLANS,
                                 held_mac_codex_copy,
                                 WINDOWS_CLAUDE_FLAT_PLAN, WINDOWS_CLAUDE_EXPANDED_PLAN,
                                 change_intent, check_input_count, check_plan, namespace_only, new_parents, validate_ancestors,
                                 editable_names, file_record, filename, linked_files, namespace_key, scoped_paths, uses_expanded_paths,
                                 installed_claude_tool, pseudonym_receipt, pseudonym_target, revision_goal, validate_claude_launch,
                                 revision_predecessor, session_proof_version, validate_copy_plan, windows_claude_copy,
                                 digest as require_digest)
from .storage.sqlite import _token
from .work import WorkService


_STAGE_ROW = re.compile(
    rb'(?P<row>[A-Za-z?] [0-7]{6} (?:[0-9a-f]{40}|[0-9a-f]{64}) [0-3]\t(?P<path>[^\0]+))\0'
    rb'  ctime: [^\r\n]*\r?\n  mtime: [^\r\n]*\r?\n  dev: [^\r\n]*\r?\n  uid: [^\r\n]*\r?\n'
    rb'  size: [0-9]+\tflags: (?P<flags>[0-9a-f]+)\r?\n'
)


def blocking_scoped_work(store, error):
    # PublicationRefused keeps the validator's concrete observation as its cause.
    if not isinstance(error, ExternalEffectPending):
        error = error.__cause__
    if not isinstance(error, ExternalEffectPending) or error.pending is None:
        return None
    ref = error.pending
    if ref.kind != 'scoped-git.effect':
        return None
    registry = application_registry()
    def read(kind, current):
        require(current.kind=='scoped-git.'+kind,'scoped-git-invalid-chain')
        return registry.inspect(current,store.load(current),required=True)

    for kind in ('effect','submission','session','start'):
        ref = link(read(kind,ref),'previous')
    if ref.kind=='scoped-git.revision':
        ref = link(read('revision',ref),'approval')
    ref = link(read('approval',ref),'previous')
    require(ref.kind == 'scoped-git.plan', 'scoped-git-invalid-chain')
    return registry.inspect(ref,store.load(ref),required=True).payload['work']


def tool_identity(path, *, role):
    if sys.platform == 'win32':
        from .platforms.windows_scoped_git import opened_tool

        with opened_tool(Path(path),role) as identity:
            return identity
    path, stamp, digest = inspect_executable(Path(path))
    return {'path':str(path), 'identity':asdict(stamp), 'sha256':digest}


def _codex_arm64_file_review(plan):
    admission = plan.payload.get('admission', {})
    return plan.ref.version == 4 and (admission.get('os'), admission.get('architecture'), admission.get('agent')) == (
        'windows', 'arm64', 'codex')


def _codex_windows_expanded_review(plan):
    admission = plan.payload.get('admission', {})
    return plan.ref.version == 5 and (admission.get('os'), admission.get('agent')) == ('windows','codex')


def _codex_namespace_review(plan):
    return _codex_windows_expanded_review(plan) and namespace_only(plan.payload['changes'],plan.payload['renames'])


def _require_codex_namespace_proof(plan, session):
    required = _codex_namespace_review(plan)
    require(('namespace_proof_sha256' in session) is required,'scoped-git-codex-namespace-plan-unproven')
    if required:
        require_digest(session['namespace_proof_sha256'])


class ProtectedLayoutLimit(RecordError):
    """A known protected-mode limitation, not missing Git evidence."""


def _require_tracked_blob(entry):
    if entry is None or entry[:2] == [b'100755',b'blob']:
        raise ProtectedLayoutLimit('scoped-git-tracked-regular-required')


def require_available_index(topology, registrations, *, ordinary=False):
    gitdir = Path(topology.gitdir.path)
    common = Path(topology.common.path)
    primary = gitdir == common == Path(topology.root.path)/'.git'
    linked = gitdir != common and gitdir.parent == common/'worktrees'
    require((primary or linked) and sum(item.gitdir == topology.gitdir for item in registrations)==1,
            'scoped-git-unavailable-index')
    for name in (*PENDING_OPERATIONS,'index.lock','HEAD.lock'):
        require(not present(gitdir/name),'scoped-git-unavailable-index')
    require(not present(common/'packed-refs.lock'),'scoped-git-unavailable-index')
    if present(gitdir/'config.worktree'):
        if not ordinary:
            raise ProtectedLayoutLimit('scoped-git-unavailable-index')
        # Ordinary observation also checks the effective configuration via Git.policy.
        from .adapters.git import read_file
        read_file(gitdir/'config.worktree',4*1024*1024)


class ScopedGitWork:
    def __init__(self, store, workspace, authority, *, runner=None, tool_inspector=None):
        self.store, self.ws, self.authority = store, workspace, authority
        self.admit = None
        self.tool_inspector = tool_inspector
        self.approved_agent_policy = None
        self.select_start_tools = None
        self.installed_selection = None
        self.verify_closed_session = None
        self.prepare_approved_start = None
        self.verify_sealed_review = None
        self.core = WorkService(store, workspace)
        self.attempt = None
        if runner is None:
            from .platforms.windows_scoped_git import ScopedRunner
            runner = ScopedRunner(authority.files)
        self.runner = runner

    def current_binding(self):
        registration, topology, registrations = self.ws.verify()
        require(self.ws.git is not None and topology.kind == 'git','scoped-git-worktree-required')
        require_available_index(topology,registrations)
        return registration, topology

    def git_index_path(self, topology):
        gitdir = Path(topology.gitdir.path)
        raw = self.git('rev-parse','--path-format=absolute','--git-path','index',limit=32768)
        try:
            index = Path(raw.decode('utf-8').rstrip('\r\n'))
        except UnicodeDecodeError:
            raise RecordError('scoped-git-unavailable-index') from None
        require(index.is_absolute() and index == gitdir/'index','scoped-git-unavailable-index')
        return index

    def enrollment_key(self, registration):
        key = MODE+':'+self.ws.workspace
        if self.store.head(key) is None:
            previous = self.store.head(MODE)
            if previous and link(self.obj(previous),'registration')==registration:
                return MODE
        return key

    def git(self, *args, limit=64*1024, isolate_attributes=False):
        options = {'isolate_attributes':True} if isolate_attributes else {}
        return self.ws.git._run(self.ws.root, ('-c','core.hooksPath='+os.devnull,'--literal-pathspecs',*args),
                                limit=limit,**options).stdout

    def head_query(self, *args, limit):
        try:
            return self.git(*args,limit=limit)
        except RecordError as error:
            if error.code != 'git-observation-unavailable':
                raise
            raise HeadUnavailable(error.code) from error

    def entry(self, base, name):
        row = self.git('ls-tree','-z',base,'--',name,limit=4096).decode('utf-8')
        match = re.fullmatch('100644 blob ([0-9a-f]{40}|[0-9a-f]{64})\t'+re.escape(name)+'\x00', row)
        if not row or re.fullmatch('100755 blob (?:[0-9a-f]{40}|[0-9a-f]{64})\t'+re.escape(name)+'\x00',row):
            raise ProtectedLayoutLimit('scoped-git-tracked-regular-required')
        require(match is not None,'scoped-git-tracked-regular-required')
        return match[1]

    def verify_git_namespace(self, base, names):
        children = {}
        for name in names:
            parts = name.split('/')
            for end,part in enumerate(parts,1):
                parent = '/'.join(parts[:end-1])
                leaf = end==len(parts)
                children.setdefault(parent,{})[namespace_key(part)] = (part,leaf)

        # Do not use Git icase matching: it is not a Unicode-equivalence test,
        # and ls-tree rejects that pathspec magic. Scan only selected HEAD trees.
        pending = [('',base)]
        entries = {}
        while pending:
            parent,oid = pending.pop()
            selected = children[parent]
            for row in self.git('ls-tree','-z',oid,limit=64*1024*1024).split(b'\0'):
                if not row:
                    continue
                header,sep,raw = row.partition(b'\t')
                require(sep,'scoped-git-invalid-tree-entry')
                part = raw.decode('utf-8')
                wanted = selected.get(namespace_key(part))
                if wanted is None:
                    continue
                expect,leaf = wanted
                fields = header.split()
                require(len(fields)==3,'scoped-git-invalid-tree-entry')
                tree = fields[1]==b'tree'
                require(part==expect and tree!=leaf,'scoped-git-git-path-alias')
                path = '/'.join(filter(None,(parent,part)))
                if tree:
                    pending.append((path,fields[2].decode('ascii')))
                else:
                    entries[path] = fields

        # The index may contain a different spelling in a staged-only path,
        # even when there is no corresponding physical path or HEAD entry.
        raw_index = self.git('ls-files','--full-name','-z',limit=64*1024*1024)
        for raw in raw_index.split(b'\0'):
            if not raw:
                continue
            parts = raw.decode('utf-8').split('/')
            parent = ''
            for end,part in enumerate(parts,1):
                selected = children.get(parent)
                if selected is None:
                    break
                wanted = selected.get(namespace_key(part))
                if wanted is None:
                    break
                expect,leaf = wanted
                require(part==expect and leaf==(end==len(parts)),'scoped-git-git-path-alias')
                parent = '/'.join(filter(None,(parent,part)))
        return entries

    def expanded_index_stages(self, base, target, inputs):
        names = sorted(target)
        entries = self.verify_git_namespace(base,[*names,*inputs])
        raw = self.git('ls-files','--stage','-v','--debug','-z','--',*names,limit=512*1024)
        observed = {}
        offset = 0
        while offset<len(raw):
            match = _STAGE_ROW.match(raw,offset)
            require(match is not None,'scoped-git-tracked-regular-required')
            name = match['path'].decode('utf-8')
            require(name in target and name not in observed,'scoped-git-tracked-regular-required')
            observed[name] = (match['row'].decode('utf-8'),match['flags'])
            offset = match.end()

        stages = {}
        for name in names:
            if target[name]=='add':
                require(name not in entries and name not in observed,'scoped-git-add-target-exists')
                stages[name] = None
                continue
            entry = entries.get(name)
            _require_tracked_blob(entry)
            row, flags = observed.get(name,('',None))
            require(entry is not None and entry[:2]==[b'100644',b'blob'] and
                    re.fullmatch(rb'[0-9a-f]{40}|[0-9a-f]{64}',entry[2]) is not None and
                    re.fullmatch('H 100644 (?:[0-9a-f]{40}|[0-9a-f]{64}) 0\t'+re.escape(name),row) and
                    flags==b'0','scoped-git-tracked-regular-required')
            stages[name] = row
        return stages

    def require_work_paths(self, target, inputs, index, *, expanded=False):
        if sys.platform != 'win32':
            return
        from .platforms.windows_scoped_path_budget import require_path_budget

        multiple = not isinstance(target,str)
        changes = target if expanded else dict.fromkeys(target if multiple else (target,), 'modify')
        require_path_budget(self.ws.root,self.authority.root,index,changes,inputs,batch=multiple)

    def git_context(self, target, inputs, *, expanded=False, check_paths=False, prior=None):
        _, topology = self.current_binding()
        index = self.git_index_path(topology)
        if check_paths:
            self.require_work_paths(target,inputs,index,expanded=expanded)
        base = self.head_query('rev-parse','--verify','HEAD^{commit}',limit=256).strip().decode('ascii')
        require(re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}',base) is not None,'scoped-git-invalid-oid')
        targets = [target] if isinstance(target,str) else sorted(target)
        names = [*targets,*inputs]
        if expanded:
            stages = self.expanded_index_stages(base,target,inputs)
        else:
            stages = {}
            for name in targets:
                self.entry(base,name)
                stage = self.git('ls-files','--stage','-v','--debug','--',name,limit=4096).decode('ascii')
                rows = stage.splitlines()
                row = rows[0] if rows else ''
                require(re.fullmatch('H 100644 [0-9a-f]{40,64} 0\t'+re.escape(name),row) and
                        re.findall(r'flags: (\S+)',stage)==['0'],'scoped-git-tracked-regular-required')
                stages[name] = row
        attrs = attribute_evidence(self.git,topology,base,names)
        if self.ws.git.ignored(self.ws.root,names):
            raise ProtectedLayoutLimit('scoped-git-attribute-or-ignore-unsupported')
        options = {'checkout_eol':True} if attrs is not None else {}
        from dataclasses import replace
        from .git_registration import captured_git, prior_registered_tool, same_git
        from .work_impact import git_basis

        git = self.ws.git
        observed = git.policy(topology,(),**options)
        binding = {}
        if prior is None:
            if 'git_origin' in (current := captured_git(git)):
                binding = current
        elif 'git_origin' in prior:
            require(same_git(git,prior),'scoped-git-context-changed')
            binding = {k:prior[k] for k in ('tool','git_origin')}

        # Recompute the entire policy, including attributes and index state.
        # Old plans only have a digest. Try the exact former registration too,
        # but never grant a scoped exception to a full-HEAD approval.
        def evidence(tool):
            digest = replace(observed,tool=tool).digest
            if attrs is not None:
                key = 'text_auto' if attrs['version']==1 else 'attributes'
                digest = sha256(canonical_bytes({'policy':digest,key:attrs})).hexdigest()
            if prior is not None and prior['policy']==digest:
                return base,digest
            scoped = git_basis(self.ws,names,expected_head=base,policy=digest,new_plan=prior is None)
            return (prior['base'] if prior is not None and prior['policy']==scoped else base),scoped

        bound_base,policy = evidence(binding.get('tool',observed.tool))
        if prior is not None and not binding and policy!=prior['policy']:
            previous = prior_registered_tool(git)
            if previous and same_git(git,{'tool':previous}):
                bound_base,policy = evidence(previous)
        context = {'base':bound_base,'policy':policy,**binding}
        bound = dict(context,stage=stages[target]) if isinstance(target,str) else dict(context,stages=stages)
        return bound, explicit_line_endings(attrs)

    def preimages(self, plan):
        p=plan.payload
        return {p['target']:p['preimage']} if plan.ref.version==1 else p['preimages']

    def plan_context(self, plan, *, check_paths=False):
        p=plan.payload
        if 'changes' in plan.payload:
            git_changes = (dict.fromkeys(p['changes'],'add')
                           if plan.ref.version==PSEUDONYM_NEW_TARGET_PLAN else p['changes'])
            return self.git_context(git_changes,p['inputs'],expanded=True,check_paths=check_paths,prior=p['git'])
        target=p['target'] if plan.ref.version==1 else p['preimages']
        return self.git_context(target,p['inputs'],check_paths=check_paths,prior=p['git'])

    def original_refs(self, plan):
        if plan.ref.version==1:
            return {plan.payload['target']:link(plan,'original')}
        names = self.preimages(plan)
        if 'changes' in plan.payload:
            names = [name for name,pin in names.items() if pin['entry'] is not None]
        return linked_files(plan,'original',names)

    def reviewed_refs(self, plan, submission):
        has_pseudonym = 'pseudonym' in submission.payload
        require(has_pseudonym == (plan.ref.version in PSEUDONYM_PLANS), 'scoped-git-invalid-reviewed-paths')
        if has_pseudonym:
            require(submission.ref.version == 4, 'scoped-git-invalid-reviewed-paths')
            proof = submission.payload['pseudonym']
            pseudonym_receipt(proof)
            paths = submission.payload['paths']
            require(paths == list(self.preimages(plan)) and proof['grant_sha256'] == plan.payload['pseudonym_grant'],
                    'scoped-git-pseudonym-copy-unproven')
            session = self.obj(link(submission,'previous'))
            require(session.payload['session'].get('pseudonym') == proof, 'scoped-git-pseudonym-copy-unproven')
            reviewed = linked_files(submission,'body',paths)
            require(sha256(self.raw(reviewed[paths[0]])).hexdigest() == proof['edit_sha256'],
                    'scoped-git-pseudonym-copy-unproven')
            return reviewed
        if submission.ref.version == 4:
            paths = submission.payload['paths']
            session = self.obj(link(submission,'previous')).payload['session']
            require(_codex_arm64_file_review(plan) and len(paths) == 1 and paths == list(self.preimages(plan))
                    and 'pseudonym' not in session and session.get('provider_policy_status') in CODEX_PROVIDER_POLICY_STATES,
                    'scoped-git-invalid-reviewed-paths')
            return linked_files(submission,'body',paths)
        if submission.ref.version==1:
            require(plan.ref.version==1,'scoped-git-invalid-reviewed-paths')
            return {plan.payload['target']:link(submission,'body')}
        if submission.ref.version==3:
            require('changes' in plan.payload,'scoped-git-invalid-reviewed-paths')
            if _codex_windows_expanded_review(plan):
                session = self.obj(link(submission,'previous')).payload['session']
                _require_codex_namespace_proof(plan,session)
            planned = plan.payload['changes']
            actual = submission.payload['changes']
            require(all(planned.get(name)==action for name,action in actual.items()) and
                    all(actual.get(name)==action for name,action in planned.items() if action!='modify'),
                    'scoped-git-invalid-reviewed-paths')
            return linked_files(submission,'body',[name for name in actual if actual[name]!='delete'])
        paths=submission.payload['paths']
        require(plan.ref.version in (2,4,WINDOWS_CLAUDE_FLAT_PLAN) and set(paths)<=self.preimages(plan).keys(),'scoped-git-invalid-reviewed-paths')
        return linked_files(submission,'body',paths)

    def port(self, plan=None):
        if sys.platform=='win32':
            from .platforms.windows_scoped_effects import ScopedWindowsEffects
            return ScopedWindowsEffects(self.ws.root,self.authority.root)
        if sys.platform=='darwin':
            from .platforms.darwin_effects import DarwinEffects, legacy_effect_volume
            legacy = plan is not None and legacy_effect_volume(next(iter(self.preimages(plan).values()))['root']['volume'])
            return DarwinEffects(self.ws.root,self.authority.root,exact_names=True,legacy=legacy)
        from .platforms.effects_port import effects
        return effects(self.ws.root,self.authority.root)

    def new_parent_effects_available(self):
        if sys.platform=='win32':
            from .platforms.windows_scoped_effects import ScopedWindowsEffects
            return ScopedWindowsEffects.parent_creation_qualified
        return sys.platform=='darwin'

    def original(self, port, name, *, ancestors=None, absent=False):
        if absent:
            require(port.inspect_target(name,ancestors)==(None,None),'scoped-git-add-target-exists')
            return dict(entry=None,native=None,metadata=None,root=port.root_identity),None
        info, raw = read_input(port, name, retained_original=sys.platform != 'win32',
                               ancestors=ancestors, size_error='scoped-git-file-bytes')
        return dict(info, root=port.root_identity), raw

    def planned_ancestors(self, port, changes, *, allow_missing=False):
        from .worker_records import native_identity_kind
        ancestors = port._ancestors([{'path':name} for name in changes])
        validate_ancestors(changes,ancestors,native_identity_kind(port.root_identity),allow_missing=allow_missing)
        return ancestors

    def observe_originals(self, port, targets, changes=None, ancestors=None):
        result = {}
        size = 0
        for name in targets:
            snapshot = self.original(port,name,ancestors=ancestors,absent=changes is not None and changes[name]=='add')
            raw = snapshot[1]
            if raw is not None:
                size += len(raw)
                require(size<=TOTAL_LIMIT,'scoped-git-total-bytes')
            result[name] = snapshot
        return result

    def key(self, work):
        _token(work)
        return PREFIX+work

    def obj(self, ref, load=None):
        return self.core._object(ref, load)

    def raw(self, ref):
        return b''.join(body_bytes(ref,self.store.load))

    def get(self, work):
        head, chain, _ = self.get_with_review(work)
        return head, chain

    def status_chain(self, work):
        """Validate the Work and workspace links without opening review bodies."""
        ref = self.store.head(self.key(work))
        require(ref is not None,'scoped-git-work-not-found')
        from .scoped_git_records import read_work_chain

        chain = read_work_chain(ref, work, self.obj)
        plan = chain['plan']
        registration = self.store.head(workspace_key(self.ws.workspace))
        require(link(plan,'enrollment')==self.store.head(self.enrollment_key(registration)),
                'scoped-git-invalid-chain')
        enrolled = self.obj(link(plan,'enrollment'))
        require(link(enrolled,'registration')==registration,'scoped-git-workspace-changed')
        if 'session' in chain and (admission := plan.payload.get('admission')) is not None:
            require(chain['session'].payload['session'].get('profile')==admission['profile'],
                    'scoped-git-release-approval-changed')
            self.require_claude_launch(plan, chain['session'].payload['session'])
        return next(iter(chain.values())), chain

    def get_with_review(self, work):
        """Return the validated submitted body references with the same Work read."""
        head, chain = self.status_chain(work)
        plan = chain['plan']
        reviewed = self.reviewed_refs(plan,chain['submission']) if 'submission' in chain else {}
        if 'revision' in chain:
            prior,_ = self.revision_predecessor(chain['revision'],chain['approval'])
            self.reviewed_refs(plan,prior)
        return head,chain,reviewed

    def require_managed_admission(self, plan):
        approved = plan.payload.get('admission')
        require(approved is None or (self.admit is not None and self.admit(plan.payload['tools'])==approved),
                'scoped-git-release-approval-changed')

    @staticmethod
    def require_claude_launch(plan, session):
        dynamic = installed_claude_tool(plan.payload['tools']['agent'])
        require(('claude_launch' in session) is dynamic,'scoped-git-agent-launch-unproven')
        if dynamic:
            launch = session['claude_launch']
            validate_claude_launch(launch)
            minimum = plan.payload['tools']['agent']['minimum_version']
            approved = plan.payload.get('approved_claude_version',minimum)
            reported = launch['version'].split(' ',1)[0]
            require(tuple(map(int,reported.split('.'))) >= max(
                        tuple(map(int,minimum.split('.'))), tuple(map(int,approved.split('.')))) and
                    session.get('agent_version') == launch['version'] and
                    session.get('mxc_sha256') == plan.payload['tools']['mxc']['sha256'],
                    'scoped-git-agent-launch-unproven')

    def revision_predecessor(self, revision, approval):
        return revision_predecessor(revision, approval, self.obj)

    def begin_action(self, action, work, head):
        states = {'start': ('approval','revision'), 'submit': ('session',),
                  'accept': ('submission','effect')}
        if head.ref.kind.removeprefix('scoped-git.') in states[action]:
            self.attempt = Interruption(action, work, head.ref)

    def failure_status(self, work, action, code, *, error=None):
        head, chain = self.get(work)
        attempt = self.attempt
        active = attempt is not None and attempt.work == work and head.ref in attempt.heads
        if active and error is not None:
            attempt.capture(error)
        details = attempt.details(self, chain, code) if active else None
        if details is not None:
            attempt.remember(self, head, details)
        return observation(self, head, chain, work, fallback=details)

    def receipt(self, action, work, ref):
        return self.core._receipt('scoped-git-'+action,work,ref)

    def verify_binding(self, view, registration, project, mode, enrollment):
        require(view.head(PROJECT_KEY)==project and view.head(workspace_key(self.ws.workspace))==registration
                and view.head(mode)==enrollment,'scoped-git-binding-changed')

    def publish(self, operation, work, old, pair, *, objects=(), imported=False, expected_pending=None,
                pending=None, clear=False, verify=None):
        registration, _, _ = self.ws.verify()
        mode = self.enrollment_key(registration)
        project, enrollment = self.store.head(PROJECT_KEY),self.store.head(mode)
        require(enrollment is not None and link(self.obj(enrollment),'registration')==registration,
                'scoped-git-workspace-changed')
        key = self.key(work)
        if self.attempt is not None and self.attempt.work == work and old in self.attempt.heads:
            self.attempt.heads.add(pair[0])
        changes = {key:pair[0]}
        if pending is not None or clear:
            changes[PENDING] = pending
        def validate(view):
            guard(view,expected_effect=expected_pending)
            self.verify_binding(view,registration,project,mode,enrollment)
            self.obj(pair[0],view)
            if verify is not None:
                verify(view)
        self.store.commit_heads(operation=operation,expected={key:old,PENDING:expected_pending},changes=changes,
                                objects=[*objects,pair],import_id=operation if imported else None,validate=validate)

    def plan(self, operation, work, target, title, inputs, argv, *, mxc, agent, checker, add=(), delete=(), rename=(),
             reuse_prettier=False, preview=False, pseudonym_grant=None, automatic_agent=True):
        self.key(work)
        inputs=[] if inputs is None else inputs
        argv=[] if argv is None else argv
        builtin=default_requested(inputs,argv,pseudonym=pseudonym_grant is not None)
        if builtin:
            require(not present(self.ws.root/CHECK_FILE),CONFLICT_ERROR)
            argv=[CHECK_FILE]
        if preview:
            require(self.store.readonly and self.admit is not None,'scoped-git-start-preview-unavailable')
            guard(self.store)
        require(not reuse_prettier or (sys.platform=='win32' and self.admit is not None and NODE_INPUT_MANIFEST in inputs),
                'scoped-git-node-inputs-invalid')
        if self.admit is None:
            require(read_file(self.ws.root/'.colvia-synthetic-scoped-git',128,missing=b'')==
                    b'colvia-scoped-git-synthetic-v1\n','scoped-git-synthetic-project-required')
        requested = [target] if isinstance(target,str) else list(target)
        if pseudonym_grant is not None:
            require_digest(pseudonym_grant)
            pseudonym_target(requested)
            require(self.admit is not None and not (add or delete or rename or reuse_prettier)
                    and all('/' not in name for name in inputs),'scoped-git-pseudonym-copy-unproven')
        new_pseudonym = False
        if pseudonym_grant is not None:
            output, = requested
            # Existing tracked edits use the legacy plan. Absent tree entries
            # use the established namespace-add validation, including the index.
            new_pseudonym = not self.head_query('ls-tree','-z','HEAD','--',output,limit=4096)
        expand_multiple = getattr(self.runner, 'expands_multiple_edits', False) is True
        expanded = new_pseudonym or (pseudonym_grant is None and
            uses_expanded_paths(requested, inputs, add, delete, rename, expand_multiple=expand_multiple))
        if expanded:
            if new_pseudonym:
                target_present = self.port().inspect_target(output,{}) != (None,None)
                changes,renames = ({output:'modify' if target_present else 'add'},{})
            else:
                changes, renames = change_intent(requested,add,delete,rename)
            targets = sorted(changes)
            names = scoped_paths([*targets,*inputs])[len(targets):]
            target = changes
        else:
            targets = (editable_names if pseudonym_grant is None else pseudonym_target)(requested)
            names = [filename(item) for item in inputs]
            require(len({name.casefold() for name in [*targets,*names]})==len(targets)+len(names),
                    'scoped-git-overlapping-input')
            target = targets if len(targets)>1 or self.admit is not None else targets[0]
        text(title)
        registered, topology = self.current_binding()
        self.require_work_paths(target,names,Path(topology.gitdir.path)/'index',expanded=expanded)
        project = self.store.head(PROJECT_KEY)
        mode = self.enrollment_key(registered)
        prior = self.store.head(mode)
        if prior:
            require(link(self.obj(prior),'registration')==registered,'scoped-git-workspace-changed')
            enrollment = prior
            extra = []
        else:
            first = record('scoped-git.enrollment',{}, {'registration':('decision',registered)})
            enrollment, extra = first[0], [first]
        inspect = self.tool_inspector or tool_identity
        tools = {}
        for role,path in (('mxc',mxc),('agent',agent),('checker',checker)):
            try:
                tools[role] = inspect(path,role=role)
            except (FileNotFoundError,NotADirectoryError) as error:
                if not (preview and role=='agent'):
                    raise
                raise RecordError('scoped-git-agent-cli-missing') from error
        # The managed Claude policy verifies the exact discovered image and
        # expresses what the owner approves. Use it for admission while the
        # runner still inspects all three concrete paths.
        inspected_tools = tools
        current_agent_version = None
        if automatic_agent and self.approved_agent_policy is not None:
            selection = self.approved_agent_policy(tools['agent'])
            if selection is not None:
                policy, current_agent_version = selection
                tools = dict(tools,agent=policy)
        if preview:
            admission = self.admit(tools)
        self.runner.inspect_tools(inspected_tools)
        if not preview:
            admission = self.admit(tools) if self.admit is not None else None
        check_input_count(names, admission=admission, pseudonym=pseudonym_grant is not None,
                          builtin=builtin)
        if pseudonym_grant is not None:
            from .platforms.windows_pseudonym_work import inspect_grant

            require(type(admission) is dict and tuple(admission.get(k) for k in ('os','architecture','agent')) in
                    PSEUDONYM_ADMISSIONS,
                    'scoped-git-pseudonym-copy-unproven')
            require(not held_mac_codex_copy(admission), 'scoped-git-release-unqualified')
            inspected = inspect_grant(self, pseudonym_grant, work, targets[0])
            if (admission['os'], admission['agent']) in (('windows','claude-code'),('macos','codex')):
                if admission['os']=='macos':
                    require(builtin,'scoped-git-pseudonym-copy-unproven')
                _, grant = inspected
                require(grant.get('manual_review') is True, 'scoped-git-pseudonym-copy-unproven')
                require_digest(grant.get('preview_sha256'))
        try:
            git_target = dict.fromkeys(changes,'add') if new_pseudonym else target
            context, endings = self.git_context(git_target,names,expanded=expanded)
        except RecordError as error:
            if pseudonym_grant is not None and error.code == 'scoped-git-tracked-regular-required':
                raise RecordError('scoped-git-pseudonym-target-not-tracked') from None
            raise
        tracked = {name:self.entry(context['base'],name) for name in names}
        dependencies = {}
        if reuse_prettier:
            dependencies = self.project_node_inputs(self.git('cat-file','blob',tracked[NODE_INPUT_MANIFEST],limit=LIMIT),
                                                    target,names,Path(topology.gitdir.path)/'index',expanded=expanded)
        port = self.port()
        ancestors = self.planned_ancestors(port,changes,allow_missing=True) if expanded else None
        if expanded and admission is not None and (admission.get('os'),admission.get('agent')) == ('windows','codex'):
            require(not new_parents(ancestors),'scoped-git-new-parent-effects-unqualified')
        extended = expanded and (admission is not None or bool(new_parents(ancestors)))
        originals = self.observe_originals(port,targets,changes,ancestors) if expanded else self.observe_originals(port,targets)
        if new_pseudonym:
            for _,raw in originals.values():
                if raw is not None:
                    raw.decode('utf-8','strict')
        if endings:
            require_line_endings({name:raw for name,(_,raw) in originals.items() if raw is not None and
                                  (not expanded or changes[name]!='delete')},endings,preimage=True)
        if expanded or dependencies:
            projected = sum(len(raw) for _,raw in originals.values() if raw is not None)
            projected += sum(len(raw) for raw in dependencies.values())
            if expanded:
                projected += sum(len(originals[source][1]) for source in renames)
            for oid in tracked.values():
                size = self.git('cat-file','-s',oid,limit=64).strip()
                require(size.isdigit(),'git-observation-unavailable')
                require(int(size)<=LIMIT,'scoped-git-file-bytes')
                projected += int(size)
            require(projected<=TOTAL_LIMIT,'scoped-git-total-bytes')
        else:
            for _,raw in originals.values():
                raw.decode('utf-8','strict')
        pins = {name:info for name,(info,_) in originals.items()}
        payload = dict(work=work,title=title,inputs=tracked,argv=argv,git=context,tools=tools,
                       check_environment=CHECK_ENV if builtin else NODE_INPUT_ENV if reuse_prettier else 'sealed-inputs/no-network/scratch-only/v1')
        if current_agent_version is not None:
            payload['approved_claude_version'] = current_agent_version.split(' ',1)[0]
        if admission is not None and not automatic_agent:
            payload['fixed_agent'] = True
        elif admission is not None and self.installed_selection is not None and self.installed_selection(tools):
            payload['agent_selection'] = 'installed'
        if pseudonym_grant is not None:
            validate_copy_plan(dict(payload,admission=admission,pseudonym_grant=pseudonym_grant))
        if preview:
            selected = dict(payload,preimages=pins,admission=admission)
            if pseudonym_grant is not None:
                selected['pseudonym_grant']=pseudonym_grant
            directories = new_parents(ancestors) if expanded else []
            if expanded:
                selected.update(changes=changes,renames=renames,ancestors=ancestors)
            check_plan(selected)
            supports = getattr(self.runner,'supports_plan',None)
            require(supports is None or supports(selected),'scoped-git-mac-profile-unqualified')
            require(not directories or self.new_parent_effects_available(),'scoped-git-new-parent-effects-unqualified')
            detail = {'title':title,'targets':targets,'changes':changes if expanded else dict.fromkeys(targets,'modify'),
                      'renames':renames if expanded else {},'new_directories':directories,
                      'check_inputs':sorted(tracked),'check_command':[tools['checker']['path'],*argv],
                      'check_environment':payload['check_environment'],'admission':admission}
            if pseudonym_grant is not None:
                detail['pseudonym_grant'] = pseudonym_grant
                if new_pseudonym:
                    detail['pseudonym_target_mode'] = ('create' if changes[output]=='add' else 'edit-untracked')
            if current_agent_version is not None:
                detail['agent_version_preview'] = current_agent_version
                detail['agent_policy'] = tools['agent']
            if dependencies:
                detail['readonly_node_inputs'] = NODE_INPUT_MANIFEST
            return detail
        enrollment_link={'enrollment':('decision',enrollment)}
        with self.store.import_attempt(operation,'scoped-git-plan'):
            bodies = {name:ingest_body(io.BytesIO(raw),self.store,operation) for name,(_,raw) in originals.items() if raw is not None}
            if expanded:
                scoped = dict(payload,preimages=pins,changes=changes,renames=renames,ancestors=ancestors)
                if extended:
                    scoped['admission'] = admission
                if new_pseudonym:
                    scoped['pseudonym_grant'] = pseudonym_grant
                version = (PSEUDONYM_NEW_TARGET_PLAN if new_pseudonym else
                           WINDOWS_CLAUDE_EXPANDED_PLAN if current_agent_version is not None else 5 if extended else 3)
                pair = file_record('scoped-git.plan',scoped,enrollment_link,'original',
                                   {name:body[0] for name,body in bodies.items()},version=version)
            elif admission is not None or len(targets)>1:
                scoped = dict(payload,preimages=pins)
                if admission is not None:
                    scoped['admission'] = admission
                if pseudonym_grant is not None:
                    scoped['pseudonym_grant'] = pseudonym_grant
                version = (6 if pseudonym_grant is not None else
                           WINDOWS_CLAUDE_FLAT_PLAN if current_agent_version is not None else
                           4 if admission is not None else 2)
                pair = file_record('scoped-git.plan',scoped,enrollment_link,'original',
                                   {name:body[0] for name,body in bodies.items()},version=version)
            else:
                pair = record('scoped-git.plan',dict(payload,target=target,preimage=pins[target]),
                              dict(enrollment_link,original=('integrity',bodies[target][0])))
            def validate(view):
                guard(view)
                self.verify_binding(view,registered,project,mode,prior)
                self.verify_preimage(self.obj(pair[0],view),port)
            key = self.key(work)
            changes = {key:pair[0]}
            if prior is None:
                changes[mode] = enrollment
            self.store.commit_heads(operation=operation,expected={key:None,mode:prior},changes=changes,
                                    objects=[*extra,*dict(bodies.values()).items(),pair],import_id=operation,validate=validate)
        return self.view(work)

    def verify_preimage(self, plan, port, *, check_paths=False):
        context, endings = self.plan_context(plan,check_paths=check_paths)
        require(context==plan.payload['git'],'scoped-git-context-changed')
        pins = self.preimages(plan)
        if 'changes' in plan.payload:
            ancestors = plan.payload['ancestors']
            changes = plan.payload['changes']
            require(self.planned_ancestors(port,changes,allow_missing=plan.ref.version in (5,WINDOWS_CLAUDE_EXPANDED_PLAN))==ancestors,
                    'scoped-git-ancestor-changed')
            require(all(self.original(port,name,ancestors=ancestors,absent=changes[name]=='add')[0]==pin
                        for name,pin in pins.items()),'scoped-git-target-changed')
        else:
            require(all(self.original(port,name)[0]==pin for name,pin in pins.items()),'scoped-git-target-changed')
        return endings

    def approve(self, operation, work, receipt, statement):
        head,c = self.get(work)
        self.require_managed_admission(c['plan'])
        require(head is c['plan'] and self.receipt('approve',work,head.ref)==receipt,'scoped-git-plan-receipt-changed')
        port = self.port(head)
        pair = record('scoped-git.approval',{'statement':statement},{'previous':('decision',head.ref)})
        self.publish(operation,work,head.ref,pair,verify=lambda _:self.verify_preimage(head,port))
        return self.view(work)

    def revise(self, operation, work, receipt, statement):
        require(type(statement) is not str or len(statement) <= REVISION_STATEMENT_LIMIT,
                'scoped-git-revision-request-too-long')
        text(statement,REVISION_STATEMENT_LIMIT)
        head, chain = self.get(work)
        self.require_managed_admission(chain['plan'])
        require(head is chain.get('submission') and self.receipt('revise',work,head.ref)==receipt,
                'scoped-git-revision-receipt-changed')
        current = chain.get('revision')
        number = current.payload['number']+1 if current is not None else 2
        pair = record('scoped-git.revision',{'number':number,'statement':statement},
                      {'approval':('decision',chain['approval'].ref),'previous':('provenance',head.ref)})
        self.publish(operation,work,head.ref,pair)
        return self.view(work)

    def edit_root(self, started):
        return self.edit_binding(started)[0]

    def edit_binding(self, started):
        root = self.authority.root/started.payload['folder']
        return root, checked_directory(self.authority.files, root, started.payload['identity'],
                                       'scoped-git-edit-identity')

    def input_bytes(self, plan):
        inputs = {name:self.git('cat-file','blob',oid,limit=LIMIT) for name,oid in plan.payload['inputs'].items()}
        inputs.update(builtin_inputs(plan.payload))
        if plan.payload['check_environment'] == NODE_INPUT_ENV:
            target = plan.payload.get('changes',self.preimages(plan))
            index = self.git_index_path(self.current_binding()[1])
            inputs.update(self.project_node_inputs(inputs[NODE_INPUT_MANIFEST],
                                                  target,inputs,index,expanded='changes' in plan.payload))
        return inputs

    def project_node_inputs(self, manifest, target, inputs, index, *, expanded):
        require(sys.platform=='win32','scoped-git-node-inputs-invalid')
        from .platforms.windows_scoped_node_inputs import collect_windows, declared
        selected = declared(manifest)
        ordinary = [*target,*inputs]
        require(not any(path.casefold().split('/')[0]=='node_modules' for path in ordinary),
                'scoped-git-node-inputs-overlap')
        scoped_paths([*ordinary,*selected])
        self.require_work_paths(target,[*inputs,*selected],index,expanded=expanded)
        return collect_windows(self.ws.root,selected,files=self.authority.files)

    @staticmethod
    def materialize(files, root, mapping, *, created=None):
        made = {root}
        total = 0
        for name,raw in mapping.items():
            total += len(raw)
            require(total<=TOTAL_LIMIT,'scoped-git-total-bytes')
            destination = root/name
            for parent in reversed(destination.parent.parents):
                if parent.is_relative_to(root) and parent not in made:
                    files.create_directory(parent)
                    made.add(parent)
            if destination.parent not in made:
                files.create_directory(destination.parent)
                made.add(destination.parent)
            if sys.platform=='win32':
                # This tree is private and is consumed only after materialization succeeds.
                with files.create_stream(destination) as stream:
                    stream.write(raw)
            else:
                files.create(destination,raw)
            if created is not None:
                created(destination, raw)

    def projection_bytes(self, plan):
        payload = plan.payload
        originals = {name:self.raw(ref) for name,ref in self.original_refs(plan).items()}
        if 'changes' in plan.payload:
            reverse = {destination:source for source,destination in payload['renames'].items()}
            for name,action in payload['changes'].items():
                if action=='add':
                    originals[name] = originals[reverse[name]] if name in reverse else b''
            if _codex_windows_expanded_review(plan):
                # The approved namespace is materialized inside the private copy.
                # The model and native writer get no create/delete/rename grant.
                originals = {name:body for name,body in originals.items()
                             if payload['changes'][name] != 'delete'}
        return originals

    def start_projection_bytes(self, plan, approval, revision=None):
        """Reconstruct the approved editing copy and overlay only the preceding review."""
        originals = self.projection_bytes(plan)
        if revision is not None:
            submitted, _ = self.revision_predecessor(revision, approval)
            originals.update({name:self.raw(ref) for name,ref in self.reviewed_refs(plan,submitted).items()})
        return originals

    def resolve_start(self, operation, work):
        head, chain = self.get(work)
        if head is chain.get('abandoned'):
            return self.view(work)
        require(head is chain.get('start'),'scoped-git-start-resolution-unavailable')
        evidence = self.closed_start_evidence(head)
        terminal = record('scoped-git.abandoned',{'reason':evidence['reason']},
                          {'previous':('decision',head.ref)})
        self.publish(operation,work,head.ref,terminal)
        return self.view(work)

    def closed_start_evidence(self, head):
        directory = self.edit_root(head)
        try:
            evidence = json.loads(self.authority.files.read(directory/'start-outcome.json',2048))
        except (FileNotFoundError, ValueError):
            raise RecordError('scoped-git-session-closure-unproven') from None
        require(type(evidence) is dict and set(evidence)=={'start','child','reason'} and
                evidence['start']==head.ref.sha256 and evidence['child'] in ('closed','not-launched') and
                type(evidence['reason']) is str,
                'scoped-git-session-closure-unproven')
        return evidence

    def _require_copy_review(self, plan, revision, originals):
        """Check the owner's current local decision before creating any editing bytes."""
        from .platforms.windows_pseudonym_work import inspect_grant
        from .pseudonym_intake import read_review_positions

        error = 'scoped-git-pseudonym-approval-changed'
        review = getattr(self, 'pseudonym_owner_review', None)
        require(getattr(self, 'requires_pseudonym_owner_review', False) is True and
                type(review) is tuple and len(review) == 3 and review[0] == plan.ref, error)
        _, driver, access = review
        require(driver.ready() is True and driver.review_status() == 'confirmed' and
                type(driver.candidate) is str, error)
        target, = pseudonym_target(originals)
        p = plan.payload
        root, grant = inspect_grant(self, p['pseudonym_grant'], p['work'], target)
        preview = sha256(driver.candidate.encode('utf-8')).hexdigest()
        require(grant.get('manual_review') is True, error)
        if revision is None:
            require(access is None and preview == grant.get('preview_sha256'), error)
        else:
            require(type(access) is tuple and len(access) == 3 and
                    access == (sha256(originals[target]).hexdigest(),
                               read_review_positions(self.authority.files, root), preview), error)

    def start(self, operation, work, *, expected_approval=None):
        head, chain = self.get(work)
        require(expected_approval is None or expected_approval == head.ref,
                'scoped-git-pseudonym-approval-changed')
        revision = chain.get('revision')
        require(head is (revision if revision is not None else chain.get('approval')),
                'scoped-git-start-already-reserved')
        self.begin_action('start', work, head)
        plan = chain['plan']
        self.require_managed_admission(plan)
        p = plan.payload
        admission = p.get('admission') or {}
        copy = windows_claude_copy(p) or ('pseudonym_grant' in p and
                (admission.get('os'),admission.get('agent'))==('macos','codex'))
        if copy:
            require(expected_approval == head.ref, 'scoped-git-pseudonym-approval-changed')
        run = {}
        require('agent_selection' not in p or callable(self.select_start_tools),
                'scoped-git-agent-launch-unproven')
        if revision is not None and self.select_start_tools is None:
            submitted, _ = self.revision_predecessor(revision, chain['approval'])
            prior = self.obj(link(submitted,'previous'))
            require(link(prior,'previous').version in (1,2),'scoped-git-agent-launch-unproven')
        if self.select_start_tools is not None:
            previous = None
            if revision is not None:
                submitted, _ = self.revision_predecessor(revision, chain['approval'])
                prior = self.obj(link(submitted,'previous'))
                previous = prior.payload['session']
                from .scoped_git_records import require_execution_agent
                require_execution_agent(plan,self.obj(link(prior,'previous')),previous)
            selected = self.select_start_tools(p['tools'],previous_session=previous)
            require(type(selected) is dict and selected.keys()==p['tools'].keys() and
                    all(selected[k]==p['tools'][k] for k in ('checker','mxc')),
                    'scoped-git-release-tools-changed')
            original = p['tools']['agent']
            require(p.get('agent_selection')=='installed' or installed_claude_tool(original)
                    or selected['agent']==original,'scoped-git-agent-selection-unrecorded')
            run['run_tools'] = selected
        start_approved = None
        if self.prepare_approved_start is not None:
            start_approved = self.prepare_approved_start(
                p,plan_sha256=plan.ref.sha256,approval_sha256=chain['approval'].ref.sha256,
                revision_sha256=revision.ref.sha256 if revision else None,
                revision_statement=revision.payload['statement'] if revision else None, **run)
        require(not new_parents(p.get('ancestors',{})) or self.new_parent_effects_available(),
                'scoped-git-new-parent-effects-unqualified')
        guard(self.store)
        if not run and not installed_claude_tool(p['tools']['agent']):
            self.runner.inspect_tools(p['tools'])
        if is_builtin_check(p):
            require(not present(self.ws.root/CHECK_FILE),CONFLICT_ERROR)
        inputs = self.input_bytes(plan)
        originals = self.start_projection_bytes(plan, chain['approval'], revision)
        if 'changes' in plan.payload or plan.payload['check_environment']==NODE_INPUT_ENV:
            scoped_paths([*originals,*inputs])
        else:
            names = [filename(name) for name in (*originals,*inputs)]
            require(len({name.casefold() for name in names})==len(names),'scoped-git-overlapping-input')
        require(plan.ref.version==1 or sys.platform=='darwin' or
                getattr(self.runner,'supports_expanded_plan',False) is True,
                'scoped-git-multiple-targets-unqualified')
        port = self.port(plan)
        self.verify_preimage(plan,port,check_paths=True)
        if copy:
            self._require_copy_review(plan, revision, originals)
        files = self.authority.files
        files.private_directory(self.authority.root)
        directory = self.authority.root/('scope-'+uuid4().hex)
        files.create_directory(directory)
        pin = directory_pin(files, directory, list(files.directory_identity(directory)), 'scoped-git-edit-identity')
        reservation = {'folder':directory.name,'identity':pin}
        version = 1 if revision is None else 2
        if run:
            reservation['execution_agent'] = run['run_tools']['agent']
            version += 2
        pair = record('scoped-git.start',reservation,
                      {'previous':('decision',head.ref)},version=version)
        self.publish(operation+'-reserve',work,head.ref,pair,verify=lambda _:self.verify_preimage(plan,port))
        started = self.obj(pair[0])
        ownership_pin = None

        try:
            if copy:
                require(self.store.head(self.key(work)) == started.ref, 'scoped-git-pseudonym-approval-changed')
                self._require_copy_review(plan, revision, originals)
            directory = self.edit_root(started)
            edit = directory/'editing'
            files.create_directory(edit)
            files.create_directory(directory/'scratch')
            copies = EditingCopies(files, directory, started.ref.sha256)
            self.materialize(files,edit,dict(inputs,**originals),created=copies.remember)
            if is_builtin_check(p):
                require(files.read(edit/CHECK_FILE,len(inputs[CHECK_FILE])) == inputs[CHECK_FILE],
                        'scoped-git-check-input-changed')
            self.edit_root(started)
            ownership_pin = copies.save()
        except (OSError,RecordError,ValueError):
            ended = {'closed':True,'protected':False,'child':'not-launched','reason':'preparation-failed'}
        else:
            execution_plan = p
            if revision is not None:
                # The runner passes the goal as an argument. Bound original context
                # separately so the full approved revision request still fits.
                request = revision.payload['statement']
                execution_plan = dict(p,title=revision_goal(p['title'],request))
            try:
                from .platforms.provider_wait import record_provider_activity

                with record_provider_activity(files, directory, started.ref.sha256):
                    if start_approved is None:
                        ended = self.runner.start(directory,execution_plan,**run)
                    else:
                        ended = start_approved(directory, reservation=started.ref)
            except Exception as error:
                self.attempt.first = first_failure(error)
                raise

        from .scoped_git_interruption import claude_diagnostics

        from .codex_copy_diagnostics import codex_diagnostics

        diagnostics = claude_diagnostics(ended)
        if self.attempt is not None and type(ended) is dict:
            self.attempt.stage = ended.get('failure_stage', 'start')
            self.attempt.first = ended.get('first_failure')
            self.attempt.step = claude_failure_step(ended.get('first_failure_step'))
            self.attempt.frame_failure = claude_frame_failure(ended.get('first_failure_diagnostic'))
            self.attempt.claude_diagnostics = diagnostics
            self.attempt.codex_diagnostics = codex_diagnostics(ended)
        require(ended.get('closed') is True and ended.get('child') in ('closed','not-launched'),
                'scoped-git-session-closure-unproven')
        admission = p.get('admission')
        protected = (ended.get('protected') is True and
                     (admission is None or ended.get('profile')==admission['profile']))
        if admission is not None and not protected and ended.get('protected') is True:
            ended = dict(ended,reason='policy-unproven')
        require(not protected or ended['child']=='closed','scoped-git-session-closure-unproven')
        if protected:
            from .scoped_git_records import require_execution_agent
            try:
                if windows_claude_copy(p):
                    require(EDITING_COPY_PIN not in ended, 'scoped-git-agent-launch-unproven')
                require_execution_agent(plan,started,ended)
                if _codex_windows_expanded_review(plan):
                    _require_codex_namespace_proof(plan,ended)
            except RecordError as error:
                protected = False
                ended = dict(ended,protected=False,reason='policy-unproven')
                if self.attempt is not None:
                    self.attempt.first = first_failure(error)
        if protected and installed_claude_tool(p['tools']['agent']):
            try:
                self.require_claude_launch(plan,ended)
            except RecordError as error:
                protected = False
                ended = dict(ended,protected=False,reason='policy-unproven')
                if self.attempt is not None:
                    self.attempt.first = first_failure(error)
        outcome = {'start':pair[0].sha256,'child':ended['child'],
                   'reason':'interrupted-publication' if protected else ended.get('reason','policy-unproven')}
        directory = self.edit_root(started)
        files.create(directory/'start-outcome.json',canonical_bytes(outcome))
        if diagnostics:
            try:
                files.create(directory/'claude-startup-evidence.json',
                             canonical_bytes(dict(diagnostics,start=pair[0].sha256)))
            except (OSError,RecordError):
                # Diagnostics do not grant admission or attest to process closure.
                pass
        if not protected:
            self.resolve_start(operation+'-abandoned',work)
            if isinstance(ended.get('unexpected_error'), Exception):
                raise ended['unexpected_error']
            issue = ended.get('start_issue')
            from .platforms.codex_managed_policy import MANAGED_POLICY_ISSUES as CODEX_MANAGED_POLICY_ISSUES
            from .platforms.darwin_managed_policy import MANAGED_POLICY_ISSUES

            if type(issue) is str and (issue in ('scoped-git-agent-login-required','scoped-git-codex-login-required',
                                       'scoped-git-codex-workspace-routing-failed','scoped-git-codex-account-unverified',
                                       'scoped-git-codex-subscription-unsupported',
                                       'group-worker-claude-managed-policy-unverified','scoped-git-claude-extension-inventory-unproven',
                                                     'scoped-git-agent-cli-missing','scoped-git-agent-cli-unverified')
                                       or issue in MANAGED_POLICY_ISSUES or issue in CODEX_MANAGED_POLICY_ISSUES):
                raise RecordError(issue)
            raise RecordError(SESSION_ABANDONED)
        ended = {name: value for name, value in ended.items() if name != EDITING_COPY_PIN}
        if ownership_pin is not None:
            ended[EDITING_COPY_PIN] = ownership_pin
        terminal = record('scoped-git.session',{'session':ended},{'previous':('decision',pair[0])},
                          version=session_proof_version(ended))
        self.publish(operation+'-session',work,pair[0],terminal)
        return self.view(work)

    def submit(self, operation, work):
        head,c=self.get(work)
        self.require_managed_admission(c['plan'])
        require(head is c.get('session'),CLOSED_SESSION_REQUIRED)
        if windows_claude_copy(c['plan'].payload):
            require(self.verify_closed_session is not None, 'scoped-git-recorded-review-unproven')
        if self.verify_closed_session is not None:
            self.verify_closed_session(c)
        self.begin_action('submit', work, head)
        guard(self.store)
        plan=c['plan']
        flat_v4 = _codex_arm64_file_review(plan)
        codex_expanded = _codex_windows_expanded_review(plan)
        namespace = _codex_namespace_review(plan)
        if flat_v4 or codex_expanded:
            session = head.payload['session']
            require('pseudonym' not in session and session.get('provider_policy_status') in CODEX_PROVIDER_POLICY_STATES,
                    'scoped-git-invalid-reviewed-paths')
            _require_codex_namespace_proof(plan,session)
        p=plan.payload
        directory, edit_live = self.edit_binding(c['start'])
        port=self.port(plan)
        endings=self.verify_preimage(plan,port,check_paths=True)
        files=self.authority.files
        pins=self.preimages(plan)
        changes = p.get('changes',dict.fromkeys(pins,'modify'))
        removed = {name for name,action in changes.items() if action=='delete'}
        fixed_inputs = self.input_bytes(plan)
        fixed_size = sum(len(raw) for raw in fixed_inputs.values())

        def read_input_file(root, name, identity):
            if os.name=='posix':
                return files.read_under(root,name,LIMIT,root_identity=identity,
                                        size_error='scoped-git-file-bytes')
            return files.read(root/name,LIMIT,size_error='scoped-git-file-bytes')

        def edits():
            require(self.edit_binding(c['start']) == (directory, edit_live), 'scoped-git-edit-identity')
            if is_builtin_check(p):
                require(read_input_file(directory,'editing/'+CHECK_FILE,edit_live)==fixed_inputs[CHECK_FILE],
                        'scoped-git-check-input-changed')
            if codex_expanded:
                from .platforms.windows_codex_managed_start import require_projection_layout

                require_projection_layout(files,directory/'editing',[*fixed_inputs,*(pins.keys()-removed)])
                require(all(read_input_file(directory,'editing/'+name,edit_live)==raw
                            for name,raw in fixed_inputs.items()),'scoped-git-check-input-changed')
            captured = {}
            size = fixed_size
            for name in pins:
                if name in removed:
                    continue
                raw = read_input_file(directory,'editing/'+name,edit_live)
                size += len(raw)
                require(size<=TOTAL_LIMIT,'scoped-git-total-bytes')
                captured[name] = raw
            if namespace:
                require(captured == self.projection_bytes(plan),'scoped-git-codex-namespace-plan-unproven')
            require(list(files.directory_identity(directory)) == edit_live, 'scoped-git-edit-identity')
            return captured

        editing = edits()
        if windows_claude_copy(p):
            target, = pseudonym_target(editing)
            require(sha256(editing[target]).hexdigest() == head.payload['session']['pseudonym']['edit_sha256'],
                    'scoped-git-pseudonym-copy-unproven')
        if 'changes' not in p:
            for raw in editing.values():
                raw.decode('utf-8','strict')
        changed = {name:raw for name,raw in editing.items()
                   if pins[name]['entry'] is None or sha256(raw).hexdigest()!=pins[name]['entry']['sha256']}
        require(changed or removed,'scoped-git-no-change')
        self.attempt.copy_edited = not namespace
        require_line_endings(changed,endings)
        inputs=dict(fixed_inputs,**editing)
        check_token=uuid4().hex
        if sys.platform=='win32':
            from .platforms.windows_scoped_path_budget import sealed_check_directory
            check_dir=sealed_check_directory(directory,check_token)
        else:
            check_dir=directory/('check-'+check_token)
        files.create_directory(check_dir)
        sealed=check_dir/'inputs'
        scratch=check_dir/'scratch'
        for path in (sealed,scratch):
            files.create_directory(path)
        sealed_identity = files.directory_identity(sealed) if os.name=='posix' else None
        from .platforms.owned_install_files import _info

        owned = []
        parent_identities = {}

        def remember(path, body):
            try:
                if path.parent not in parent_identities:
                    parent_identities[path.parent] = files.directory_identity(path.parent)
                identity = _info(files, path)['identity']
            except (OSError, RecordError):
                return
            owned.append((path, body, identity, parent_identities[path.parent]))

        self.materialize(files,sealed,inputs,created=remember)
        if installed_claude_tool(p['tools']['agent']):
            outputs = self.runner.check_started(sealed,scratch,p,inputs,directory,head.payload['session'])
        else:
            outputs = self.runner.check(sealed,scratch,p,inputs)
        def retire_check_inputs():
            for path, body, identity, parent_identity in owned:
                try:
                    files.remove_failed_check_input(path, body, identity, parent_identity)
                except (OSError, RecordError):
                    # Retain any uncertain file without changing the Work result.
                    continue

        can_retire = outputs.get('closure_verified') is True and type(outputs['exit']) is int
        if can_retire and outputs['exit'] != 0:
            retire_check_inputs()
        require(outputs['exit']==0,'scoped-git-check-failed')
        require(all(read_input_file(sealed,name,sealed_identity)==body for name,body in inputs.items()),
                'scoped-git-check-input-changed')
        try:
            captured=canonical_bytes({'stdout':outputs['stdout'],'stderr':outputs['stderr']})
        except RecordError as error:
            if error.code != 'metadata-size-limit':
                raise
            raise RecordError('scoped-git-check-output-limit') from error
        require(len(captured)<=LIMIT,'scoped-git-check-output-limit')
        attestation={'exit':outputs['exit'],'meaning':'observed-exit-and-output-for-bound-inputs','input':sha256(canonical_bytes(
            {path:sha256(body).hexdigest() for path,body in inputs.items()})).hexdigest(),
            'output':sha256(captured).hexdigest()}
        self.attempt.stage = 'submit'
        with self.store.import_attempt(operation,'scoped-git-submit'):
            bodies={name:ingest_body(io.BytesIO(raw),self.store,operation) for name,raw in changed.items()}
            output=ingest_body(io.BytesIO(captured),self.store,operation)
            links={'previous':('decision',head.ref),'output':('integrity',output[0])}
            if plan.ref.version==1:
                pair=record('scoped-git.submission',{'check':attestation},
                            {'previous':links['previous'],'body':('integrity',bodies[p['target']][0]),'output':links['output']})
            elif plan.ref.version in PSEUDONYM_PLANS:
                proof = head.payload['session'].get('pseudonym')
                pseudonym_receipt(proof)
                paths = pseudonym_target(changed)
                require(proof['grant_sha256'] == p['pseudonym_grant'] and
                        sha256(changed[paths[0]]).hexdigest() == proof['edit_sha256'],
                        'scoped-git-pseudonym-copy-unproven')
                pair = file_record('scoped-git.submission',{'check':attestation,'paths':paths,'pseudonym':proof},
                                   links,'body',{name:body[0] for name,body in bodies.items()},version=4)
            elif flat_v4:
                require(len(changed) == 1 and changed.keys() == pins.keys(), 'scoped-git-invalid-reviewed-paths')
                pair = file_record('scoped-git.submission',{'check':attestation,'paths':sorted(changed)},links,
                                   'body',{name:body[0] for name,body in bodies.items()},version=4)
            elif plan.ref.version in (2,4,WINDOWS_CLAUDE_FLAT_PLAN):
                pair=file_record('scoped-git.submission',{'check':attestation,'paths':sorted(changed)},links,
                                 'body',{name:body[0] for name,body in bodies.items()})
            else:
                agreed = {name:changes[name] for name in (*changed,*sorted(removed))}
                pair=file_record('scoped-git.submission',{'check':attestation,'changes':agreed},links,
                                 'body',{name:body[0] for name,body in bodies.items()},version=3)
            def verify(_):
                if self.verify_closed_session is not None:
                    self.require_managed_admission(plan)
                require(edits()==editing,'scoped-git-candidate-changed')
                self.verify_preimage(plan,port)
            self.publish(operation,work,head.ref,pair,objects=dict([*bodies.values(),output]).items(),
                         imported=True,verify=verify)
        if can_retire:
            # A committed review stores the result and check attestation. Its
            # owned input copies are no longer needed by review or recovery.
            retire_check_inputs()
            if (pin := head.payload['session'].get(EDITING_COPY_PIN)) is not None:
                start = c['start']
                try:
                    root = self.edit_root(start)
                except (OSError, RecordError):
                    pass
                else:
                    # Only pinned Git blobs and reviewed work can be recreated.
                    # Do not reclaim mutable Node dependencies or tool output.
                    reproducible = {name: fixed_inputs[name] for name in p['inputs']}
                    if is_builtin_check(p):
                        reproducible[CHECK_FILE]=fixed_inputs[CHECK_FILE]
                    reproducible.update(editing)
                    EditingCopies(files, root, start.ref.sha256).retire(pin, reproducible)
        return self.view(work)

    def submission_view(self, plan, submitted, revision=None):
        reviewed = {}
        for name,body in self.reviewed_refs(plan,submitted).items():
            raw = self.raw(body)
            try:
                reviewed[name] = raw.decode('utf-8','strict')
            except UnicodeDecodeError:
                require('changes' in plan.payload,'scoped-git-nontext-body')
                reviewed[name] = {'encoding':'base64','content':base64.b64encode(raw).decode('ascii')}
        result = {'submission':submitted.ref.sha256,'check':submitted.payload['check'],
                  'reviewed':reviewed[plan.payload['target']] if plan.ref.version==1 else reviewed,
                  'check_output':json.loads(self.raw(link(submitted,'output')))}
        session = self.obj(link(submitted,'previous')).payload['session']
        admission = plan.payload.get('admission') or {}
        if 'provider_policy_status' in session:
            result['provider_policy_status'] = session['provider_policy_status']
        elif (admission.get('os'), admission.get('agent')) == ('windows', 'codex'):
            # Older readable records can predate the verdict. This view must
            # never supply a missing session proof to submission or acceptance.
            result['provider_policy_status'] = 'unconfirmed'
        if _codex_namespace_review(plan):
            result['file_plan_validated'] = True
            result['copy_edited'] = False
        result['submission_version'] = submitted.ref.version
        if revision is not None and submitted.ref.version == 4 and 'pseudonym_grant' in plan.payload:
            from .pseudonym_review_restore import review_restoration_status

            result['review_restoration'] = review_restoration_status(self,plan.payload,dict(result,revision=revision))
        if submitted.ref.version==3:
            result['removed'] = sorted(name for name,action in submitted.payload['changes'].items() if action=='delete')
        return result

    def review_at(self, chain, revision_number):
        revision = chain.get('revision')
        number = revision.payload['number'] if revision is not None else 1
        submitted = chain.get('submission')
        if revision_number is not None:
            require(1<=revision_number<=number,'scoped-git-revision-not-found')
            while number>revision_number:
                submitted,revision = self.revision_predecessor(revision,chain['approval'])
                number -= 1
        require(submitted is not None,'scoped-git-revision-not-found')
        return number, submitted, revision

    def view_content(self, work, path, *, revision=None, submission=None, cursor=None):
        from .bodies import reviewed_text_page

        root = self.store.root().ref
        head, chain = self.get(work)
        number, selected, _ = self.review_at(chain,revision)
        require(submission is None or submission == selected.ref.sha256,'accepted-result-changed')
        plan = chain['plan']
        reviewed = self.reviewed_refs(plan,selected)
        # A pseudonym review contains only its proven edited result.
        require(path in reviewed or path in selected.payload.get('changes',{}),
                'path-not-in-accepted-result')
        selection = [self.store.project,self.store.instance,'protected-review',work,number,selected.ref.sha256,path]
        after = reviewed_text_page(reviewed.get(path),self.store.load,selection=selection,cursor=cursor)
        require(self.store.root().ref == root,'list-changed')
        result = dict(work=work,title=plan.payload['title'],path=path,revision=number,
                      submission=selected.ref.sha256,before=None,after=after)
        if 'acceptance' in chain and selected is chain.get('submission'):
            result['decision'] = head.ref.sha256
        return result

    def view(self, work, revision_number=None):
        head,c=self.get(work)
        planned=c['plan']
        plan=planned.payload
        state=head.ref.kind.removeprefix('scoped-git.')
        result={'kind':'scoped-git-work','work':work,'state':state,'title':plan['title'],
                'base':plan['git']['base'],'inputs':plan['inputs'],'argv':[plan['tools']['checker']['path'],*plan['argv']],
                'check_environment':plan['check_environment'],
                'tools':{name:(value if name=='agent' and installed_claude_tool(value)
                               else {'path':value['path'],'sha256':value['sha256']})
                         for name,value in plan['tools'].items()}}
        if plan['check_environment'] == NODE_INPUT_ENV:
            result['readonly_node_inputs'] = {'manifest':NODE_INPUT_MANIFEST,
                                             'git_blob':plan['inputs'][NODE_INPUT_MANIFEST]}
        if planned.ref.version==1:
            result['target']=plan['target']
        else:
            result['targets']=sorted(self.preimages(planned))
        if plan.get('admission') is not None:
            result['protection_profile'] = plan['admission']['profile']
        if 'changes' in plan:
            result.update(changes=plan['changes'],renames=plan['renames'])
            if missing := new_parents(plan['ancestors']):
                result['new_directories'] = missing
                result['new_directories_can_remain_empty'] = True
                if not self.new_parent_effects_available():
                    result['start_unavailable']='scoped-git-new-parent-effects-unqualified'
        revision = c.get('revision')
        number = revision.payload['number'] if revision is not None else 1
        submitted = c.get('submission')
        if revision_number is not None:
            number,submitted,revision = self.review_at(c,revision_number)
            result.update(state='submission',revision=number,**self.submission_view(planned,submitted,number))
            if revision is not None:
                result['revision_request']=revision.payload['statement']
            return result
        if revision is not None:
            result.update(revision=number,revision_request=revision.payload['statement'],
                          previous_submission=link(revision,'previous').sha256)
        admission = plan.get('admission') or {}
        if (state in ('plan','approval','revision') and plan.get('pseudonym_grant')
                and (admission.get('os'), admission.get('architecture'), admission.get('agent'))
                == ('macos','arm64','claude-code')):
            from .work_start_preview import mac_claude_sign_in_check

            result['sign_in_check'] = mac_claude_sign_in_check()
            if state != 'plan':
                result['sign_in_check']['approval_id'] = self.receipt('sign-in-check',work,head.ref)
        if state=='plan':
            result['receipt']=self.receipt('approve',work,head.ref)
        if 'abandoned' in c:
            result['reason']=c['abandoned'].payload['reason']
        if 'session' in c:
            result['session']={name: value for name, value in c['session'].payload['session'].items()
                               if name != EDITING_COPY_PIN}
            if _codex_namespace_review(planned):
                _require_codex_namespace_proof(planned,result['session'])
                result['file_plan_validated'] = True
                result['copy_edited'] = False
        if submitted is not None:
            result.update(revision=number,**self.submission_view(planned,submitted,number))
            if 'released' not in c:
                result['receipt']=self.receipt('accept',work,submitted.ref)
            if head is submitted:
                result['revise_receipt']=self.receipt('revise',work,submitted.ref)
        if 'acceptance' in c:
            result['acceptance']=c['acceptance'].ref.sha256
        if 'released' in c:
            result['resolution']='keep-current'
            result['statement']=c['released'].payload['statement']
        if stopped := observation(self, head, c, work):
            result['interruption'] = stopped
        if state == 'start':
            from .platforms.provider_wait import read_provider_activity

            try:
                active_wait = read_provider_activity(self.authority.files,self.edit_root(head),head.ref.sha256)
            except (OSError, RecordError):
                active_wait = None
            if active_wait is not None:
                result['active_wait'] = active_wait
                if stopped is not None:
                    stopped['active_wait'] = active_wait
        if 'pseudonym_grant' in plan:
            from .platforms.windows_pseudonym_work import pseudonym_status

            if stopped and 'pseudonym' in stopped:
                result['pseudonym_status'] = stopped['pseudonym']
            else:
                try:
                    result['pseudonym_status'] = pseudonym_status(self,plan)
                except (OSError,RecordError):
                    result['pseudonym_status'] = dict(masking='unknown',copy='unknown',local_restoration='unknown')
                result['pseudonym_status']['v4_review'] = 'available' if submitted is not None else 'none'
        return result

    @contextmanager
    def index_pin(self, port):
        if sys.platform != 'win32':
            yield
            return
        _, topology = self.current_binding()
        path = self.git_index_path(topology)
        with port.api.ancestors(path), port.api.opened(path,access=0x80,share=1) as handle:
            info = port.api.state(handle,path)
            require(not info['directory'] and info['links']==1,'scoped-git-unavailable-index')
            yield

    def apply_windows(self, port, manifest, recovery, meta, verify, finish):
        item = manifest['items'][0]
        state = port.classify(manifest,recovery,meta)
        if state=='published-permission-pending':
            port.resume_permissions(manifest,recovery,meta,False)
            state = port.classify(manifest,recovery,meta)
        if state=='missing':
            require(port.recoverable_gap(manifest,recovery,False),'scoped-git-effect-unresolved')
            with port.destination(item['path'],manifest['ancestors']):
                verify()
                # No-replace protects a colleague's file arriving after classification.
                port.install_private(manifest,recovery,meta,False)
        elif state=='original':
            port.verify_copy(manifest,recovery,True)
            port.verify_copy(manifest,recovery,False)
            def removing():
                verify()
                port.mark_removal(manifest,reverse=False)
            with port.destination(item['path'],manifest['ancestors']) as target:
                port.remove_exact(target,item['pre'],item['pre_native'],meta,removing)
                port.install_private(manifest,recovery,meta,False)
        else:
            require(state=='published','scoped-git-effect-unresolved')
        with port.pin_final(manifest,recovery,meta,restoring=False):
            finish(lambda _:verify())

    def effect_manifest(self, effect):
        manifest=dict(self.obj(link(effect,'manifest')).payload)
        manifest.pop('links')
        return manifest

    def recovery_state(self, plan, effect, manifest, port):
        require(manifest['root']==port.root_identity and manifest['authority']==port.authority_identity,
                'effect-port-identity-mismatch')
        pins=self.preimages(plan)
        recovery=effect.payload['windows_recovery']
        if recovery is not None:
            require(sys.platform=='win32','scoped-git-reservation-invalid')
            names = {item['path'] for item in manifest['items']}
            require((effect.ref.version==1 and len(names)==1) or
                    (effect.ref.version in (2,4) and set(recovery)==names),'scoped-git-reservation-invalid')
        paths={}
        for index,item in enumerate(manifest['items']):
            name=item['path']
            pin=pins.get(name)
            require(pin and item['pre']==pin['entry'] and item['pre_native']==pin['native'],
                    'scoped-git-manifest-mismatch')
            target_manifest=manifest
            target_recovery=recovery
            post=effect.payload.get('post_metadata',{}).get(name,pin['metadata'])
            if recovery is not None and effect.ref.version in (2,4):
                target_manifest=port.item_manifest(manifest,item)
                target_recovery=recovery[name]
            path=self.recovery_target(port,target_manifest,index,item,pin,target_recovery,post,
                                      preparing=effect.ref.version==3)
            # The keep-current operation alone can continue without a verified
            # backup. The application path keeps its original hard failures.
            saved=None
            try:
                if item['pre'] is not None and target_recovery is not None:
                    port.verify_copy(target_manifest,target_recovery,True)
                    saved=str(port.copy_path(target_manifest,True))
                elif (item['pre'] is not None and effect.ref.version!=3 and
                      port.retained_original_matches(manifest,index)):
                    copy=self.authority.root/'effects'/manifest['application']/item['evacuated_name']
                    if metadata(copy,port,retained_original=True)==pin['metadata']:
                        saved=str(copy)
            except (OSError,RecordError,TimeoutExpired):
                pass
            paths[name]=dict(path,original_copy=saved,original_sha256=item['pre']['sha256'] if saved else None,
                             vacant_path_with_verified_original=path['current'] is None and
                             path['state'] in ('missing','published') and saved is not None)
        return paths

    def recovery_target(self, port, manifest, index, item, pin, recovery, post_metadata, *, preparing=False):
        name=item['path']
        current=native=protection=None
        try:
            if recovery is not None:
                if 'before' in recovery:
                    return port.describe_batch_target(manifest,recovery,pin['metadata'],post_metadata)
                return port.describe_recovery_target(manifest,recovery,pin['metadata'])
            if preparing and sys.platform=='win32':
                return port.describe_parent_preparation_target(manifest,item,pin['metadata'])
            require(sys.platform == 'darwin', 'scoped-git-reservation-invalid')
            current,native=port.inspect_target(name,manifest['ancestors'])
            if current is None:
                state='missing'
                if item['post'] is None and port.inspect_state(manifest,index)=={
                    'state':'post','retained_original_modified':False
                }:
                    state='published'
            else:
                path=port.root/name
                def stat_key(st):
                    return [st.st_dev,st.st_ino,st.st_ctime_ns,st.st_uid,st.st_gid,st.st_mode,st.st_flags]
                protection=stat_key(path.lstat())
                require(protection[0]==port.device and port.volume==native['volume'] and str(protection[1])==native['inode'],
                        'effect-file-changed')
                try:
                    observed_metadata=metadata(path,port,creation_mode=pin['entry'] is None)
                finally:
                    require(protection==stat_key(path.lstat()) and
                            port.inspect_target(name,manifest['ancestors'])==(current,native),'effect-file-changed')
                protection={'stat':protection,'metadata':observed_metadata}
                if observed_metadata==pin['metadata'] and current==item['pre'] and native==item['pre_native']:
                    state='original'
                elif observed_metadata==post_metadata and current==item['post'] and native==item['post_native']:
                    state='published'
                else:
                    state='foreign'
            return dict(state=state,current=current,native=native,protection=protection)
        except (OSError,RecordError,TimeoutExpired) as error:
            if isinstance(error,RecordError):
                reason=error.code
            elif isinstance(error,TimeoutExpired):
                reason='metadata-timeout'
            else:
                reason=f'os-error-{getattr(error,"winerror",None) or error.errno}'
            return dict(state='unverifiable',current=current,native=native,protection=protection,reason=reason)

    def recovery_receipt(self, work, effect, paths):
        return sha256(canonical_bytes({'effect':self.receipt('resolve-effect',work,effect.ref),'paths':paths})).hexdigest()

    def recovery_preview(self, work):
        head,c=self.get(work)
        return self.observed_recovery(work,head,c)

    def observed_recovery(self, work, head, c):
        effect=c.get('effect')
        require(effect is not None and 'acceptance' not in c,'scoped-git-effect-resolution-unavailable')
        manifest=self.effect_manifest(effect)
        port=self.port(c['plan'])
        with port.exclusion(create=False):
            if 'released' not in c:
                guard(self.store,expected_effect=effect.ref)
            paths=self.recovery_state(c['plan'],effect,manifest,port)
            pending=self.store.head(PENDING)
            require(self.store.head(self.key(work))==head.ref,'scoped-git-head-changed')
        result={'kind':'scoped-git-recovery','work':work,'state':'released' if 'released' in c else 'effect-pending',
                'paths':paths,'writing_blocked_for_project':pending is not None,
                'reservation_for_this_work':pending==effect.ref}
        if needed := new_parents(c['plan'].payload.get('ancestors',{})):
            result.update(new_directories=needed,new_directories_can_remain_empty=True)
        if head is effect:
            result['resolution']='keep-current'
            result['receipt']=self.recovery_receipt(work,effect,paths)
            result['message']='No application was running during this preview. Resolving keeps current files and records no acceptance.'
        return result

    def resolve_effect(self, operation, work, receipt, statement):
        text(statement)
        head,c=self.get(work)
        if head is c.get('released'):
            require(head.payload['receipt']==receipt and head.payload['statement']==statement,
                    'scoped-git-effect-resolution-changed')
            return self.view(work)
        require(head is c.get('effect'),'scoped-git-effect-resolution-unavailable')
        plan=c['plan']
        manifest=self.effect_manifest(head)
        port=self.port(plan)
        with port.exclusion(create=False):
            paths=self.recovery_state(plan,head,manifest,port)
            require(self.recovery_receipt(work,head,paths)==receipt,'scoped-git-recovery-preview-changed')
            # Releasing the reservation is an explicit bookkeeping decision.
            # Leave the installed, foreign and staged files untouched.
            pair=record('scoped-git.released',{'statement':statement,'receipt':receipt},{'previous':('decision',head.ref)})
            def verify(_):
                require(self.recovery_state(plan,head,manifest,port)==paths,'scoped-git-recovery-preview-changed')
            self.publish(operation,work,head.ref,pair,expected_pending=head.ref,clear=True,verify=verify)
        return self.view(work)

    def verify_darwin_post(self, port, manifest, item, file, expected, creation_paths):
        creation_mode=item['path'] in creation_paths
        observed=metadata(file,port,creation_mode=creation_mode)
        if creation_mode:
            port.check_add_parent(item['path'],manifest['ancestors'],observed['gid'])
        require(expected is None or observed==expected,'scoped-git-metadata-changed')
        return observed

    def apply_darwin(self, port, manifest, pins, post_metadata, creation_paths, unchanged, verify, finish):
        items=manifest['items']
        stage=self.authority.root/'effects'/manifest['application']
        def state(index):
            item = items[index]
            checked = port.inspect_state(manifest,index)
            require(not checked['retained_original_modified'],'scoped-git-retained-original-changed')
            status = checked['state']
            name = item['path']
            if item['pre'] is not None:
                original = self.ws.root/name if status=='pre' else stage/item['evacuated_name']
                require(metadata(original,port,retained_original=True)==pins[name]['metadata'],
                        'scoped-git-metadata-changed')
            if item['post'] is not None:
                post = self.ws.root/name if status=='post' else stage/item['post_name']
                self.verify_darwin_post(port,manifest,item,post,post_metadata[name],creation_paths)
            return status
        verify()
        unchanged()
        for index in range(len(items)):
            state(index)
        for index in range(len(items)):
            def before_item():
                verify()
                unchanged()
                for candidate in range(len(items)):
                    state(candidate)
            if state(index)!='post':
                port.apply_one(manifest,index,before_effect=before_item)
            port.sync(manifest,index)
        def applied(_):
            verify()
            unchanged()
            require(all(state(index)=='post' for index in range(len(items))),'scoped-git-effect-unresolved')
        finish(applied)

    def apply(self, operation, work, receipt, statement):
        text(statement)
        head,c=self.get(work)
        self.begin_action('accept', work, head)
        sub=c.get('submission')
        require(sub is not None and self.receipt('accept',work,sub.ref)==receipt,'scoped-git-receipt-changed')
        require('released' not in c,'scoped-git-effect-released')
        if 'effect' in c:
            require(c['effect'].payload['statement']==statement,'scoped-git-owner-decision-changed')
        if 'acceptance' in c:
            return self.view(work)
        plan=c['plan']
        if self.verify_sealed_review is None:
            require(not windows_claude_copy(plan.payload), 'scoped-git-recorded-review-unproven')
            self.require_managed_admission(plan)
        else:
            self.verify_sealed_review(c)
        missing = new_parents(plan.payload.get('ancestors',{}))
        require(not missing or self.new_parent_effects_available(),'scoped-git-new-parent-effects-unqualified')
        pins=self.preimages(plan)
        candidates=self.reviewed_refs(plan,sub)
        names = sub.payload['changes'] if sub.ref.version==3 else candidates
        changes=[]
        total=0
        for name in sorted(names):
            before=pins[name]['entry']
            after=None
            if name in candidates:
                body=self.obj(candidates[name]).payload
                require(body['size']<=LIMIT,'scoped-git-file-bytes')
                total += body['size']
                require(total<=TOTAL_LIMIT,'scoped-git-total-bytes')
                after={'path':name,'kind':'regular','mode':'100644','sha256':body['sha256'],'size':body['size']}
            require(after!=before,'scoped-git-no-change')
            changes.append({'path':name,'pre':before,'post':after})
        port=self.port(plan)
        def git_unchanged():
            require(self.plan_context(plan)[0]==plan.payload['git'],'scoped-git-context-changed')
        batch='changes' in plan.payload or (sys.platform=='win32' and plan.ref.version>1)
        reverse={destination:source for source,destination in plan.payload.get('renames',{}).items()}
        creation_paths={item['path'] for item in changes if item['pre'] is None and item['path'] not in reverse}
        def initial_metadata(item):
            return pins[reverse.get(item['path'],item['path'])]['metadata']
        def unchanged():
            used={item['path'] for item in changes}
            for name in pins.keys()-used:
                ancestors=plan.payload.get('ancestors')
                require(self.original(port,name,ancestors=ancestors)[0]==pins[name],
                        'scoped-git-target-changed')
        def prepare_metadata(manifest):
            recovery = None
            post_metadata = {}
            originals = self.original_refs(plan)
            if sys.platform=='win32' and not batch:
                target = changes[0]['path']
                recovery = port.recovery_inputs(manifest,body_bytes(originals[target],self.store.load),
                                                pins[target]['metadata'])
                post_metadata[target] = pins[target]['metadata']
            elif sys.platform=='win32':
                recovery,post_metadata = port.prepare_batch(manifest,pins,initial_metadata,lambda name:
                    body_bytes(originals[name],self.store.load),reverse)
            else:
                stage = self.authority.root/'effects'/manifest['application']
                for item in manifest['items']:
                    if item['post'] is not None:
                        post_metadata[item['path']] = self.verify_darwin_post(
                            port,manifest,item,stage/item['post_name'],initial_metadata(item),creation_paths)
            return recovery,post_metadata

        with port.exclusion(), self.index_pin(port):
            reread,new=self.get(work)
            require(reread.ref==head.ref,'scoped-git-head-changed')
            if 'effect' not in new:
                guard(self.store)
                endings = self.verify_preimage(plan,port)
                require_line_endings({name:self.raw(candidates[name]) for name in candidates.keys() & endings.keys()},endings)
                application='scoped-'+uuid4().hex
                options={'creation_paths':creation_paths} if sys.platform=='darwin' and creation_paths else {}
                manifest=port.prepare(application,changes,lambda name:body_bytes(candidates[name],self.store.load),
                                      **options)
                require([item['pre_native'] for item in manifest['items']]==
                        [pins[item['path']]['native'] for item in changes],'scoped-git-target-changed')
                recovery,post_metadata = (None,{}) if missing else prepare_metadata(manifest)
                ref=record('worker.manifest',manifest,{})
                payload={'statement':statement,'windows_recovery':recovery}
                if batch:
                    payload['post_metadata']=post_metadata
                pair=record('scoped-git.effect',payload,{'previous':('decision',sub.ref),'manifest':('integrity',ref[0])},
                            version=3 if missing else 2 if batch else 1)
                self.publish(operation+'-reserve',work,sub.ref,pair,objects=[ref],pending=pair[0],
                             verify=lambda _: self.verify_preimage(plan,port))
                effect=self.obj(pair[0])
            else:
                effect=new['effect']
                require(self.store.head(PENDING)==effect.ref,'scoped-git-effect-changed')
                manifest=self.effect_manifest(effect)
                recovery=effect.payload['windows_recovery']
                post_metadata=effect.payload.get('post_metadata',
                    {item['path']:pins[item['path']]['metadata'] for item in manifest['items']})
            observed=[{key:item[key] for key in ('path','pre','post')} for item in manifest['items']]
            require(observed==changes and all(item['pre_native']==pins[item['path']]['native'] for item in manifest['items']),
                    'scoped-git-manifest-mismatch')
            require(manifest['root']==port.root_identity and manifest['authority']==port.authority_identity,
                    'effect-port-identity-mismatch')
            if effect.ref.version==3:
                require(missing and all(name in plan.payload['ancestors'] and plan.payload['ancestors'][name]==value
                                        for name,value in manifest['ancestors'].items()),
                        'scoped-git-manifest-mismatch')
                preparation = effect.ref
                def verify_reservation():
                    git_unchanged()
                    guard(self.store,expected_effect=preparation)
                # A retry before any parent appeared is safe. If a parent now
                # exists, the old operation cannot determine who created it.
                self.verify_preimage(plan,port)
                resolved = port.create_approved_parents(manifest,verify_reservation)
                manifest = dict(manifest,ancestors=resolved)
                recovery,post_metadata = prepare_metadata(manifest)
                def verify_new_parents(_):
                    verify_reservation()
                    require(port._ancestors(manifest['items'])==resolved,'scoped-git-ancestor-changed')
                    require(all(self.original(port,item['path'],ancestors=resolved,absent=item['pre'] is None)[0]
                                ==pins[item['path']] for item in manifest['items']),'scoped-git-target-changed')

                ref = record('worker.manifest',manifest,{})
                pair = record('scoped-git.effect',{'statement':statement,'windows_recovery':recovery,
                              'post_metadata':post_metadata},{'previous':('decision',sub.ref),
                              'manifest':('integrity',ref[0]),'preparation':('integrity',preparation)},version=4)
                self.publish(operation+'-parents',work,preparation,pair,objects=[ref],
                             expected_pending=preparation,pending=pair[0],verify=verify_new_parents)
                effect = self.obj(pair[0])
            require(set(post_metadata)=={item['path'] for item in changes if item['post'] is not None},
                    'scoped-git-manifest-mismatch')
            if 'changes' in plan.payload:
                planned=plan.payload['ancestors']
                if missing:
                    require(effect.ref.version==4,'scoped-git-manifest-mismatch')
                    preparation = self.obj(link(effect,'preparation'))
                    before = self.effect_manifest(preparation)
                    require(preparation.ref.version==3 and preparation.payload['statement']==statement and
                            link(preparation,'previous')==sub.ref and
                            all(name in planned and planned[name]==value for name,value in before['ancestors'].items()) and
                            dict(manifest,ancestors=before['ancestors'])==before,'scoped-git-manifest-mismatch')
                require(all(name in planned and (planned[name]==value or
                            effect.ref.version==4 and planned[name] is None and value is not None)
                            for name,value in manifest['ancestors'].items()),'scoped-git-ancestor-changed')
            git_unchanged()
            terminal=record('scoped-git.acceptance',{}, {'previous':('decision',effect.ref)})
            def finish(verify):
                self.publish(operation+'-complete',work,effect.ref,terminal,expected_pending=effect.ref,
                             clear=True,verify=verify)
            def verify_effect():
                git_unchanged()
                require(self.store.head(PENDING)==effect.ref,'scoped-git-effect-changed')
            if sys.platform=='win32':
                if effect.ref.version in (2,4):
                    port.apply_batch(manifest,recovery,pins,post_metadata,unchanged,verify_effect,finish)
                else:
                    self.apply_windows(port,manifest,recovery,pins[changes[0]['path']]['metadata'],verify_effect,finish)
            else:
                self.apply_darwin(port,manifest,pins,post_metadata,creation_paths,unchanged,verify_effect,finish)
        return self.view(work)
