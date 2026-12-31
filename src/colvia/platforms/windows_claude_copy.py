"""A single approved Claude copy turn. The host alone opens the Work files."""
from hashlib import sha256
import json
from pathlib import Path
from uuid import UUID, uuid4

from ..codec import RecordError, canonical_bytes, decode_canonical, require
from ..records import link
from ..scoped_git_records import (pseudonym_target, revision_goal, validate_copy_plan,
                                  validate_copy_session, windows_claude_copy)
from .claude_extensions import disabled_plugins, windows_inventory
from .windows_pseudonym_work import ERROR, PSEUDONYM_RESULT_LIMIT, open_pseudonym_work
from .windows_scoped_git import ScopedRunner, _host_env

_RECEIPT = 'claude-copy-evidence.json'
_POLICY = {
    'version': 'windows-claude-copy-sdk-v1',
    'client': 'signed-native-installed',
    'editor': 'host-only',
    'tools': ['prepare_copy', 'edit_copy', 'read_result'],
    'input': 'owner-approved-copy-after-init',
    'container': 'processcontainer',
    'network': 'api-https-addresses-only',
    'subscription': 'claude.ai-personal',
}


def _hash(value):
    return sha256(canonical_bytes(value)).hexdigest()


def _argv(agent, plugins, session):
    settings = {
        'disableAllHooks': True, 'autoMemoryEnabled': False, 'disableClaudeAiConnectors': True,
        'syncClaudeAiPlugins': False, 'syncClaudeAiSkills': False, 'enabledPlugins': disabled_plugins(plugins),
        'permissions': {'blockReadsOutsideWorkingDirectories': True, 'blockWritesOutsideWorkingDirectories': True},
    }
    return [str(agent), '--print', '--safe-mode', '--restricted', '--input-format', 'stream-json',
            '--output-format', 'stream-json', '--verbose', '--no-session-persistence', '--setting-sources', '',
            '--permission-mode', 'manual', '--permission-prompts', 'host', '--permission-prompt-tool', 'stdio',
            '--settings', json.dumps(settings, separators=(',', ':')), '--tools', '', '--no-chrome',
            '--strict-mcp-config', '--mcp-config', '{"mcpServers":{"colvia":{"type":"sdk","name":"colvia"}}}',
            '--disable-slash-commands', '--session-id', session]


def _goal(chain):
    title = chain['plan'].payload['title']
    revision = chain.get('revision')
    return revision_goal(title, revision.payload['statement']) if revision else title


def _binding(chain, session):
    """Sealed records must survive retirement of the executable and scratch files."""
    revision = chain.get('revision')
    return _hash({
        'policy': session['policy_sha256'], 'runtime': session['probe_sha256'],
        'plan': chain['plan'].ref.sha256, 'approval': chain['approval'].ref.sha256,
        'revision': revision.ref.sha256 if revision else None, 'start': chain['start'].ref.sha256,
        'goal': _hash(_goal(chain)), 'session': session['session'], 'version': session['agent_version'],
        'image': chain['start'].payload['execution_agent'], 'proof': session['pseudonym'],
    })


def verify_recorded_session(chain):
    """Check the binding after the caller authenticates the release and decision chain."""
    plan = chain['plan'].payload
    validate_copy_plan(plan)
    session = chain['session'].payload['session']
    validate_copy_session(session)
    launch = session['claude_launch']
    image = chain['start'].payload['execution_agent']
    try:
        run = UUID(session['session'])
    except ValueError:
        raise RecordError(ERROR) from None
    require(windows_claude_copy(plan) and run.version == 4 and str(run) == session['session']
            and session['profile'] == plan['admission']['profile']
            and session['policy_sha256'] == _hash(_POLICY)
            and session['mxc_sha256'] == plan['tools']['mxc']['sha256']
            and session['pseudonym']['grant_sha256'] == plan['pseudonym_grant']
            and all(launch[key] == image[key] for key in ('path','sha256'))
            and launch['config_sha256'] == _binding(chain, session), ERROR)
    return True


def _validate_status(status, code, profile):
    # The subprocess response stays local. Only a boolean reaches the evidence.
    require(type(status) is dict and type(code) is int, ERROR)
    if code in (0, 1) and status.get('loggedIn') is False:
        return False
    return (code == 0 and status.get('loggedIn') is True and status.get('authMethod') == 'claude.ai'
            and status.get('apiProvider') == 'firstParty' and status.get('subscriptionType') in ('pro','max')
            and type(status.get('configDirectory')) is str and Path(status['configDirectory']) == profile)


def _verify_evidence(value, tools, arch, session):
    from .windows_claude_copy_mxc import verify_proof

    require(type(value) is dict and set(value) == {'auth','sdk','plugins','argv_sha256'}
            and type(value['plugins']) is list
            and value['argv_sha256'] == _hash(_argv(tools['agent']['path'], tuple(value['plugins']), session)), ERROR)
    for kind in ('auth','sdk'):
        require(verify_proof(value[kind], kind=kind, tools=tools, architecture=arch) is True, ERROR)
    require(value['sdk']['scope_sha256'] == value['auth']['scope_sha256']
            and value['sdk']['argv_sha256'] == value['argv_sha256']
            and value['auth']['authenticated'] is True, ERROR)


class CopyRunner(ScopedRunner):
    def __init__(self, files, *, managed_entry, service):
        super().__init__(files, managed_entry=managed_entry)
        self.service = service

    def _provisioned_tools(self):
        from ..protected_tools import ProtectedTools
        return ProtectedTools(self.managed_entry, 'claude-code', True)

    def _approved(self, directory, execution):
        from ..release_protected_tools import qualified_windows_copy_release

        head, chain = self.service.get(execution['work'])
        plan = chain['plan']
        validate_copy_plan(plan.payload)
        previous = chain.get('revision') or chain['approval']
        require(windows_claude_copy(plan.payload) and head is chain.get('start')
                and link(head, 'previous') == previous.ref and self.service.edit_root(head) == directory
                and self.service.requires_pseudonym_owner_review is True
                and plan.payload['admission']['architecture'] == self.architecture()
                and qualified_windows_copy_release(self.managed_entry.lease.verified.release)
                and plan.payload['admission']['runtime_manifest_sha256'] == self.managed_entry.pointer['manifest_sha256']
                and execution == dict(plan.payload, title=_goal(chain), tools=dict(
                    plan.payload['tools'], agent=head.payload['execution_agent'])), ERROR)
        return chain

    def _excluded(self, owner):
        from ..pseudonym_intake import verify_source

        home = self.managed_entry.home.root
        authorities = home/'authorities'
        require(self.service.authority.root.is_relative_to(authorities)
                and owner.root.is_relative_to(self.service.authority.root), ERROR)
        denied = [authorities, self.service.ws.root]
        locator = verify_source(self.service, owner.root, owner.grant)
        if locator is not None:
            denied.append(Path(decode_canonical(locator)))
        user = Path(_host_env()['USERPROFILE'])
        for path in (home/'codex-home', user/'.claude', user/'.codex'):
            try:
                path.lstat()
            except FileNotFoundError:
                continue
            denied.append(path)
        return tuple(denied)

    def _execute(self, directory, plan, version, chain, session):
        from .windows_claude_copy_mxc import run_auth, run_sdk
        from .windows_claude_copy_sdk import run_copy
        from .windows_group_workers import claude_managed_absent
        from .windows_pptx_pseudonym_provider import open_pptx_provider

        entry = self.managed_entry
        files, tools = self.files, plan['tools']
        arch = self.architecture()
        target, = pseudonym_target(plan['preimages'])
        path = directory/'editing'/target
        profile = self._provisioned_tools().claude_config(tools['agent']['path'], live=True)
        require(profile == entry.home.root/'claude-home', ERROR)
        profile_id = files.directory_identity(profile)
        claude_managed_absent(_host_env())
        # Nothing outside the host may open the owner area, including the
        # materialized check inputs, previous result and local mapping.
        scratch = entry.home.root/('copy-'+uuid4().hex)
        files.create_directory(scratch)
        auth, sdk = scratch/'auth', scratch/'sdk'
        files.create_directory(auth)
        files.create_directory(sdk)
        plugins = windows_inventory(tools['agent']['path'], scratch, architecture=arch)
        argv = _argv(tools['agent']['path'], plugins, session)

        def checkpoint():
            entry.lease.check()
            require(self.service.edit_root(chain['start']) == directory
                    and files.directory_identity(profile) == profile_id, ERROR)

        def read_edit():
            return files.read(path, PSEUDONYM_RESULT_LIMIT)

        with open_pseudonym_work(self.service, chain['plan'], checkpoint, read_edit, open_pptx_provider) as owner:
            denied = self._excluded(owner)
            common = dict(files=files, profile=profile, tools=tools, architecture=arch,
                          denied=denied, checkpoint=checkpoint)
            checked, status = run_auth(**common, directory=auth,
                validate=lambda value, code: _validate_status(value, code, profile))
            require(checked is True and status.get('authenticated') is True, 'scoped-git-claude-copy-login-required')
            from .windows_claude_copy_mxc import verify_proof
            require(verify_proof(status, kind='auth', tools=tools, architecture=arch) is True, ERROR)
            checkpoint()
            claude_managed_absent(_host_env())
            require(self._approved(directory, plan)['start'].ref == chain['start'].ref, ERROR)
            owner.verify_approval()

            def interact(wire):
                # Bind both checks before the first user frame. A later receipt
                # comparison alone cannot undo disclosure to a replaced profile.
                checkpoint()
                require(self._approved(directory, plan)['start'].ref == chain['start'].ref, ERROR)
                owner.verify_approval()
                return run_copy(wire, owner, files, path, session, sdk/'work',
                                version.removesuffix(' (Claude Code)'), plan['title'])

            receipt, executed = run_sdk(**common, directory=sdk, argv=argv, interact=interact, inputs={})
            checkpoint()
            require(receipt['edit_sha256'] == sha256(read_edit()).hexdigest()
                    and receipt['grant_sha256'] == plan['pseudonym_grant'], ERROR)
        evidence = dict(auth=status, sdk=executed, plugins=list(plugins), argv_sha256=_hash(argv))
        _verify_evidence(evidence, tools, arch, session)
        require(self._approved(directory, plan)['start'].ref == chain['start'].ref, ERROR)
        files.create(directory/_RECEIPT, canonical_bytes(evidence))
        return receipt, _hash(evidence)

    def _start_bound(self, directory, plan, *, live_version=None):
        # The inherited start() pins all three concrete images in an ExitStack.
        # Its fixed-path branch never qualifies for an SDK Work.
        try:
            require(type(live_version) is str, ERROR)
            chain = self._approved(directory, plan)
            session = str(uuid4())
            receipt, probe = self._execute(directory, plan, live_version, chain, session)
            image = plan['tools']['agent']
            result = dict(session=session, protected=True, closed=True, child='closed',
                          profile=plan['admission']['profile'], policy_sha256=_hash(_POLICY),
                          probe_sha256=probe, agent_version=live_version, mxc_sha256=self.mxc_digest,
                          pseudonym=receipt)
            result['claude_launch'] = dict(path=image['path'], sha256=image['sha256'],
                                            version=live_version, config_sha256=_binding(chain, result))
            validate_copy_session(result)
            return result
        except (OSError, ValueError, KeyError, TypeError) as exc:
            if isinstance(exc, RecordError) and exc.code in (
                    'windows-child-closure-unknown','windows-pipe-closure-unknown',
                    'windows-child-spawn-closure-unknown','windows-child-cleanup-unknown',
                    'scoped-git-session-closure-unproven'):
                raise
            failure = self._preflight_failure(exc)
            return dict(failure, child='closed', reason='policy-unproven')

    def check_started(self, sealed, scratch, plan, inputs, directory, session):
        """Use the sealed Node checker. Never start or rediscover the customer's CLI here."""
        from ..protected_tools import ProtectedTools
        from ..recorded_review import require_submit_release

        head, chain = self.service.get(plan['work'])
        require(head is chain.get('session') and plan == chain['plan'].payload
                and head.payload['session'] == session and self.service.edit_root(chain['start']) == directory, ERROR)
        verify_recorded_session(chain)
        raw = self.files.read(directory/_RECEIPT, 64 * 1024)
        require(sha256(raw).hexdigest() == session['probe_sha256'], ERROR)
        tools = {key:plan['tools'][key] for key in ('mxc','checker')}
        _verify_evidence(decode_canonical(raw), dict(tools, agent=chain['start'].payload['execution_agent']),
                         self.architecture(), session['session'])
        entry = self.managed_entry
        slot = require_submit_release(entry, plan)
        supplied = ProtectedTools(entry, 'claude-code', True, slot_override=slot)
        supplied.verify_foundation(tools)
        paths = self._pinned_tool_paths(tools)
        shell = self._signed_container_shell(tools, paths, _host_env())
        return self._check(sealed, scratch, plan, inputs, paths, shell, supplied.claude_login_root(), tools)
