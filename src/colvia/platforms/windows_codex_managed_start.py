"""Bind the first native Windows Codex turn to a real managed Work start reservation."""

from contextlib import ExitStack, contextmanager
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from ..codec import RecordError, canonical_bytes, require
from ..effects import guard
from ..execution import schema
from ..scoped_git_records import LIMIT, TOTAL_LIMIT, PSEUDONYM_PLANS, filename, revision_goal, scoped_paths
from ..scoped_git_release import qualified_scope
from ..scoped_git_interruption import first_failure
from .windows_codex_first_work import WorkAuthorization, run_approved_first_work
from .windows_codex_native_inputs import WindowsCodexNativeStartup
from .windows_codex_scoped_startup import ENGINE_SHA_BY_ARCHITECTURE, PROFILE, local
from .codex_managed_policy import MANAGED_POLICY_ISSUES
from .windows_codex_sealed_check import sealed_input_digest
from .windows_codex_startup_channel import _CLOSURE as _JOB_CLOSURE
from .windows_codex_startup_channel import record_work_refusal, watch_work
from .windows_codex_start_bridge import _approved_reservation, _prepared_scope
from .windows_process import run

_ERROR = 'scoped-git-codex-managed-start-unproven'
_CLOSURE = 'scoped-git-session-closure-unproven'
_PROJECTION = 'scoped-git-codex-closed-projection-unproven'


def _planned_goal(plan, revision, execution_plan):
    title = plan.payload['title']
    if revision is not None:
        title = revision_goal(title,revision.payload['statement'])
    require(dict(plan.payload,title=title) == execution_plan,_ERROR)
    return title


def require_projection_layout(files, edit, names):
    expected = {edit:set()}
    for name in scoped_paths(names):
        current = edit
        parts = name.split('/')
        for component in parts[:-1]:
            expected[current].add(component)
            current = current/component
            expected.setdefault(current,set())
        expected[current].add(parts[-1])
    for directory, children in expected.items():
        before = files.directory_identity(directory)
        seen = set()
        for entry in directory.iterdir():
            require(entry.name in children and entry.name not in seen, _PROJECTION)
            seen.add(entry.name)
        require(seen == children and files.directory_identity(directory) == before, _PROJECTION)


def closed_projection_digest(service, edit, plan, *, observed_postimage=None, observed_postimages=None):
    """Read the exact witness bytes after the Work's owned Job has closed."""
    fixed = service.input_bytes(plan)
    files = service.authority.files
    if 'changes' in plan.payload:
        names = [name for name,action in plan.payload['changes'].items() if action != 'delete']
        require(observed_postimage is None and type(observed_postimages) is dict and
                observed_postimages.keys() == set(names) and fixed.keys().isdisjoint(plan.payload['changes']),
                _PROJECTION)
        require_projection_layout(files,edit,[*fixed,*names])
        for name, expected in fixed.items():
            require(files.read(edit/name,len(expected)) == expected, _PROJECTION)
        result = dict(fixed)
        total = sum(map(len,fixed.values()))
        for name in names:
            body = files.read(edit/name,LIMIT)
            total += len(body)
            require(total <= TOTAL_LIMIT and sha256(body).hexdigest() == observed_postimages[name], _PROJECTION)
            result[name] = body
        require_projection_layout(files, edit, result)
        return sealed_input_digest(result)
    target, = plan.payload['preimages']
    require(observed_postimages is None and target not in fixed, _PROJECTION)
    for name, expected in fixed.items():
        require(files.read(edit / filename(name), len(expected)) == expected, _PROJECTION)
    changed = files.read(edit / filename(target), LIMIT)
    if observed_postimage is not None:
        require(sha256(changed).hexdigest() == observed_postimage, _PROJECTION)
    require(sum(map(len, fixed.values())) + len(changed) <= TOTAL_LIMIT, _PROJECTION)
    return sealed_input_digest({**fixed, target: changed})


def _closed_launch_digest(service, edit, plan, launch, postimages):
    """Bind the closed Job's file evidence to the approved projection."""
    require(type(postimages) is dict, _PROJECTION)
    # A new or untracked pseudonym target uses a change plan but still has
    # only one writable file. Never infer edit permissions from this shape.
    if 'changes' in plan.payload:
        require(postimages.keys() == {str(path) for path in launch.writes}, _PROJECTION)
        observed = {path.relative_to(launch.edit).as_posix(): postimages[str(path)]
                    for path in launch.writes}
        return closed_projection_digest(service, edit, plan, observed_postimages=observed)
    target, = launch.writes
    require(postimages.keys() <= {str(target)} and
            target.relative_to(launch.edit).as_posix() in plan.payload['preimages'], _PROJECTION)
    if plan.ref.version in PSEUDONYM_PLANS:
        require(type(postimages.get(str(target))) is str, _PROJECTION)
    return closed_projection_digest(service, edit, plan, observed_postimage=postimages.get(str(target)))


def _verify_runtime(entry, launch, pseudonym):
    from ..protected_tools import ProtectedTools

    if getattr(launch,'verified_runtime',None) is None:
        ProtectedTools(entry,'codex',pseudonym).verify_codex_signatures(
            launch.executable,version=launch.runtime.version)
    result = run([str(launch.executable),'--version'],cwd=str(launch.edit),
                 env=dict(launch.environment),seconds=15,output_limit=16384)
    require(result.code==0 and result.stdout.strip()==f'codex-cli {launch.runtime.version}'.encode('ascii'),
            'scoped-git-codex-runtime-version-unqualified')


class StartAttempt:
    def __init__(self, native, verify_runtime=None):
        self.native = native
        self.verify_runtime = verify_runtime
        self.image = None
        self.requested = False
        self.channel = None
        self.progress = None

    @contextmanager
    def hold_inputs(self, launch):
        with self.native.hold_inputs(launch) as search_identity:
            if self.verify_runtime is not None:
                self.verify_runtime(launch)
                self.image = {'path':str(launch.executable),'sha256':launch.engine_sha256,
                              'version':launch.runtime.version,'portable_sha256':launch.native_inventory_sha256,
                              'launch_sha256':launch.digest()}
                if search_identity is not None:
                    self.image['search_identity_sha256'] = search_identity
            yield

    @contextmanager
    def open_owned(self, *args, **kwargs):
        require(not self.requested, _ERROR)
        self.requested = True
        if self.image is not None:
            resume = kwargs['before_resume']
            def verify_image(child):
                require(child.has_image(self.image['path']),'scoped-git-codex-runtime-image-unproven')
                resume(child)
            kwargs['before_resume'] = verify_image
        if self.progress is not None:
            self.progress["stage"] = "app-server-opening"
        with self.native.open_owned(*args, **kwargs) as channel:
            self.channel = channel
            if self.progress is not None:
                channel.work_progress = self.progress
                watch_work(channel, 'app-server-startup')
                self.progress["stage"] = "app-server-open"
            yield channel

    def child_state(self):
        if not self.requested:
            return 'not-launched'
        if self.channel is not None and self.channel.owned_closure_proven is True:
            return 'closed'
        return 'unknown'


def start_reserved_codex(entry, service, directory, plan_payload, inspected_tools, approved_release,
                         *, home, host_environment, observe, pseudonym_provider=None, owned_check_factory=None):
    """Return the common runner outcome for one initial, stored v4 reservation.

    The release must supply an independent live observer, installed tool
    pins, and verified qualification. This function adds no installed routes
    or release entries. The caller owns common reservation/publication.
    """
    attempt = None
    try:
        require(callable(observe) and type(approved_release) is dict, _ERROR)
        pseudonym = plan_payload.get('pseudonym_grant') is not None
        with qualified_scope(entry, 'codex', inspected_tools, approved=approved_release,
                             pseudonym=pseudonym) as release, ExitStack() as vendor_runtime:
            manifest = release['runtime_manifest_sha256']
            architecture = release['architecture']
            require(release['platform'] == 'windows' and architecture in ENGINE_SHA_BY_ARCHITECTURE and
                    release['profile'] == PROFILE, _ERROR)
            search_member = None
            verify_runtime = None
            portable_in_place = False
            verified_runtime = None
            if getattr(getattr(entry,'home',None),'os_name',None) == 'windows':
                from ..protected_tools import ProtectedTools

                from .windows_codex_mxc_check import probe_process_container
                from .windows_scoped_git import ScopedRunner, _host_env

                tools = ProtectedTools(entry, 'codex', pseudonym)
                tools.verify_selected(inspected_tools)
                runner = ScopedRunner(service.authority.files)
                runner._require_tool_runtime(inspected_tools)
                mxc = inspected_tools['mxc']
                with runner._pin('mxc', mxc):
                    probe_process_container(mxc['path'], _host_env())
                portable_in_place = tools.uses_installed_codex(inspected_tools)
                if portable_in_place:
                    selected = inspected_tools['agent']
                    verified_runtime, search_member = vendor_runtime.enter_context(tools.hold_verified_codex(selected))
                    vendor_runtime.enter_context(runner._pin('agent',selected))
                def verify_runtime(launch):
                    _verify_runtime(entry,launch,pseudonym)
            native_options = {'search_member':search_member} if search_member is not None else {}
            native = WindowsCodexNativeStartup(service.authority.files,qualified_boundary=None,
                                               architecture=architecture,**native_options)
            attempt = StartAttempt(native,verify_runtime)
            guard(service.store)
            work = plan_payload['work']
            present, chain = service.get(work)
            head, plan, approval = _approved_reservation(
                service, work, present.ref.sha256, inspection_manifest_sha256=manifest,
                architecture=architecture, verified_runtime=verified_runtime,
                allow_revision=True, execution_tools=inspected_tools)
            require(present.ref == head.ref,_ERROR)
            revision = chain.get('revision')
            text = _planned_goal(plan, revision, plan_payload)
            require(plan.ref.version in (4,5,*PSEUDONYM_PLANS) and
                    local(str(directory)) == local(str(service.edit_root(head))), _ERROR)
            require((plan.ref.version in PSEUDONYM_PLANS) is pseudonym, _ERROR)
            expanded = plan.ref.version == 5
            owned_scope_check = release.get('owned_scope_check') is True
            x64_pseudonym = pseudonym and architecture == 'x64'
            require(not x64_pseudonym or (owned_scope_check and portable_in_place and
                    verified_runtime is not None and search_member is not None), _ERROR)
            require((owned_check_factory is not None) == owned_scope_check and
                    (not owned_scope_check or (architecture == 'x64' and
                     release.get('protected_code_mode') is True and release.get('colvia_file_worker') is True
                     and callable(owned_check_factory))), _ERROR)
            arm64_file_worker = architecture == 'arm64'
            require(not arm64_file_worker or (release.get('protected_code_mode') is True and
                    release.get('colvia_file_worker') is True), _ERROR)
            require(not pseudonym or ((architecture == 'arm64' or x64_pseudonym) and
                    callable(pseudonym_provider)
                    and release.get('pseudonym_documents') is True
                    and release.get('protected_code_mode') is True and release.get('colvia_file_worker') is True),_ERROR)
            if arm64_file_worker and not pseudonym:
                from ..pseudonym_intake import ensure_pseudonym_store

                # The ARM64 MXC helper needs this denied path to exist even
                # when the project has never prepared a pseudonym copy.
                ensure_pseudonym_store(service)
            with _prepared_scope(service, work, head, plan, approval, {'release':release},
                                 home=home, host_environment=host_environment,
                                 architecture=architecture,
                                 verified_runtime=verified_runtime, execution_tools=inspected_tools
                                 ) as (launch, binding, registration), ExitStack() as private:
                protected = release.get('protected_code_mode') is True
                file_worker = protected and release.get('colvia_file_worker') is True
                if protected:
                    launch = replace(launch,code_mode_host=True,file_worker=file_worker,pseudonym=pseudonym,
                                     expanded_file_worker=expanded,portable_in_place=portable_in_place,
                                     search_member=search_member)
                require(not x64_pseudonym or launch.x64_pseudonym_in_place, _ERROR)
                require(not expanded or (launch.file_worker and (owned_scope_check or arm64_file_worker)), _ERROR)
                require(search_member is None or (launch.search_member == search_member and
                        (owned_scope_check or arm64_file_worker)),_ERROR)

                def checkpoint():
                    entry.lease.check()
                    require(entry.pointer['manifest_sha256'] == manifest, _ERROR)
                    guard(service.store)
                    current, chain = service.get(work)
                    require(current.ref == head.ref and chain['approval'].ref == approval.ref and
                            chain['plan'].ref == plan.ref, _ERROR)
                    registered, _ = service.current_binding()
                    require(registered.sha256 == registration, _ERROR)

                @contextmanager
                def qualify(exact):
                    require(exact is launch and exact.work_sha256 == binding, _ERROR)
                    checkpoint()
                    yield WorkAuthorization(launch.digest(), binding, schema.digest(text), manifest)
                    checkpoint()

                references = {}
                if file_worker and not pseudonym and len(plan.payload['inputs']) > 1:
                    input_bytes = service.input_bytes(plan)
                    names = sorted(set(plan.payload['inputs']) - {plan.payload['argv'][-1]})
                    references = {f'approved-reference-{index}':(
                        launch.edit/name,sha256(input_bytes[name]).hexdigest())
                        for index,name in enumerate(names,1)}
                reference_paths = {path for path,_ in references.values()}

                approved_file_reads = file_worker and not pseudonym and (owned_scope_check or arm64_file_worker)
                files = service.authority.files
                edit_identities = {}
                if approved_file_reads or pseudonym:
                    checkpoint()
                    edit_identities = {path: files.identity(Path(str(path))) for path in launch.writes}

                def read_projection(target):
                    require(target in launch.writes or target in reference_paths, _PROJECTION)
                    path = Path(str(target))
                    if target in edit_identities:
                        checkpoint()
                        return files.read(path, LIMIT, expected_identity=edit_identities[target])
                    if target in reference_paths:
                        checkpoint()
                    return files.read(path, LIMIT)

                edit_option = {'approved_references':references} if references else {}
                if file_worker:
                    from .windows_codex_file_editor import WindowsFileEditor

                    def file_editor(channel, target=None):
                        return WindowsFileEditor(service.authority.files,launch,inspected_tools,
                                                 release['tool_sha256']['checker'],channel,checkpoint,
                                                 target=target,verified_runtime=verified_runtime)
                    edit_option['file_editor'] = file_editor
                if owned_scope_check or arm64_file_worker:
                    attempt.progress = {"version": 2, "stage": "preflight", "turn_request": "not-written"}
                if expanded:
                    planned = service.start_projection_bytes(plan, approval, revision)
                    postimages = {name:sha256(body).hexdigest() for name,body in planned.items()}
                    if launch.namespace_plan_sha256 is not None:
                        from .windows_codex_namespace_plan import NamespacePlan

                        def verify_projection():
                            checkpoint()
                            service.verify_preimage(plan,service.port(),check_paths=True)
                            edit = service.edit_root(head)/'editing'
                            return closed_projection_digest(service,edit,plan,observed_postimages=postimages)

                        namespace_work = NamespacePlan(launch,service.authority.files,verify_projection,
                            {str(path):postimages[path.relative_to(launch.edit).as_posix()] for path in launch.writes})
                        namespace_work.prepare()
                        edit_option['namespace_plan'] = namespace_work
                    else:
                        edit_option['expanded_preimages'] = {
                            path:postimages[path.relative_to(launch.edit).as_posix()] for path in launch.writes
                        }
                elif approved_file_reads:
                    target, = launch.writes
                    planned = service.start_projection_bytes(plan, approval, revision)
                    edit_option['single_preimage_sha256'] = sha256(
                        planned[target.relative_to(launch.edit).as_posix()]).hexdigest()
                if owned_scope_check:
                    from .windows_codex_owned_check import ApprovedCheck

                    checkpoint()
                    owned_check = owned_check_factory(service.authority.files,launch,manifest,inspected_tools,checkpoint)
                    require(type(owned_check) is ApprovedCheck and owned_check.work_sha256 == binding and
                            owned_check.manifest_sha256 == manifest, _ERROR)
                    edit_option['owned_check'] = owned_check
                if pseudonym:
                    from ..pseudonym_builtin_check import builtin_inputs
                    from .windows_pseudonym_work import open_pseudonym_work

                    fixed_check=builtin_inputs(plan.payload)
                    if fixed_check:
                        checkpoint()
                        for name, expected in fixed_check.items():
                            require(files.read(directory/'editing'/name,len(expected)) == expected,_PROJECTION)
                        checkpoint()

                    target, = launch.writes
                    local_work = private.enter_context(open_pseudonym_work(service,plan,checkpoint,
                                                          lambda:read_projection(target),pseudonym_provider))
                    require(local_work.driver.safe_for_agent(text),_ERROR)
                    edit_option['pseudonym_work'] = local_work
                result = run_approved_first_work(launch, attempt, text, qualify=qualify,
                    observe=observe, read_projection=read_projection, before_turn=checkpoint,**edit_option)
                require(attempt.child_state() == 'closed' and result['state'] == 'completed-and-closed' and
                        result['manifest_sha256'] == manifest and result['work_sha256'] == binding and
                        result['launch_sha256'] == launch.digest(), _ERROR)
                watch_work(attempt.channel, 'closed-file-projection')
                input_digest = _closed_launch_digest(
                    service, service.edit_root(head)/'editing', plan, launch, result['file_postimages'])
            checkpoint()
            provider_policy_status = result.get('provider_policy_status')
            if owned_scope_check or arm64_file_worker:
                require(provider_policy_status in ('confirmed', 'unconfirmed'), _ERROR)
            namespace_proof = result.get('namespace_proof_sha256')
            require((namespace_proof is not None) is (launch.namespace_plan_sha256 is not None), _ERROR)
            if namespace_proof is not None:
                schema.sha(namespace_proof)
                require('file_edit_sha256' not in result, _ERROR)
            if attempt.image is not None:
                require(attempt.image['launch_sha256']==result['launch_sha256'],_ERROR)
            execution = {}
            if head.ref.version in (3,4):
                actual = inspected_tools['agent']
                require(attempt.image is not None and 'search_identity_sha256' in attempt.image and
                        head.payload['execution_agent'] == actual and
                        local(attempt.image['path']) == local(actual['path']) and
                        attempt.image['sha256'] == actual['sha256'] and
                        release['tool_sha256'] == {role:value['sha256'] for role,value in inspected_tools.items()},
                        _ERROR)
                execution['codex_execution'] = {'admission':plan.payload['admission'],'agent':actual}
            if attempt.progress is not None:
                attempt.progress["stage"] = "closed-projection-verified"
            return {'closed':True, 'protected':True, 'child':'closed', 'profile':PROFILE,
                    'agent_version':launch.runtime.version, 'session':result['thread_sha256'],
                    'probe_sha256':schema.digest({'turn':result, 'sealed_input_sha256':input_digest}),
                    'sealed_input_sha256':input_digest, 'policy_sha256':result['configuration_sha256'],
                    'scope_sha256':result['scope_sha256'], 'binding_sha256':binding,
                    'turn_sha256':result['turn_sha256'],
                    **({'codex_feature_audit':result['codex_feature_audit']} if 'codex_feature_audit' in result else {}),
                    **({'codex_notice_audit':result['codex_notice_audit']} if 'codex_notice_audit' in result else {}),
                    **({'codex_launch':attempt.image} if attempt.image is not None else {}),
                    **execution,
                    **({'codex_job':result['portable_job']} if 'portable_job' in result else {}),
                    **({'provider_policy_status': provider_policy_status} if provider_policy_status is not None else {}),
                    **({'namespace_proof_sha256':namespace_proof} if namespace_proof is not None else {}),
                    **({'pseudonym': result['pseudonym']} if pseudonym else {})}
    except (OSError, RecordError, ValueError, KeyError, KeyboardInterrupt) as error:
        if attempt is not None and attempt.progress is not None:
            stage = getattr(attempt.channel, 'work_check', attempt.progress['stage'])
            record_work_refusal(attempt.progress, stage, error)
        child = attempt.child_state() if attempt is not None else 'not-launched'
        if child == 'unknown' or (isinstance(error, RecordError) and error.code == _JOB_CLOSURE):
            # Common start must leave the durable reservation pending. It must
            # not publish abandonment or admit a submission when closure is unknown.
            raise RecordError(_CLOSURE) from error
        outcome = {'closed':True, 'protected':False, 'child':child,
                   'reason':'launch-preflight-failed' if child == 'not-launched' else 'policy-unproven'}
        if attempt is not None and attempt.verify_runtime is not None:
            outcome['first_failure'] = first_failure(error)
        if child == 'closed' and isinstance(error, RecordError) and (
                error.code == 'scoped-git-codex-login-required' or error.code in MANAGED_POLICY_ISSUES):
            outcome['start_issue'] = error.code
        return outcome
    finally:
        if attempt is not None and attempt.progress is not None:
            # The receipt records no wire data. Its presence does not qualify a Work.
            try:
                receipt = dict(attempt.progress, child=attempt.child_state())
                service.authority.files.create(directory/'codex-start-steps.json', canonical_bytes(receipt))
            except (OSError, RecordError):
                pass
