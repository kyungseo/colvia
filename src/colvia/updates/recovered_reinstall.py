"""Prove the exact high-water release after recovery and an app-only removal.

Recovery keeps the highest sequence, but its selected manifest is older. Only
a completed update followed by a completed recovery can bridge those records.
The caller still authenticates the new download with the current trust state.
"""
from hashlib import sha256

from ..codec import METADATA_LIMIT, RecordError, canonical_bytes, decode_canonical, require
from .package import descriptor
from .release_targets import install_path
from .reauthentication import forward_allowed, target_identity
from .release_cleanup import _areas, _journals, _release_records
from .slots import pointer

_CHANGED = 'uninstall-reinstall-target-changed'


def _completion(files, area, before, after, *, recovery):
    intent = dict(version=1, operation=area.name, target=after['selected'],
                  selection_sha256=sha256(canonical_bytes(before)).hexdigest(),
                  recovery=recovery, replacement=False)
    require(files.read(area/'intent.json') == canonical_bytes(intent) and
            files.read(area/'completed.json') == canonical_bytes(dict(version=1, selection=after)), _CHANGED)
    prepared = decode_canonical(files.read(area/'prepared.json', METADATA_LIMIT))
    require(type(prepared['version']) is int and prepared['version'] == 1 and
            type(prepared['states']) is list and type(prepared['backups']) is list and
            len(prepared['states']) == len(prepared['backups']) and
            all(backup['published'] is True and backup['root'] == state['root'] and
                backup['destination'] == str(area.parent.parent/'backups'/area.name/(state['project']+'.colvia-export'))
                for state, backup in zip(prepared['states'], prepared['backups'])), _CHANGED)


def _check_history(home, removed, download, candidate):
    from ..manager_entry import update_configuration

    config = update_configuration(home)
    info = descriptor(download['custom'], channel=config['channel'], os_name=home.os_name,
                      architecture=home.architecture)
    require(removed['recovery'] is None and download['path'] == install_path(config['target'], candidate.release) and
            info['sequence'] == candidate.sequence == removed['high_sequence'] and
            info['release'] == candidate.release and info['manifest_sha256'] == candidate.manifest_sha256,
            _CHANGED)

    areas = _areas(home)
    activations = []
    completed, _ = _release_records(home, areas, activations=activations)
    # Match the slot that replaced the exact selection we recovered to.
    updates = [(child, plan) for child, _, _, plan in activations
               if plan['replacement'] is False and plan['before']['selected'] == removed['selected']
               and plan['target']['manifest_sha256'] == candidate.manifest_sha256]
    require(len(updates) == 1, _CHANGED)
    child, plan = updates[0]
    name = plan['operation']
    before = plan['before']
    require(type(before['high_sequence']) is int and 0 < before['high_sequence'] < candidate.sequence and
            name != candidate.slot and plan['unchanged'] is False and 'uninstall' not in plan and
            plan['channel'] == config['channel'] and
            canonical_bytes(target_identity(plan['download'])) == canonical_bytes(target_identity(download)),
            _CHANGED)
    _manager_history(home, removed, areas, completed, child, plan)


def _manager_history(home, removed, areas, completed, child, plan):
    "Require both completed manager transitions and their exact binding."
    files = home.files
    name, before = plan['operation'], plan['before']
    area = areas[name]
    forward_allowed(home, name)
    intent = dict(version=1, before=before, channel=plan['channel'], target=plan['download']['path'])
    require(files.read(area/'download-intent.json') == canonical_bytes(intent), _CHANGED)
    higher = dict(version=1, selected=plan['target'], recovery=removed['selected'],
                  high_sequence=removed['high_sequence'])
    _completion(files, child, before, higher, recovery=False)

    repair = canonical_bytes(dict(version=1, before=higher, target=removed['selected']))
    require(files.read(home.slots.root/('repair-' + sha256(repair).hexdigest() + '.json')) == repair, _CHANGED)
    # A repair history file is written before activation. It is not proof of
    # completion. Require the manager's matching intent, backup and result.
    final = canonical_bytes(dict(version=1, selection=removed))
    recoveries = [op for op in areas.values() if files.exists(op/'intent.json') and
                  files.exists(op/'completed.json') and files.read(op/'completed.json') == final]
    require(len(recoveries) == 1, _CHANGED)
    _completion(files, recoveries[0], higher, removed, recovery=True)

    # The old files may be the reason for recovery. Authenticate the new
    # package against the completed update, without opening the damaged copy.
    # If cleanup was recorded, its receipts must still agree with that update.
    _, _, pending, _ = _journals(home, completed, operation_dirs=areas.values())
    require(not pending, 'release-cleanup-resume-required')
    return recoveries[0]


def require_recovered_download(home, removed, download, candidate):
    try:
        _check_history(home, removed, download, candidate)
    except RecordError:
        raise
    except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError) as error:
        raise RecordError(_CHANGED) from error


def check_pending(slots, removed, candidate, reinstall):
    """Recheck the authenticated request under the runtime lease, including resume."""
    from .uninstall import Uninstall

    transition, binding, plan = reinstall
    require(type(transition) is Uninstall and transition.home.slots is slots and
            plan.get('uninstall') == binding and plan['operation'] == candidate.slot and
            plan['target'] == pointer(candidate) and plan['before'] == removed and
            plan['replacement'] is True and plan['unchanged'] is False, _CHANGED)
    transition.verify_reinstall_download(binding, candidate.slot, plan['download'], candidate, before=removed)


def check_selected(home, plan, selection):
    """Do not confirm a partial selection just because its active pointer matches."""
    info = descriptor(plan['download']['custom'], channel=plan['channel'], os_name=home.os_name,
                      architecture=home.architecture)
    expected = dict(version=1, selected=plan['target'], recovery=None, high_sequence=info['sequence'])
    require(info['sequence'] >= plan['before']['high_sequence'] and
            info['manifest_sha256'] == plan['target']['manifest_sha256'] and
            canonical_bytes(selection) == canonical_bytes(expected), 'runtime-selection-changed')
