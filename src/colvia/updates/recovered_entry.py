"""Offline ownership proof for the bridge restored after a native update.

A verified high-water slot is evidence only. Never launch or remove that slot.
The selected runtime remains the authority for every other installed file.
"""
from hashlib import sha256
import re

from ..codec import METADATA_LIMIT, RecordError, canonical_bytes, decode_canonical, require
from ..platforms.owned_install_files import checked_capture, present, saved_capture, saved_directory
from .installation import configuration
from .package import descriptor
from .native_entry import NativeEntryUpdate, LIMIT
from .recovered_reinstall import _manager_history
from .release_cleanup import _areas, _release_records
from .release_targets import _BRIDGE, _version, install_path

_ERROR = 'uninstall-owned-file-changed'


def _high(home, selected, selection):
    areas = _areas(home)
    activations = []
    completed, _ = _release_records(home, areas, activations=activations)
    high = selection['high_sequence']
    require(completed[selected.slot][0] == selection['selected'], _ERROR)
    matches = [(child, plan) for child, _, _, plan in activations
               if plan['download']['custom']['colvia']['sequence'] == high]
    require(len(matches) == 1, _ERROR)
    child, plan = matches[0]
    name = plan['operation']
    before, download, target = plan['before'], plan['download'], plan['target']
    require([key for key, (_, _, row) in completed.items()
             if row['custom']['colvia']['sequence'] >= high] == [name], _ERROR)
    require(set(plan) == {'version', 'operation', 'channel', 'before', 'target', 'download',
                          'unchanged', 'replacement'} and type(plan['version']) is int and
            plan['unchanged'] is False and plan['replacement'] is False and
            set(before) == set(selection) and type(before['version']) is int and before['version'] == 1 and
            before['selected'] == selection['selected'] and type(before['high_sequence']) is int and
            before['high_sequence'] == selected.sequence and target['slot'] != selected.slot, _ERROR)
    current = home.slots.verify(target)
    from ..manager_entry import update_configuration
    config = update_configuration(home)
    info = descriptor(download['custom'], channel=config['channel'], os_name=home.os_name,
                      architecture=home.architecture)
    require(current.sequence == high and _version(current.release) > _BRIDGE and
            current.release == info['release'] and plan['channel'] == config['channel'] and
            download['path'] == install_path(config['target'], current.release) and
            type(download['length']) is int and 0 < download['length'] < 2**31 and
            re.fullmatch('[0-9a-f]{64}', download['sha256']), _ERROR)
    recovery = _manager_history(home, selection, areas, completed, child, plan)
    for key, area in areas.items():
        require(not key.startswith(name + '-entry-') and key != name + '-notice-app' and
                not key.startswith(name + '-notice-app-'), _ERROR)
        if key != name + '-entry' and re.fullmatch(r'.+-entry(?:-[0-9a-f]{32})?', key):
            if home.files.exists(area/'completed.json'):
                require(decode_canonical(home.files.read(area/'completed.json'))['target'] != target, _ERROR)
    # The shared verifier established an exact repair receipt for this high value.
    repairs = [p for p in home.slots.root.iterdir()
               if p.name.startswith('repair-') and p.name.endswith('.json') and
               decode_canonical(home.files.read(p))['before']['high_sequence'] == high]
    require(len(repairs) == 1, _ERROR)
    # The recovered slot may have been installed directly or by the earlier
    # manager. Bind its full completion, including the original rollback floor.
    source = areas[selected.slot]
    if home.files.exists(source/'release.json'):
        origins = [item[0] for item in activations if item[3]['target'] == before['selected']]
        require(len(origins) == 1, _ERROR)
        first = origins[0]/'completed.json'
        predecessor = source/'release.json'
    else:
        require(before['recovery'] is None, _ERROR)
        first = source/'completed.json'
        predecessor = source/'prepared.json'
    require(home.files.read(first) == canonical_bytes(dict(version=1, selection=before)), _ERROR)
    records = [first, predecessor, areas[name]/'release.json',
               areas[name]/'download-intent.json', repairs[0],
               home.slots.root/'slots'/current.slot/'manifest.json']
    for completed_area in (child, recovery):
        records.extend(completed_area/leaf for leaf in ('intent.json', 'prepared.json', 'completed.json'))
    return current, plan, records


def _inventory(home, slot, config, body=None):
    directory = home.slots.root / 'slots' / slot.slot
    raw = home.files.read(directory/'manifest.json', METADATA_LIMIT)
    require(sha256(raw).hexdigest() == slot.manifest_sha256, _ERROR)
    rows = {row['path']: row for row in decode_canonical(raw)['inventory']}
    require(configuration(home.files, directory) == config and
            sha256(canonical_bytes(config)).hexdigest() == rows['installation.json']['sha256'], _ERROR)
    native = config['native_entry']
    if body is None:
        body = home.files.read(directory/native, LIMIT)
    require(rows[native]['mode'] == '100755' and len(body) == rows[native]['size'] and
            sha256(body).hexdigest() == rows[native]['sha256'], _ERROR)
    if home.os_name == 'windows':
        from ..platforms.windows_brand import NOTICE_ICON_MEMBER
        receiver = [rows['native/colvia-notice.exe'], rows.get(NOTICE_ICON_MEMBER)]
    else:
        receiver = [row for path, row in rows.items() if path.startswith('receiver/')]
    return body, receiver


def _entry_record(home, plan):
    target, operation = plan['target'], plan['operation']
    entries = NativeEntryUpdate(home, target, operation)
    files, area = home.files, entries.area
    files.private_directory(area)
    done = canonical_bytes(dict(version=1, target=target))
    require(files.read(area/'completed.json') == done, _ERROR)
    raw = files.read(area/'prepared.json', METADATA_LIMIT)
    # These preimages stay in the evidence area even after bin is retired.
    stage = area/'effects'/operation
    retained = [saved_directory(files, p, _ERROR) for p in (area, stage)]
    for i in range(len(entries.names())):
        require(not present(stage/f'{i:06d}.post'), _ERROR)
        retained.append(saved_capture(files, stage/f'{i:06d}.original'))
    return entries, raw, [sha256(raw).hexdigest(), retained]


def _native(home, plan, old, new, snapshots, changed):
    target, operation = plan['target'], plan['operation']
    entries, raw, proof = _entry_record(home, plan)
    files, area, names = home.files, entries.area, entries.names()
    require(changed == {'entry.json', *('bin/' + name for name in names)} and old != new, _ERROR)
    effects = decode_canonical(raw)['effects']
    before, after = entries.description(old), entries.description(new)
    require(raw == canonical_bytes(dict(version=1, target=target, before=before.decode(),
                                       after=after.decode(), effects=effects)) and
            set(effects) == {'application', 'authority', 'root', 'stage', 'ancestors', 'items'} and
            effects['application'] == operation and effects['ancestors'] == {} and
            len(effects['items']) == len(names), _ERROR)

    mode = '100644' if home.os_name == 'windows' else '100755'
    def row(name, body):
        return dict(path=name, kind='regular', mode=mode, size=len(body),
                    sha256=sha256(body).hexdigest())

    port = entries.port(home.root/'bin', area)
    with port.exclusion(create=False):
        for index, name in enumerate(names):
            item = effects['items'][index]
            expected = dict(path=name, pre=row(name, old), post=row(name, new), pre_native=item['pre_native'],
                            post_native=item['post_native'], post_name=f'{index:06d}.post',
                            evacuated_name=f'{index:06d}.original')
            require(canonical_bytes(item) == canonical_bytes(expected) and
                    item['pre_native'] is not None and item['post_native'] is not None and
                    item['pre_native'] != item['post_native'], _ERROR)
            observed = port.inspect_state(effects, index)
            require(observed['state'] == 'post' and observed['retained_original_modified'] is False, _ERROR)
        for path in changed:
            expected = after if path == 'entry.json' else new
            require(snapshots[path]['sha256'] == sha256(expected).hexdigest(), _ERROR)
            checked_capture(files, home.root/path, snapshots[path], _ERROR)
    return proof


def _receipt(home, plan, records, proof):
    evidence = {path.relative_to(home.root).as_posix():
                sha256(home.files.read(path, METADATA_LIMIT)).hexdigest() for path in records}
    return sha256(canonical_bytes([plan, evidence, proof])).hexdigest()


def entry_guard(home, selected, removal):
    """Validate the upper slot once, then watch the fixed evidence during moves."""
    try:
        _, plan, records = _high(home, selected, removal['selected'])
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError) as error:
        raise RecordError(_ERROR) from error

    def verify():
        try:
            _, _, proof = _entry_record(home, plan)
            require(_receipt(home, plan, records, proof) == removal['recovered_entry_sha256'], _ERROR)
        except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError) as error:
            raise RecordError(_ERROR) from error

    verify()
    return verify


def recovered_entry(home, selected, selection, config, native, changed, nodes, notice):
    """Only the two changed aliases and their exact descriptor can differ."""
    try:
        current, plan, records = _high(home, selected, selection)
        old, original = _inventory(home, selected, config, native)
        new, receiver = _inventory(home, current, config)
        require(original == receiver, _ERROR)
        if home.os_name == 'windows' and notice is not None:
            require(notice == original[0]['sha256'], _ERROR)
        snapshots = {node['path']: node['snapshot'] for node in nodes}
        proof = _native(home, plan, old, new, snapshots, changed)
        return _receipt(home, plan, records, proof)
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError) as error:
        raise RecordError(_ERROR) from error
