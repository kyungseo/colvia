"""Claude management admission before starting a protected process.

Local path checks bound absence claims for the pinned image. A qualified
backend still has to establish effective policy and freshness through launch.
"""
from dataclasses import dataclass
import os
from pathlib import Path
import stat
from time import monotonic

from ..codec import RecordError, require
from .darwin_scoped_process import ProcessPolicy

_UNVERIFIED = 'scoped-git-claude-managed-unverified'
LOGIN_REQUIRED = 'scoped-git-mac-claude-login-required'
_SOURCES = ('file', 'mdm', 'server')
_STATES = ('absent', 'compatible', 'conflict', 'unverified')
MANAGED_POLICY_ISSUES = frozenset((_UNVERIFIED,LOGIN_REQUIRED)) | frozenset(
    'scoped-git-claude-managed-' + source + '-' + state
    for source in _SOURCES for state in ('conflict', 'unverified'))
_MANAGED_ROOT = Path('/Library')
_MDM_POLICY_NAME = 'com.anthropic.claudecode.plist'
_MAX_DROP_INS = 256


class ClaudeManagedPolicyRefused(RecordError):
    """The trusted admission gate refused before requesting a process."""

    def __init__(self, code):
        require(code in MANAGED_POLICY_ISSUES, _UNVERIFIED)
        super().__init__(code)


@dataclass(frozen=True)
class ClaudeManagedPolicy:
    """Current invocation's trusted effective-policy observation.

    compatible means observed management preserves this exact policy, not
    merely that a settings source exists or was readable. policy must be the
    identical ProcessPolicy supplied by the native port for this invocation.
    No raw policy values, credentials, or provider assertions belong here.
    """

    policy: ProcessPolicy
    file: str
    mdm: str
    server: str


def _policy_path_entry(path, *, directory=False):
    """Return presence after checking path components without following links."""
    try:
        for parent in reversed(path.parents):
            if not stat.S_ISDIR(parent.lstat().st_mode):
                return None
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return False
    except OSError:
        return None
    return True if (stat.S_ISDIR if directory else stat.S_ISREG)(mode) else None


def _policy_drop_ins(path):
    present = _policy_path_entry(path, directory=True)
    if present is not True:
        return present
    found = False
    try:
        with os.scandir(path) as entries:
            for index, entry in enumerate(entries):
                if index >= _MAX_DROP_INS:
                    return None
                if entry.name.startswith('.') or not entry.name.endswith('.json'):
                    continue
                if not entry.is_file(follow_symlinks=False):
                    return None
                found = True
    except OSError:
        return None
    return found


def _has_local_policy(entries):
    if None in entries:
        return None
    return any(entries)


def _local_policy_presence():
    """Probe pinned file and MDM sources without reading policy or credentials."""
    import pwd

    files = _MANAGED_ROOT / 'Application Support' / 'ClaudeCode'
    file_present = _has_local_policy((
        _policy_path_entry(files / 'managed-settings.json'),
        _policy_path_entry(files / 'managed-mcp.json'),
        _policy_drop_ins(files / 'managed-settings.d'),
    ))
    try:
        user = pwd.getpwuid(os.getuid()).pw_name
    except (KeyError, OSError):
        return file_present, None
    if (os.getuid() != os.geteuid() or not user or Path(user).name != user or user in ('.', '..')
            or any(ord(char) < 32 or ord(char) == 127 for char in user)):
        return file_present, None
    mdm = _MANAGED_ROOT / 'Managed Preferences'
    return file_present, _has_local_policy((
        _policy_path_entry(mdm / user / _MDM_POLICY_NAME),
        _policy_path_entry(mdm / _MDM_POLICY_NAME),
    ))


def admit_claude_management(backend, request, expected, deadline):
    try:
        _admit(backend, request, expected, deadline)
    except RecordError as error:
        raise ClaudeManagedPolicyRefused(error.code) from None


def _admit(backend, request, expected, deadline):
    from ..release_protected_tools import CLAUDE_STREAM_IMAGE_SHA256

    launch = getattr(request,'launch',None)
    in_place = getattr(launch,'in_place',False) is True
    eligible = (expected.image_sha256 == launch.in_place_image_sha256
                and getattr(backend,'in_place',False) is True) if in_place else (
                    expected.image_sha256 == CLAUDE_STREAM_IMAGE_SHA256)
    require(eligible
            and monotonic() < deadline, _UNVERIFIED)
    file_present, mdm_present = _local_policy_presence()
    require(file_present is not None, 'scoped-git-claude-managed-file-unverified')
    require(mdm_present is not None, 'scoped-git-claude-managed-mdm-unverified')
    try:
        read = getattr(backend, 'claude_managed_policy', None)
        require(callable(read), _UNVERIFIED)
        observed = read(request, expected, deadline)
    except Exception:
        raise RecordError(_UNVERIFIED) from None
    require(type(observed) is ClaudeManagedPolicy and observed.policy is expected, _UNVERIFIED)
    current_file, current_mdm = _local_policy_presence()
    require(monotonic() < deadline, _UNVERIFIED)
    require(current_file is file_present, 'scoped-git-claude-managed-file-unverified')
    require(current_mdm is mdm_present, 'scoped-git-claude-managed-mdm-unverified')
    local = {'file': file_present, 'mdm': mdm_present}
    for source in _SOURCES:
        state = getattr(observed, source)
        if source == 'server' and in_place and state == 'login-required':
            raise RecordError(LOGIN_REQUIRED)
        code = 'scoped-git-claude-managed-' + source + '-'
        require(type(state) is str and state in _STATES, code + 'unverified')
        require(state != 'conflict', code + 'conflict')
        require(state != 'unverified', code + 'unverified')
        if source in local:
            require(local[source] == (state == 'compatible'), code + 'unverified')
