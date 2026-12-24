"""Read the pinned Codex App Server's effective requirements before a Work goal."""
import re

from ..codec import RecordError, require


METHOD = 'configRequirements/read'
UNCONFIRMED = 'scoped-git-codex-managed-policy-unconfirmed'
_UNSUPPORTED = 'scoped-git-codex-managed-policy-unsupported'
_CHANGED = 'scoped-git-codex-managed-policy-changed'
_POST_TURN_UNCONFIRMED = 'scoped-git-codex-managed-policy-post-turn-unconfirmed'
_POST_TURN_CHANGED = 'scoped-git-codex-managed-policy-post-turn-changed'
MANAGED_POLICY_ISSUES = frozenset((
    UNCONFIRMED, _UNSUPPORTED, _CHANGED, _POST_TURN_UNCONFIRMED, _POST_TURN_CHANGED,
))

class ResponseCheckError(RecordError):
    def __init__(self, code, check):
        super().__init__(code)
        self.check = check


def require_response(condition, code, check):
    if not condition:
        raise ResponseCheckError(code, check)


# Only the effective login restriction may be set in the base record.
# Codex 0.175.0 reports a separate effective policy for using local Codex.
_REQUIREMENT_FIELDS = frozenset((
    'modelProvider', 'modelProviders', 'allowedLoginMethods', 'cliAuthCredentialsStore',
    'chatgptBaseUrl', 'additionalDeveloperInstructions', 'allowedApprovalPolicies',
    'allowedApprovalsReviewers', 'allowedSandboxModes', 'allowedWindowsSandboxImplementations',
    'allowedPermissionProfiles', 'defaultPermissions', 'allowedWebSearchModes',
    'allowManagedHooksOnly', 'allowBrowserAndComputerUse', 'allowAppshots', 'allowRemoteControl',
    'computerUse', 'browserUse', 'inAppBrowser', 'featureRequirements', 'hooks',
    'enforceResidency', 'network', 'application', 'autoReview', 'models', 'sqliteHome',
    'logDir', 'modelCatalogJson', 'checkForUpdateOnStartup', 'allowLoginShell', 'feedback', 'otel',
))


def _check_extras(values, known, notices):
    extras = values.keys() - known
    require(all(type(name) is str and re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', name)
                and values[name] is None for name in extras), UNCONFIRMED)
    if notices is not None:
        notices.update(sorted(extras)[:max(0, 32 - len(notices))])


def read_requirements(call, *, notices=None):
    """Return a comparable snapshot with no policy values or account identifiers."""
    try:
        reply = call(METHOD, {})
    except (RecordError, OSError):
        raise RecordError(UNCONFIRMED) from None

    require(type(reply) is dict and set(reply) >= {'requirements', 'supportsIndependentSpeedModes'}
            and reply['supportsIndependentSpeedModes'] is True, UNCONFIRMED)
    _check_extras(reply, {'requirements', 'supportsIndependentSpeedModes'}, notices)
    requirements = reply['requirements']
    if requirements is None:
        return None
    require(type(requirements) is dict and set(requirements) >= _REQUIREMENT_FIELDS, UNCONFIRMED)
    _check_extras(requirements, _REQUIREMENT_FIELDS | {'allowLocal'}, notices)
    # The App Server leaves enforcement of an explicit local-use denial to
    # clients. The older schema omits this field and permits local use.
    allow_local = requirements.get('allowLocal', True)
    require(type(allow_local) is bool, UNCONFIRMED)
    require(allow_local, _UNSUPPORTED)
    require(all(requirements[key] is None for key in _REQUIREMENT_FIELDS - {'allowedLoginMethods'}),
            _UNSUPPORTED)
    methods = requirements['allowedLoginMethods']
    require(type(methods) is list and all(type(method) is str for method in methods), UNCONFIRMED)
    require(methods == ['chatgpt'], _UNSUPPORTED)
    return methods[0]


def confirm_requirements(call, initial, *, notices=None):
    require(read_requirements(call, notices=notices) == initial, _CHANGED)


def confirm_completed_turn_requirements(call, initial, *, notices=None):
    """Detect persisted management drift before reporting a completed Work."""
    try:
        confirm_requirements(call, initial, notices=notices)
    except RecordError as error:
        code = _POST_TURN_UNCONFIRMED if error.code == UNCONFIRMED else _POST_TURN_CHANGED
        raise RecordError(code) from None
