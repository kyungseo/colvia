"""One reviewed Codex turn in the same owned Windows Job as startup."""

from contextlib import ExitStack
from dataclasses import dataclass
from hashlib import sha256
from secrets import token_hex
from queue import Empty
import os
from pathlib import PureWindowsPath
import re
import time
from types import MappingProxyType

from ..codec import RecordError, canonical_list_digest, require
from ..execution import schema
from .codex_managed_policy import confirm_completed_turn_requirements, confirm_requirements
from .codex_moderation import is_final_show_decision, is_show_display
from .windows_codex_notice import (display_item, informational_notice, notice_audit, observation_fields,
                                   observe_information_fields, policy_notice_fields, remember_item)
from .windows_codex_scoped_startup import PROFILE, _policy, inspect_startup, local
from .windows_codex_startup_channel import (StartupChannel, _CLOSURE, check_moderation_fields,
                                            mark_work, record_channel_refusal, watch_work)
from .windows_codex_job_monitor import JobMonitor
from .windows_job import (Child, JobMemberIdentity, JobSnapshot, ObservationHandles,
                          PrimaryTokenObservation, StartupProcessEvents)

_ERROR = 'scoped-git-codex-work-unproven'
_MAX_FRAMES_WITHOUT_PROGRESS = 2048
_MAX_ACTIVE_TOOL_ITEMS = 64
_TURN_NOTICES = {
    'thread/tokenUsage/updated', 'turn/diff/updated', 'turn/plan/updated',
    'item/agentMessage/delta', 'item/plan/delta', 'item/commandExecution/outputDelta',
    'item/fileChange/outputDelta', 'item/fileChange/patchUpdated',
    'item/reasoning/summaryTextDelta', 'item/reasoning/summaryPartAdded', 'item/reasoning/textDelta',
    'item/started', 'item/completed',
}
_ITEMS = {'userMessage', 'agentMessage', 'plan', 'reasoning', 'commandExecution', 'fileChange'}

_DELTA_ITEMS = {
    'item/agentMessage/delta': 'agentMessage',
    'item/plan/delta': 'plan',
    'item/reasoning/summaryTextDelta': 'reasoning',
    'item/reasoning/textDelta': 'reasoning',
}


class TurnProgress:
    """Track validated transitions independently of traffic volume."""

    def __init__(self, channel):
        self.channel = channel
        self.opened = {}
        self.closed = set()
        self.deltas = {}
        self.without_progress = 0

    def frame(self):
        if self.without_progress >= _MAX_FRAMES_WITHOUT_PROGRESS:
            watch_work(self.channel, 'turn-frame-limit')
            raise RecordError(_ERROR)
        self.without_progress += 1

    def note(self):
        self.without_progress = 0
        self.channel.note_work_progress()

    def item(self, method, item):
        ident = item.get('id')
        kind = item['type']
        if type(ident) is not str or not 0 < len(ident) <= 512:
            return
        if method == 'item/started' and ident not in self.opened and ident not in self.closed:
            self.opened[ident] = kind
        elif method == 'item/completed' and self.opened.get(ident) == kind:
            self.opened.pop(ident)
            self.closed.add(ident)
            self.deltas.pop(ident,None)
        else:
            return
        self.note()

    def delta(self, method, params):
        ident, delta = params.get('itemId'), params.get('delta')
        if (method not in _DELTA_ITEMS or type(ident) is not str
                or self.opened.get(ident) != _DELTA_ITEMS[method] or type(delta) is not str or not delta.strip()):
            return
        token = method, sha256(delta.encode('utf-8', errors='surrogatepass')).digest()
        seen = self.deltas.setdefault(ident,set())
        if token not in seen:
            seen.add(token)
            self.note()


@dataclass(frozen=True)
class WorkAuthorization:
    """Produced only while the managed lease and this Work's approval are held."""

    launch_sha256: str
    work_sha256: str
    prompt_sha256: str
    manifest_sha256: str


@dataclass(frozen=True)
class SuspendedWorkObservation:
    """The release-owned observer is active before this assigned child runs."""

    handles: ObservationHandles
    launch_sha256: str


@dataclass(frozen=True)
class LiveWorkObservation:
    """Independent observations from the same watcher after startup."""

    channel: StartupChannel
    launch_sha256: str
    thread_id: str
    configuration_sha256: str
    scope_sha256: str
    file_scope_confirmed: bool
    suspended: SuspendedWorkObservation
    configuration_isolated: bool
    startup_probe_children_closed: bool


def observation_digests(launch):
    """Expected launch configuration and file/network scope, never proof."""
    configuration = schema.digest({'argv':list(launch.argv()), 'environment':dict(launch.environment)})
    return configuration,schema.digest(_policy(launch))


@dataclass(frozen=True)
class ToolObservation:
    claim_sha256: str
    effect_sha256: str
    child: JobMemberIdentity | None = None
    expected_os_command_sha256: str | None = None
    observed_os_command_sha256: str | None = None
    primary_token: PrimaryTokenObservation | None = None

    def record(self):
        return {'claim_sha256': self.claim_sha256, 'effect_sha256': self.effect_sha256,
                'child': self.child.record() if self.child is not None else None,
                'expected_os_command_sha256': self.expected_os_command_sha256,
                'observed_os_command_sha256': self.observed_os_command_sha256,
                'primary_token': self.primary_token.record() if self.primary_token is not None else None}


@dataclass(frozen=True)
class TurnObservation:
    # Native evidence captured by the release-owned monitor of the actual turn.

    binding_sha256: str
    raw: bytes
    tools: tuple[ToolObservation, ...]


def has_pre_resume_observer(observe):
    return callable(observe) and all(callable(getattr(observe, method, None)) for method in (
        'before_resume', 'watch_turn', 'verify_turn'))


def _verify_finished_turn(watch, verify, proof, approval, challenge, thread, turn,
                          job, members, turn_members, claims, observed_tokens, observed_commands,
                          file_effects, job_coverage):
    # A file observer consumes an independently read transition. Its own
    # effect claim still has to match the managed witness for that exact item.
    observation = watch.finish(thread, turn, job, members, turn_members, claims,
                               MappingProxyType(file_effects), job_coverage=MappingProxyType(job_coverage))
    require(type(observation) is TurnObservation and type(observation.raw) is bytes and
            0 < len(observation.raw) <= 65536 and type(observation.tools) is tuple and
            len(observation.tools) == len(claims), _ERROR)
    seen_children = set()
    for (kind, claim), tool in zip(claims, observation.tools, strict=True):
        require(type(tool) is ToolObservation and tool.claim_sha256 == claim, _ERROR)
        schema.sha(tool.effect_sha256)
        if kind == 'commandExecution':
            require(type(tool.child) is JobMemberIdentity and tool.child in turn_members and
                    tool.child not in seen_children, _ERROR)
            schema.sha(tool.observed_os_command_sha256)
            require(tool.expected_os_command_sha256 == tool.observed_os_command_sha256
                    == observed_commands.get(tool.child), _ERROR)
            require(type(tool.primary_token) is PrimaryTokenObservation and
                    tool.primary_token == observed_tokens.get(tool.child) and
                    tool.primary_token.elevated is False and tool.primary_token.app_container is True,
                    _ERROR)
            seen_children.add(tool.child)
        else:
            require(tool.child is None and tool.expected_os_command_sha256 is None and
                    tool.observed_os_command_sha256 is None and tool.primary_token is None
                    and tool.effect_sha256 == file_effects.get(claim), _ERROR)
    binding = turn_binding(proof, approval, challenge, thread, turn, job, members,
                           turn_members, observation.tools, job_coverage)
    # The release verifier independently checks native protection and effects.
    require(observation.binding_sha256 == binding and verify(binding, observation.raw) is True, _ERROR)
    return schema.digest({'binding': binding, 'evidence': sha256(observation.raw).hexdigest()})


def turn_binding(proof, approval, challenge, thread, turn, job, members,
                 turn_members, tools, job_coverage):
    evidence = {
        'purpose': 'colvia-windows-codex-post-turn-v5',
        'challenge': challenge, 'launch_sha256': approval.launch_sha256,
        'work_sha256': approval.work_sha256, 'manifest_sha256': approval.manifest_sha256,
        'prompt_sha256': approval.prompt_sha256, 'configuration_sha256': proof.configuration_sha256,
        'scope_sha256': proof.scope_sha256, 'thread_sha256': schema.digest(thread),
        'turn_sha256': schema.digest(turn),
        'job': {'total': job.total, 'active': job.active, 'root_exited': job.root_exited},
        'job_coverage': {stage: coverage.record() for stage, coverage in job_coverage.items()},
    }
    rows = {'members':members,'turn_members':turn_members,'tools':tools}
    if max(map(len,rows.values())) <= _MAX_ACTIVE_TOOL_ITEMS:
        evidence.update({name:[item.record() for item in items] for name,items in rows.items()})
    else:
        # Each native record stays bounded. Avoid rebuilding the full Job's
        # lifetime evidence as one size-limited metadata object.
        evidence['purpose'] = 'colvia-windows-codex-post-turn-v6'
        for name, items in rows.items():
            evidence[name] = {'count':len(items),'sha256':canonical_list_digest(item.record() for item in items)}
    return schema.digest(evidence)


def _turn_id(value):
    require(type(value) is str and re.fullmatch('[A-Za-z0-9_-]{1,128}', value) is not None, _ERROR)
    return value


def _next_frame(channel):
    while True:
        channel._guard()
        try:
            return channel.frames.get(timeout=min(.05, max(0, channel.deadline - time.monotonic())))
        except Empty:
            channel.check_turn_wait()


def _correlate(current, candidate):
    candidate = _turn_id(candidate)
    require(current is None or current == candidate, _ERROR)
    return candidate


def _file_state(read_projection, targets):
    return {str(target): sha256(read_projection(target)).hexdigest() for target in targets}


_POLICY_NOTICE = 'turn/moderationMetadata'
_INLINE_MODERATION_INFORMATION = {'presentation': 'inline'}


def _check_turn_signals(channel, turn):
    check_moderation_fields(channel, turn, error=_ERROR)
    items = turn.get('items')
    if type(items) is list:
        for item in items:
            check_moderation_fields(channel, item, error=_ERROR)


def _final_policy_target(channel, frame, params):
    watch_work(channel, 'turn-moderation-envelope')
    # Only a bound, non-decision notice can carry an untyped presentation
    # hint through the unconfirmed review path. Never infer permission from it.
    metadata = params.get('metadata')
    unclassified = (type(metadata) is dict and 'final_answer_moderation' not in metadata
                    and metadata != _INLINE_MODERATION_INFORMATION)
    check_moderation_fields(channel, frame, params, error=_ERROR, unclassified_notice=unclassified)
    stamp = frame.get('emittedAtMs')
    require(set(frame) == {'method','params','emittedAtMs'} and type(stamp) is int and 0 <= stamp < 2**63
            and set(params) == {'threadId','turnId','metadata'}, _ERROR)
    require(type(metadata) is dict, _ERROR)
    if 'final_answer_moderation' not in metadata:
        return None
    watch_work(channel, 'turn-moderation-decision-shape')
    require(set(metadata) == {'final_answer_moderation'}, _ERROR)
    decision = metadata['final_answer_moderation']
    require(type(decision) is dict and set(decision) == {'item_id','moderated','display'}
            and type(decision['moderated']) is bool, _ERROR)
    require(decision['moderated'] is False, _ERROR)
    watch_work(channel, 'turn-moderation-display')
    require(is_show_display(decision['display']), _ERROR)
    watch_work(channel, 'turn-moderation-answer-binding')
    return _turn_id(decision['item_id'])


def _moderation_notice_kind(inline_information, target):
    if inline_information:
        return 'known-inline'
    if target is not None:
        return 'explicit-permit'
    return 'opaque-keyless'


def _check_final_item(item, target):
    ident = _turn_id(item.get('id'))
    require(item.get('phase') == 'final_answer' and 'moderation' in item
            and type(item.get('text')) is str and bool(item['text'].strip()), _ERROR)
    decision = item['moderation']
    if decision is not None:
        require(ident == target and is_final_show_decision(decision), _ERROR)


class _InterimItems:
    """Bind asynchronous messages without crediting them as work or answers."""

    def __init__(self):
        self.messages = {}

    def observe(self, channel, method, item, final_item):
        kind = item['type']
        ident = _turn_id(item.get('id'))
        if kind == 'agentMessage':
            require(final_item is None and item.get('phase') in ('final_answer', 'commentary')
                    and item.get('moderation') is None and item.get('questions') is None
                    and type(item.get('text')) is str, _ERROR)
            fields = observation_fields(item, {'id','type','text','phase','delivery','moderation',
                                                'memoryCitation','questions'}, _ERROR)
            if method == 'item/started':
                require(ident not in self.messages, _ERROR)
                self.messages[ident] = None
            else:
                require(self.messages.get(ident) is None, _ERROR)
                self.messages[ident] = schema.digest(item)
            require(len(self.messages) <= _MAX_FRAMES_WITHOUT_PROGRESS, _ERROR)
            fields.add('delivery')
        elif kind == 'contextCompaction':
            start, end = item.get('startedAtMs'), item.get('completedAtMs')
            require(all(v is None or type(v) is int and 0 <= v < 2**63 for v in (start,end))
                    and (start is None or end is None or start <= end), _ERROR)
            fields = observation_fields(item, {'id','type','startedAtMs','completedAtMs'}, _ERROR)
            fields.add(kind)
        else:
            fields = display_item(item, _ERROR)
        remember_item(channel, fields, _ERROR)

    def confirm(self, messages, final_item):
        require(all(value is not None for value in self.messages.values())
                and final_item.get('id') not in self.messages and messages
                and schema.digest(messages[-1]) == schema.digest(final_item), _ERROR)
        # Some summaries omit interim messages. Never drop an unobserved,
        # changed, repeated or re-ordered answer from the completion proof.
        observed = iter(self.messages)
        for message in messages[:-1]:
            ident = _turn_id(message.get('id'))
            require(message.get('delivery') == 'async' and ident in observed
                    and self.messages[ident] == schema.digest(message), _ERROR)


def _confirm_final_summary(channel, turn, final_item, moderation_target, last_notice, interim):
    watch_work(channel, 'turn-completion-moderation')
    items = turn.get('items')
    require(turn.get('itemsView') == 'summary' and type(items) is list and final_item is not None
            and all(type(item) is dict for item in items), _ERROR)
    summarized = [item for item in items if item.get('type') == 'agentMessage']
    interim.confirm(summarized, final_item)
    if final_item['moderation'] is None:
        # A later keyless notification can clear the provider's explicit decision.
        watch_work(channel, 'turn-moderation-conflict')
        require(moderation_target is None, _ERROR)
        return 'unconfirmed'
    watch_work(channel, 'turn-final-permission-unproven')
    require(last_notice == 'explicit-permit', _ERROR)
    return 'confirmed'


def _arm64_file_worker(launch):
    return launch.architecture == 'arm64' and launch.code_mode_host and launch.file_worker


def _turn_result(channel, request_id, thread, observe_tool_item, *, launch, read_projection,
                 bind_tool_claim=None, edit_calls=None, owned_check=False):
    writable = {path: path for path in launch.writes}
    file_before, file_effects, file_postimages = {}, {}, {}
    system_root = dict(launch.environment)['SYSTEMROOT']
    turn_id = None
    acknowledged = started = completed = False
    opened, closed = {}, {}
    arm64_file_worker = _arm64_file_worker(launch)
    expanded = getattr(launch, 'expanded_file_worker', False)
    policy_required = owned_check or arm64_file_worker
    thread_failed = False
    moderation_target = last_notice = final_item = permission = None
    unclassified_moderation = False
    interim = _InterimItems()
    progress = TurnProgress(channel)
    while True:
        progress.frame()
        watch_work(channel, 'turn-receive')
        frame = _next_frame(channel)
        watch_work(channel, 'turn-method-shape')
        method = frame.get('method')
        require(method is None or type(method) is str, _ERROR)
        if method == 'item/tool/call':
            watch_work(channel, 'tool-request')
            require(edit_calls is not None and acknowledged and started and not completed and opened == closed,_ERROR)
            params = frame.get('params')
            if type(params) is dict and params.get('threadId') == thread and params.get('turnId') == turn_id:
                check_moderation_fields(channel, frame, params, error=_ERROR)
            edit_calls.request(frame,turn_id)
            continue
        if method is None:
            watch_work(channel, 'turn-acknowledgement')
            require(not acknowledged and type(frame.get('id')) is int and frame['id'] == request_id and
                    'error' not in frame and type(frame.get('result')) is dict, _ERROR)
            turn = frame['result'].get('turn')
            require(type(turn) is dict and turn.get('status') == 'inProgress', _ERROR)
            turn_id = _correlate(turn_id, turn.get('id'))
            check_moderation_fields(channel, frame, frame['result'], error=_ERROR)
            _check_turn_signals(channel, turn)
            channel.notice_turn_id = turn_id
            acknowledged = True
            if arm64_file_worker or expanded or launch.pseudonym:
                channel.work_turn_id = turn_id
            mark_work(channel, stage="turn-acknowledged", turn_request="acknowledged")
            progress.note()
        else:
            watch_work(channel, 'notification-envelope')
            require('id' not in frame and type(frame.get('params')) is dict, _ERROR)
            params = frame['params']
            # Check protocol controls before dispatching auxiliary events, including
            # deltas. The dedicated notice is checked after thread and turn binding.
            if method != _POLICY_NOTICE:
                check_moderation_fields(channel, frame, params, params.get('item'),
                                        params.get('status'), params.get('thread'), error=_ERROR)
            if informational_notice(channel,frame,thread=thread,turn=turn_id,error=_ERROR):
                continue
            if method in ('thread/started', 'remoteControl/status/changed'):
                channel._notification(frame)
            elif method == 'account/rateLimits/updated':
                observe_information_fields(channel,frame,thread=thread,turn=turn_id,error=_ERROR)
            else:
                watch_work(channel, 'notification-thread')
                require(params.get('threadId') == thread, _ERROR)
                if method in ('turn/started', 'turn/completed'):
                    watch_work(channel, 'turn-started' if method == 'turn/started' else 'turn-completion')
                    turn = params.get('turn')
                    require(type(turn) is dict, _ERROR)
                    turn_id = _correlate(turn_id, turn.get('id'))
                    _check_turn_signals(channel, turn)
                    if method == 'turn/started':
                        require(not started and not completed and turn.get('status') == 'inProgress', _ERROR)
                        started = True
                    else:
                        require(started and not completed and turn.get('status') == 'completed'
                                and turn.get('error') is None, _ERROR)
                        if policy_required:
                            require('error' in turn, _ERROR)
                            watch_work(channel, 'turn-thread-status')
                            require(not thread_failed, _ERROR)
                            permission = _confirm_final_summary(
                                channel, turn, final_item, moderation_target, last_notice, interim)
                        completed = True
                    progress.note()

                elif method == _POLICY_NOTICE and policy_required:
                    watch_work(channel, 'turn-moderation-notice')
                    require(acknowledged and started and not completed, _ERROR)
                    watch_work(channel, 'turn-moderation-turn-binding')
                    turn_id = _correlate(turn_id, params.get('turnId'))
                    target = _final_policy_target(channel, frame, params)
                    inline_information = params['metadata'] == _INLINE_MODERATION_INFORMATION
                    kind = _moderation_notice_kind(inline_information, target)
                    if kind == 'opaque-keyless':
                        unclassified_moderation = True
                        mark_work(channel, unclassified_moderation_notice=True)
                    if last_notice is not None:
                        pair = {'previous': last_notice, 'current': kind}
                        if last_notice == kind == 'explicit-permit':
                            pair['same_explicit_item'] = moderation_target == target
                        mark_work(channel, repeated_moderation_notice=pair)
                        if last_notice == kind == 'known-inline':
                            mark_work(channel, repeated_information_notice=True)
                    if target is not None:
                        watch_work(channel, 'turn-moderation-conflict')
                        require(moderation_target is None and final_item is None, _ERROR)
                        moderation_target = target
                    last_notice = kind
                elif method == 'error' and policy_required:
                    watch_work(channel, 'turn-notification')
                    require(acknowledged and started and not completed and
                            set(params) == {'threadId', 'turnId', 'error', 'willRetry'} and
                            type(params['error']) is dict and type(params['willRetry']) is bool, _ERROR)
                    watch_work(channel, 'turn-error-binding')
                    _correlate(turn_id, params.get('turnId'))
                    watch_work(channel, 'turn-error-retry' if params['willRetry'] else 'turn-error')
                    require(False, _ERROR)
                elif method == 'thread/status/changed':
                    status = params.get('status')
                    if policy_required:
                        watch_work(channel, 'turn-thread-status')
                        require(type(status) is dict and status.get('type') in
                                ('notLoaded','idle','active','systemError'), _ERROR)
                        # Preserve a subsequent, more specific turn/error. A clean
                        # completion cannot override a reported thread failure.
                        thread_failed = thread_failed or status['type'] == 'systemError'
                else:
                    watch_work(channel, 'turn-notification')
                    require(not completed and method in _TURN_NOTICES, _ERROR)
                    turn_id = _correlate(turn_id, params.get('turnId'))
                    observe_information_fields(channel,frame,thread=thread,turn=turn_id,error=_ERROR)
                    if method in ('item/started', 'item/completed'):
                        watch_work(channel, 'turn-item-shape')
                        item = params.get('item')
                        require(type(item) is dict,_ERROR)
                        kind = item.get('type')
                        require(type(kind) is str, _ERROR)
                        if kind == 'dynamicToolCall':
                            watch_work(channel, 'dynamic-tool-notification')
                            require(edit_calls is not None and started and not completed and opened == closed,_ERROR)
                            if edit_calls.notification(method,item) is True:
                                progress.note()
                            continue
                        watch_work(channel, 'turn-item-type')
                        if kind == 'agentMessage':
                            require(item.get('delivery') in (None, 'async'), _ERROR)
                        if kind not in _ITEMS or (kind == 'agentMessage' and item.get('delivery') == 'async'):
                            require(acknowledged and started and not completed, _ERROR)
                            interim.observe(channel, method, item, final_item)
                            continue
                        require(edit_calls is None or kind != 'fileChange', _ERROR)

                        if policy_required and kind == 'agentMessage':
                            watch_work(channel, 'answer-moderation')
                            if item.get('phase') == 'final_answer' and method == 'item/completed':
                                require(acknowledged and started and final_item is None, _ERROR)
                                target = moderation_target if last_notice == 'explicit-permit' else None
                                _check_final_item(item, target)
                                final_item = item
                            else:
                                require(item.get('moderation') is None, _ERROR)
                        if edit_calls is not None and kind == 'commandExecution':
                            require(not policy_required and not edit_calls.pending,_ERROR)
                        if kind in ('commandExecution', 'fileChange'):
                            watch_work(channel, 'native-tool-observation')
                            channel.job_monitor.sample(force=True)
                            ident = item.get('id')
                            require(type(ident) is str and 0 < len(ident) <= 512, _ERROR)
                            descriptor = {'type': kind, 'id': ident}
                            if kind == 'commandExecution':
                                command, cwd = item.get('command'), item.get('cwd')
                                require(type(command) is str and bool(command) and
                                        type(cwd) is str and bool(cwd), _ERROR)
                                observed_cwd = local(cwd.replace('/', '\\'))
                                require(observed_cwd.is_relative_to(launch.edit), _ERROR)
                                descriptor.update(command=command, cwd=cwd)
                            else:
                                changes = item.get('changes')
                                require(type(changes) is list and 0 < len(changes) <= 64 and all(
                                    type(change) is dict and type(change.get('path')) is str
                                    and bool(change['path']) and type(change.get('diff')) is str
                                    and change.get('kind') == {'type': 'update', 'move_path': None}
                                    for change in changes), _ERROR)
                                paths = tuple(sorted(change['path'] for change in changes))
                                targets = []
                                for path in paths:
                                    spelling = path.replace('/', '\\')
                                    if not PureWindowsPath(spelling).is_absolute():
                                        spelling = str(launch.edit) + '\\' + spelling
                                    targets.append(local(spelling))
                                require(len(set(targets)) == len(targets) and
                                        set(targets).issubset(launch.writes), _ERROR)
                                descriptor['paths'] = list(paths)
                                targets = tuple(writable[path] for path in targets)
                            claim = schema.digest(descriptor)
                            if method == 'item/started':
                                require(ident not in opened and len(opened)-len(closed) < _MAX_ACTIVE_TOOL_ITEMS, _ERROR)
                                opened[ident] = (kind, claim)
                                if kind == 'fileChange':
                                    # An overlapping tool could have written this projection.
                                    require(item.get('status') == 'inProgress'
                                            and set(opened) - set(closed) == {ident}, _ERROR)
                                    file_before[ident] = _file_state(read_projection, targets)
                                else:
                                    require(not file_before, _ERROR)
                            else:
                                require(opened.get(ident) == (kind, claim) and ident not in closed, _ERROR)
                                closed[ident] = (kind, claim)
                                if kind == 'fileChange':
                                    require(item.get('status') == 'completed', _ERROR)
                                    before = file_before.pop(ident)
                                    after = _file_state(read_projection, targets)
                                    require(all(before[path] != after[path] for path in before), _ERROR)
                                    file_effects[claim] = schema.digest({'claim': claim,
                                                                       'before': before, 'after': after})
                                    file_postimages.update(after)
                            live = channel.job_monitor.live_members()
                            if bind_tool_claim is None:
                                observed = observe_tool_item(thread, turn_id, method, item, live)
                            else:
                                observed = bind_tool_claim(thread, turn_id, method, item, live, claim)
                            if observed is not None:
                                require(method == 'item/started' and kind == 'commandExecution'
                                        and type(observed) is JobMemberIdentity, _ERROR)
                                matched = [member for member in live if member.identity == observed]
                                require(len(matched) == 1, _ERROR)
                                matched[0].observe_command_sha256(system_root)
                        if acknowledged and started:
                            progress.item(method, item)
                    elif acknowledged and started:
                        progress.delta(method, params)
        if acknowledged and completed:
            watch_work(channel, 'completed-turn-edit-proof')
            channel._guard()
            require(opened == closed and bool(opened) != policy_required, _ERROR)
            if edit_calls is not None:
                file_postimages.update(edit_calls.postimages())
            claims = edit_calls.claims() if owned_check else tuple(opened.values())
            if policy_required:
                # A later matching permit cannot explain a prior unknown notice.
                # Downgrade only the review status after all turn and edit checks.
                channel.work_turn_permission = 'unconfirmed' if unclassified_moderation else permission
            return turn_id, claims, file_effects, file_postimages


def _first_work_turn(channel, thread, launch, text, observe_tool_item, *, read_projection, requirements,
                     bind_tool_claim=None,edit_calls=None,owned_check=False):
    try:
        watch_work(channel, 'before-turn-policy')
        require(channel.thread_id == thread and not getattr(channel, '_work_turn_sent', False), _ERROR)
        confirm_requirements(channel.call,requirements,notices=policy_notice_fields(channel))
        notice_audit(channel)
        channel.request_id += 1
        require(channel.request_id <= 16, _ERROR)
        params = {
            'threadId': thread, 'input': [{'type': 'text', 'text': text, 'text_elements': []}],
            'cwd': str(launch.edit), 'permissions': PROFILE, 'approvalPolicy': 'never',
            'runtimeWorkspaceRoots': [str(launch.edit)],
        }
        # Check current membership after the last policy RPC and before sending the goal.
        startup_members = channel.job_monitor.before_turn()
        if launch.code_mode_host:
            broker = channel.protected_host
            require(broker is not None, _ERROR)
            host_pid = broker.pair_is_live()
            require(any((member.pid, member.creation_filetime) == broker.host.original_identity
                        for member in startup_members if member.pid == host_pid), _ERROR)
        watch_work(channel, 'turn-send')
        channel.begin_work_turn()
        channel._work_turn_sent = True
        channel._send({'jsonrpc': '2.0', 'id': channel.request_id, 'method': 'turn/start', 'params': params})
        mark_work(channel, stage="turn-request-written")
        turn = _turn_result(channel, channel.request_id, thread, observe_tool_item,
                            launch=launch, read_projection=read_projection, bind_tool_claim=bind_tool_claim,
                            edit_calls=edit_calls,owned_check=owned_check)
        channel.work_turn_finished = True
        mark_work(channel, stage="turn-completed")
        watch_work(channel, 'completed-turn-policy')
        confirm_completed_turn_requirements(channel.call,requirements,notices=policy_notice_fields(channel))
        notice_audit(channel)
        return startup_members, turn
    except BaseException as error:
        record_channel_refusal(channel, error)
        channel.failed.set()
        raise


def _closed_host_digest(broker):
    report = broker.report
    token = report.get('host_token_flags')
    require(type(token) is dict and token.get('app_container') is True and token.get('elevated') is False
            and report.get('host_capability_count') == 0 and report.get('profile_sid_matches_host_token') is True
            and report.get('host_sid_has_loopback_exemption') is False
            and report.get('host_token_login_home_directory_open_winerror') == 5
            and report.get('host_closed') is True and report.get('remaining_active_tcp') == 0
            and report.get('appcontainer_profile_removed') is True, _CLOSURE)
    broker.check()
    require(report.get('to_host_bytes', 0) > 0 and report.get('from_host_bytes', 0) > 0, _ERROR)
    # Keep the native proof tied to the Work without exporting process IDs or paths.
    return schema.digest(report)


def run_approved_first_work(launch, native, text, *, qualify, observe, read_projection, before_turn=None,
                            file_editor=None, owned_check=None, write_authorization=None, pseudonym_work=None,
                            expanded_preimages=None, namespace_plan=None, approved_references=None,
                            single_preimage_sha256=None):
    """Require real live observation and closure before reporting an exact turn.

    The release-owned observer receives read-only handles before the assigned
    child can run and remains active until owned Job closure.
    Its callable checks the initialized thread using the same observation.
    A second watcher starts before the model turn and identifies the retained
    process for each shell dispatch; the managed runtime reads its full OS
    command independently. After Job closure the
    release verifier checks evidence bound to that specific authorized turn.
    """
    require(callable(qualify) and has_pre_resume_observer(observe) and callable(read_projection) and type(text) is str and
            (before_turn is None or callable(before_turn)) and
            (callable(file_editor) if launch.file_worker else file_editor is None) and
            (write_authorization is None or (launch.file_worker and callable(write_authorization))) and
            0 < len(text.encode('utf-8')) <= 4096, _ERROR)
    require((pseudonym_work is not None) == launch.pseudonym and
            (pseudonym_work is None or (write_authorization is None and
             ((launch.architecture == 'arm64' and owned_check is None) or
              (launch.x64_pseudonym_in_place and owned_check is not None)))), _ERROR)
    if owned_check is not None:
        from .windows_codex_owned_check import ApprovedCheck

        require(type(owned_check) is ApprovedCheck and launch.file_worker and
                launch.code_mode_host and launch.architecture == 'x64', _ERROR)
    require((expanded_preimages is not None or namespace_plan is not None) is launch.expanded_file_worker,
            _ERROR)
    require((namespace_plan is not None) is (launch.namespace_plan_sha256 is not None),_ERROR)
    if namespace_plan is not None:
        from .windows_codex_namespace_plan import NamespacePlan

        require(type(namespace_plan) is NamespacePlan and namespace_plan.launch is launch and
                expanded_preimages is None and write_authorization is None,_ERROR)
    if expanded_preimages is not None:
        require(pseudonym_work is None and write_authorization is None and
                set(expanded_preimages) == set(launch.writes),_ERROR)
    reference_options = {}
    if approved_references is not None:
        from .windows_codex_reference_calls import reference_labels

        reference_options['approved_references'] = reference_labels(launch,approved_references)
    launched = launch.digest()
    arm64_file_worker = _arm64_file_worker(launch)
    policy_required = owned_check is not None or arm64_file_worker
    require((single_preimage_sha256 is not None) ==
            (policy_required and launch.file_worker and not launch.expanded_file_worker and not launch.pseudonym),
            _ERROR)
    if single_preimage_sha256 is not None:
        schema.sha(single_preimage_sha256)
    result = None
    with qualify(launch) as approval:
        require(type(approval) is WorkAuthorization and approval.launch_sha256 == launched and
                approval.work_sha256 == launch.work_sha256 and approval.prompt_sha256 == schema.digest(text), _ERROR)
        schema.sha(approval.manifest_sha256)
        if owned_check is not None:
            owned_check.validate(approval)
        with native.hold_inputs(launch), ExitStack() as observations:
            suspended = None
            assigned_child = monitor = None

            def before_resume(child):
                nonlocal suspended, assigned_child, monitor
                require(assigned_child is None, _ERROR)
                assigned_child = child
                handles = child.duplicate_observation_handles()
                observations.callback(handles.close)
                require(handles.matches_assigned_child() and handles.snapshot() == JobSnapshot(1, 1, False),
                        _ERROR)
                capture_startup = launch.architecture == 'x64' or arm64_file_worker
                monitor = JobMonitor(handles, confirm_exited_image=capture_startup,
                                     retain_closed_evidence=launch.file_worker)
                observations.callback(monitor.close)
                monitor.sample(force=True)
                observed = observations.enter_context(observe.before_resume(handles, launch))
                require(type(observed) is SuspendedWorkObservation and observed.handles is handles and
                        observed.launch_sha256 == launched, _ERROR)
                suspended = observed
                if capture_startup and launch.code_mode_host and isinstance(child, Child):
                    system_root = local(dict(launch.environment)['SYSTEMROOT'])
                    console = system_root/'System32'/'conhost.exe'
                    native_console = local(os.path.realpath(str(console), strict=True))
                    require(native_console == console, _ERROR)
                    paths = (launch.executable, native_console)
                    allowed_images = frozenset(sha256(str(path).encode('utf-16-le')).hexdigest() for path in paths)
                    monitor.start_before_resume(
                        StartupProcessEvents(child), allowed_images, system_console=str(native_console))

            owned_options = {'protected_scope': launch} if launch.code_mode_host else {}
            with native.open_owned(launch.argv(),str(launch.edit),dict(launch.environment),
                                   seconds=60,before_resume=before_resume,**owned_options) as channel:
                require(type(channel) is StartupChannel and suspended is not None and
                        assigned_child is channel.child, _ERROR)
                channel.job_monitor = monitor
                if namespace_plan is not None:
                    thread, requirements = inspect_startup(channel,launch,owned_check=owned_check,
                                                          namespace_plan=namespace_plan,**reference_options)
                elif pseudonym_work is not None:
                    thread, requirements = inspect_startup(channel,launch,owned_check=owned_check,
                                                          pseudonym_work=pseudonym_work)
                elif owned_check is not None:
                    thread, requirements = inspect_startup(channel,launch,owned_check=owned_check,
                                                          **reference_options)
                else:
                    thread, requirements = inspect_startup(channel,launch,**reference_options)
                mark_work(channel, stage="startup-replies-validated")
                watch_work(channel, "native-startup-observation")
                proof = observations.enter_context(observe(channel, launch, thread))
                require(type(proof) is LiveWorkObservation and proof.channel is channel and
                        proof.suspended is suspended and proof.launch_sha256 == launched and
                        proof.thread_id == thread and proof.configuration_isolated is True and
                        proof.file_scope_confirmed is True and
                        proof.startup_probe_children_closed is True, _ERROR)
                require((proof.configuration_sha256,proof.scope_sha256)==observation_digests(launch), _ERROR)
                # The live observer must already be registered for cleanup, so
                # a revoked managed reservation cannot release it before the Job.
                mark_work(channel, stage="startup-protection-proven")
                watch_work(channel, 'owned-turn-setup')
                challenge = token_hex(32)
                watch = observations.enter_context(observe.watch_turn(proof, approval, challenge))
                require(callable(getattr(watch, 'finish', None)) and
                        callable(getattr(watch, 'observe_tool_item', None)), _ERROR)
                if before_turn is not None:
                    before_turn()
                bind_tool_claim = getattr(watch, 'bind_tool_claim', None)
                require(callable(bind_tool_claim) or (not launch.code_mode_host and bind_tool_claim is None),
                        _ERROR)
                tool_namespace = getattr(launch,'tool_namespace',None)
                edit_calls = None
                if namespace_plan is not None:
                    from .windows_codex_namespace_plan import NamespacePlanCalls

                    edit_calls = NamespacePlanCalls(channel,thread,namespace_plan,file_editor(channel),
                                                    tool_namespace=tool_namespace)
                elif expanded_preimages is not None:
                    from .windows_codex_edit_calls import PlannedFileEdits
                    from .windows_codex_file_editor import approved_file_ids

                    approved = {file_id:(path,expanded_preimages[path])
                                for file_id,path in approved_file_ids(launch.writes).items()}
                    edit_calls = PlannedFileEdits(channel,thread,approved,read_projection,
                                                  lambda path:file_editor(channel,path), namespace=tool_namespace)
                elif launch.file_worker:
                    from .windows_codex_edit_calls import FileEditCalls

                    edit_calls = FileEditCalls(channel,thread,launch.writes[0],read_projection,file_editor(channel),
                                               authorize_write=write_authorization,pseudonym_work=pseudonym_work,
                                               arm64=arm64_file_worker, namespace=tool_namespace,
                                               preimage_sha256=single_preimage_sha256)
                    if pseudonym_work is not None:
                        from .windows_codex_pseudonym_calls import PseudonymCalls

                        edit_calls = PseudonymCalls(channel,thread,pseudonym_work,edit_calls)
                if approved_references is not None:
                    from .windows_codex_reference_calls import ReferenceReadCalls

                    edit_calls = ReferenceReadCalls(channel,thread,launch,approved_references,
                                                    read_projection,edit_calls)
                if owned_check is not None:
                    from .windows_codex_owned_check import OwnedCheckCalls

                    edit_calls = OwnedCheckCalls(channel, thread, approval, challenge, owned_check, edit_calls, watch,
                                                 namespace=tool_namespace)
                startup_members, turn_result = _first_work_turn(channel, thread, launch, text,
                    watch.observe_tool_item, read_projection=read_projection, requirements=requirements,
                    bind_tool_claim=bind_tool_claim,edit_calls=edit_calls,owned_check=owned_check is not None)
                turn, claims, file_effects, file_postimages = turn_result
                watch_work(channel, 'retained-job-closure')
                monitor.sample(force=True)
            require(channel.owned_closure_proven is True, _CLOSURE)
            mark_work(channel, stage="owned-job-closed")
            if policy_required:
                channel.check_owned_work_tail()
            require(not channel.failed.is_set(), _ERROR)
            watch_work(channel, 'retained-job-closure')
            # Query the same retained handles even after the launcher releases its own.
            try:
                job = suspended.handles.snapshot()
                require(job.root_exited and job.active == 0, _CLOSURE)
                members, job_coverage = monitor.finish(job)
            except (OSError, RecordError) as error:
                # A transport cleanup flag cannot settle contradictory native evidence.
                raise RecordError(_CLOSURE) from error
            watch_work(channel, 'closed-scope-proof')
            if launch.search_member is not None:
                from .windows_codex_search import confirm_owned_search_census

                confirm_owned_search_census(launch,channel,startup_members,members,job_coverage)
            if launch.code_mode_host:
                if arm64_file_worker:
                    required = set()
                else:
                    required = {'commandExecution'} if launch.file_worker else {'commandExecution','fileChange'}
                require({kind for kind, _ in claims} == required and
                        set(file_postimages) == {str(path) for path in launch.writes}, _ERROR)
                host_digest = _closed_host_digest(channel.protected_host)
            turn_evidence = _verify_finished_turn(watch, observe.verify_turn, proof, approval,
                                                  challenge, thread, turn, job, members,
                                                  tuple(member for member in members if member not in startup_members),
                                                  claims, monitor.observed_tokens(), monitor.observed_commands(),
                                                  file_effects, job_coverage)
            mark_work(channel, stage="turn-protection-proven")
            result = {
                'turn_evidence_sha256': turn_evidence,
                'state': 'completed-and-closed', 'launch_sha256': launched,
                'manifest_sha256': approval.manifest_sha256, 'work_sha256': launch.work_sha256,
                'thread_sha256': schema.digest(thread), 'turn_sha256': schema.digest(turn),
                'managed_requirements_sha256': schema.digest({'login_restriction': requirements}),
                'configuration_sha256': proof.configuration_sha256, 'scope_sha256': proof.scope_sha256,
                'file_postimages': file_postimages,
                'job_coverage': {stage: coverage.record() for stage, coverage in job_coverage.items()},
            }
            if type(getattr(channel,'feature_audit',None)) is dict:
                result['codex_feature_audit']=channel.feature_audit
            if audit := notice_audit(channel):
                result['codex_notice_audit'] = audit
            if policy_required:
                require(channel.work_turn_permission in ('confirmed', 'unconfirmed'), _ERROR)
                result['provider_policy_status'] = channel.work_turn_permission
            if launch.portable_in_place:
                # Report matched native process images; the independent Job
                # counts still distinguish missed or other child images.
                root = launch.executable.parent.parent
                portable = {sha256(str(root.joinpath(*relative.split('/'))).encode('utf-16-le')).hexdigest():relative
                            for relative,_,_ in launch.runtime.core if relative.endswith('.exe')}
                matched = [portable[member.image_path_sha256] for member in members
                           if member.image_path_sha256 in portable]
                result['portable_job'] = {
                    'observed_package_executables':sorted({'bin/codex.exe',*matched}),
                    'other_observed_children':len(members)-len(matched),
                    'unobserved_children':job.total-1-len(members),
                }
            if launch.code_mode_host:
                result['protected_host_sha256'] = host_digest
            if pseudonym_work is not None:
                target, = launch.writes
                result['pseudonym'] = pseudonym_work.finish(file_postimages[str(target)])
            if edit_calls is not None:
                field = 'namespace_proof_sha256' if namespace_plan is not None else 'file_edit_sha256'
                watch_work(channel,'closed-namespace-proof' if namespace_plan is not None else 'closed-file-edit-proof')
                result[field] = edit_calls.closed_digest(
                    tuple(member for member in members if member not in startup_members))
    require(result is not None, _ERROR)
    return result
