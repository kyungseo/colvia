"""Disable extensions for each protected launch. Discovery never grants a capability."""
import json
import re

from ..codec import RecordError, require
from pathlib import Path

# Keep the known denials even if a provider version omits an installed entry.
_BASE = frozenset('cc-plugin-'+name+'@builtin' for name in (
    'agents-md', 'privacy', 'plugin-authoring', 'verbs'))
_BUILTIN = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}@builtin')
ERROR = 'scoped-git-claude-extension-inventory-unproven'
CATALOG = ('--safe-mode','--setting-sources','','plugin','list','--json')
LIMIT = 256 * 1024
_WINDOWS_CATALOG_PREFIX = 'scoped-git-windows-claude-catalog-'
WINDOWS_CATALOG_ERRORS = frozenset(_WINDOWS_CATALOG_PREFIX+kind for kind in
    ('exit','timeout','limit','json','shape','wrapped','id','duplicate','profile','unavailable'))


def disabled_plugins(additions=()):
    require(type(additions) is tuple and len(additions)<=128 and
            all(type(v) is str and _BUILTIN.fullmatch(v) for v in additions),ERROR)
    return dict.fromkeys(sorted(_BASE.union(additions)),False)


def _unique_fields(pairs):
    row = dict(pairs)
    require(len(row) == len(pairs), ERROR)
    return row


def catalog(result, *, init_before_goal=False):
    def check(condition, kind):
        require(condition, ERROR if init_before_goal else _WINDOWS_CATALOG_PREFIX+kind)

    check(type(result.code) is int and type(result.stdout) is bytes,'shape')
    check(len(result.stdout)<=LIMIT,'limit')
    # Only the Mac in-place path permits an absent catalog command. Windows
    # requires a valid list even when the SDK also checks the live inventory.
    # Never treat an exception, signal, partial response or bad image as an absent command.
    if init_before_goal and result.code in (1,2) and not result.stdout.strip():
        return ()
    check(result.code==0,'exit')
    try:
        rows=json.loads(result.stdout, object_pairs_hook=_unique_fields)
    except (ValueError,RecursionError):
        raise RecordError(ERROR if init_before_goal else _WINDOWS_CATALOG_PREFIX+'json') from None
    wrapped = type(rows) is dict
    if wrapped:
        check(init_before_goal,'wrapped')
        check(rows.keys()=={'plugins'} and rows['plugins'],'shape')
        rows=rows['plugins']
    check(type(rows) is list and len(rows)<=128,'shape')
    ids=set()
    for row in rows:
        check(type(row) is dict and type(row.get('id')) is str,'id')
        key=row['id']
        # Never take a path, enable flag, or any other setting from the provider.
        check(_BUILTIN.fullmatch(key) is not None,'id')
        # Preserve the Mac's existing unwrapped catalog compatibility.
        check(init_before_goal and not wrapped or key not in ids,'duplicate')
        ids.add(key)
    return tuple(sorted(ids))


def empty_extensions(event):
    return type(event) is dict and event.get('plugins')==[] and event.get('skills')==[]


def windows_feature_environment(env):
    """Use existing authentication and OS paths, suppress provider feature fetching."""
    return dict(env, DISABLE_AUTOUPDATER='1', CLAUDE_CODE_DISABLE_FEATURE_FLAGS='1',
                DISABLE_TELEMETRY='1', DISABLE_ERROR_REPORTING='1',
                CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1')


def windows_inventory(agent, scratch, *, cancelled=None, architecture=None):
    """Called under an image pin, in a fresh non-authenticated provider profile."""
    import os
    from .windows_process import run
    profile_error = _WINDOWS_CATALOG_PREFIX+'profile'
    require(bool(scratch),profile_error)
    profile = Path(scratch)/'claude-catalog'
    require(profile.is_absolute(),profile_error)
    try:
        profile.mkdir()
    except OSError:
        raise RecordError(profile_error) from None
    root=str(profile)
    env={k.upper():v for k,v in os.environ.items() if k.upper() in
         ('SYSTEMROOT','WINDIR','SYSTEMDRIVE','COMSPEC','PROGRAMDATA','PROGRAMFILES','PROGRAMFILES(X86)')}
    require(bool(env.get('SYSTEMROOT')),profile_error)
    env.update(PATH=os.path.join(env['SYSTEMROOT'],'System32'),HOME=root,USERPROFILE=root,
               LOCALAPPDATA=root,APPDATA=root,CLAUDE_CONFIG_DIR=root,TEMP=root,TMP=root,
               )
    env=windows_feature_environment(env)
    try:
        result = run([str(agent),*CATALOG],cwd=profile,env=env,seconds=10,
                     output_limit=LIMIT,cancelled=cancelled,architecture=architecture)
    except RecordError as exc:
        if exc.code in ('process-timeout','process-output-limit'):
            kind = 'timeout' if exc.code=='process-timeout' else 'limit'
            raise RecordError(_WINDOWS_CATALOG_PREFIX+kind) from None
        # An unproved process closure or cancellation must retain its original code.
        raise
    except OSError:
        raise RecordError(_WINDOWS_CATALOG_PREFIX+'unavailable') from None
    return catalog(result)
