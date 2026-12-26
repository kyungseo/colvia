"""Review and dispose of completed release payloads without retiring their records."""

from contextlib import contextmanager
from hashlib import sha256
from pathlib import PurePosixPath
import re

from ..codec import METADATA_LIMIT, RecordError, canonical_bytes, decode_canonical, require
from ..platforms.owned_install_files import directory_pin, move, present, remove_empty
from ..storage.sqlite import _token
from .package import descriptor
from .uninstall import MARKER, OTHER_PENDING


_JOURNAL = re.compile(r'release-cleanup-([a-f0-9]{64})')
_RESUME_SUFFIX = re.compile(r'-resume-[a-f0-9]{32}$')
_RECEIVERS = ('native/colvia.exe', 'native/colvia-notice.exe')
_ERROR = 'release-cleanup-unverified'


def digest(raw):
    return sha256(raw).hexdigest()


def _read(files, path):
    raw = files.read(path, METADATA_LIMIT)
    return decode_canonical(raw), digest(raw)


def _pointer(value):
    require(type(value) is dict and set(value) == {'slot', 'manifest_sha256'}, _ERROR)
    _token(value['slot'])
    require(type(value['manifest_sha256']) is str and
            re.fullmatch('[a-f0-9]{64}', value['manifest_sha256']), _ERROR)
    return value


def _scope(selection):
    return {pointer['slot'] for key in ('selected', 'recovery')
            if (pointer := selection[key]) is not None}


def _release_records(home, areas, *, activations=None):
    """Find completed operations and retain every pointer named by a pending one."""
    completed, protected = {}, set()
    finished_children = {}
    for name, area in areas.items():
        if not present(area/'completed.json') or not present(area/'intent.json'):
            continue
        if name.endswith('-activate'):
            parent = name.removesuffix('-activate')
        elif m := _RESUME_SUFFIX.search(name):
            parent = name[:m.start()]
        else:
            continue
        finished_children.setdefault(parent, []).append((name, area))
    for name, area in areas.items():
        files = home.files
        release, first = area/'release.json', area/'prepared.json'
        if present(release):
            value, record_hash = _read(files, release)
            require(value['version'] == 1 and value['operation'] == name, _ERROR)
            target = _pointer(value['target'])
            if value['unchanged']:
                continue
            succeeded = False
            for child_name, child in finished_children.get(name, ()):
                done, _ = _read(files, child/'completed.json')
                intent, _ = _read(files, child/'intent.json')
                require(done['version'] == intent['version'] == 1 and
                        intent['operation'] == child_name and intent['target'] == target and
                        intent['selection_sha256'] == digest(canonical_bytes(value['before'])) and
                        done['selection']['selected'] == target, _ERROR)
                if activations is not None:
                    activations.append((child, intent, done, value))
                succeeded = True
            if not succeeded:
                protected.update({target['slot'], *_scope(value['before'])})
                continue
        elif present(first):
            value, record_hash = _read(files, first)
            if 'download' not in value:
                continue
            target = _pointer(value['target'])
            if not present(area/'completed.json'):
                protected.add(target['slot'])
                continue
            done, _ = _read(files, area/'completed.json')
            require(done['version'] == value['version'] == 1 and
                    done['selection']['selected'] == target, _ERROR)
        else:
            if present(area/'install-intent.json') or present(area/'download-intent.json'):
                protected.add(name)
            continue
        download = value['download']
        info = descriptor(download['custom'], channel=download['custom']['colvia']['channel'],
                          os_name=home.os_name, architecture=home.architecture)
        require(target['slot'] == name and target['manifest_sha256'] == info['manifest_sha256'], _ERROR)
        completed[name] = (target, record_hash, download)
    return completed, protected


def _areas(home):
    areas = {}
    for area in (home.root/'operations').iterdir():
        home.files.private_directory(area)
        if not _JOURNAL.fullmatch(area.name):
            areas[area.name] = area
    return areas


def _relative_path(value):
    from ..tree import logical_path
    require(logical_path(value) == value, _ERROR)
    path = PurePosixPath(value)
    require(str(path) == value, _ERROR)
    return path


def _slot_members(manifest, pointer):
    require(digest(canonical_bytes(manifest)) == pointer['manifest_sha256'], _ERROR)
    hashes = {'manifest.json': pointer['manifest_sha256']}
    directories = {'.'}
    for entry in manifest['inventory']:
        name = _relative_path(entry['path'])
        require(str(name) not in hashes, _ERROR)
        hashes[str(name)] = entry['sha256']
        directories.update(map(str, name.parents))
    require(not directories.intersection(hashes), _ERROR)
    return hashes, directories


def _fingerprint(files, path):
    from .purge_inventory import fingerprint
    return fingerprint(files, path)


def _tree(files, root, expected):
    nodes = {}
    remaining = [root]
    while remaining:
        path = remaining.pop()
        name = path.relative_to(root).as_posix()
        require(name in expected, _ERROR)
        item = _fingerprint(files, path)
        nodes[name] = item
        if item['kind'] == 'directory':
            remaining.extend(path.iterdir())
    return nodes


def _slot_plan(home, target, *, retired=None):
    root = home.slots.root/'slots'/target['slot'] if retired is None else retired
    manifest, _ = _read(home.files, root/'manifest.json')
    hashes, dirs = _slot_members(manifest, target)
    expected = hashes.keys() | dirs
    nodes = _tree(home.files, root, expected)
    require(set(nodes) == expected and
            all(nodes[name].get('sha256') == value for name, value in hashes.items()) and
            all(nodes[name]['kind'] == 'directory' for name in dirs), _ERROR)
    if retired is None:
        home.slots.verify(target)
    else:
        from .slots import verify_payload
        verify_payload(root, target["slot"], target["manifest_sha256"], files=home.files,
                       os_name=home.os_name, architecture=home.architecture)
    return {'manifest': manifest, 'nodes': nodes}


def _remap_nodes(row, source, destination):
    # Only nodes captured on the home device may use its volume UUID. Preserve
    # the inode and creation time for every subsequent live comparison.
    nodes = row['slot']['nodes'].values() if row['slot'] is not None else ()
    for node in (row['archive'], *nodes):
        if node is not None:
            identity = node['identity']
            require(type(identity) is list and len(identity) == 3 and
                    type(identity[0]) is type(source) and identity[0] == source and
                    all(type(v) is int and v > 0 for v in identity[1:]), _ERROR)
            identity[0] = destination


def _retired_matches(home, device, captured, saved):
    if captured == saved:
        return True
    # Cleanup moves use native identities. A retired slot has an independent
    # removal receipt bound to the verified home volume. Compare in that
    # namespace only if the capture belongs to the cleanup plan's device.
    if home.os_name != 'macos' or captured['identity'][0] != device:
        return False
    from ..platforms.owned_install_files import saved_directory
    volume = saved_directory(home.files, home.root, _ERROR)[0]
    return dict(captured, identity=[volume, *captured['identity'][1:]]) == saved


def _past_device(home, saved, current, rows):
    # st_dev is a mount identifier. Legacy completed plans carry no volume
    # UUID. Accept them as evidence of absence only, never for further I/O.
    require(home.os_name == 'macos' and type(saved) is list and len(saved) == 2 and
            all(type(v) is int and v > 0 for v in saved) and saved[1] == current[1], _ERROR)
    for row in rows:
        nodes = row['slot']['nodes'].values() if row['slot'] is not None else ()
        for node in (row['archive'], *nodes):
            if node is not None:
                identity = node['identity']
                require(type(identity) is list and len(identity) == 3 and
                        all(type(v) is int for v in identity) and identity[0] == saved[0], _ERROR)


def _record(home, area, completed, *, history=False, operation_dirs=None):
    files = home.files
    match = _JOURNAL.fullmatch(area.name)
    receipt = match.group(1)
    raw = files.read(area/'plan.json', METADATA_LIMIT)
    plan = decode_canonical(raw)
    require(digest(raw) == receipt and plan['version'] == 1 and
            type(plan['targets']) is list and plan['targets'], _ERROR)
    # Verify the original receipt before translating the decoded copy. Never
    # upgrade a legacy device number to a volume identity during recovery.
    saved = plan['home']
    pinned = home.os_name == 'macos' and type(saved) is list and len(saved) == 2 and type(saved[0]) is str
    if pinned:
        live = files.directory_identity(home.root)
        require(saved == directory_pin(files, home.root, live, _ERROR), 'release-cleanup-home-changed')
        for row in plan['targets']:
            _remap_nodes(row, saved[0], live[0])
        plan['home'] = live
    seen = set()
    retired = None
    for row in plan['targets']:
        operation = row['operation']
        require(operation in completed and operation not in seen, _ERROR)
        seen.add(operation)
        pointer, record_hash, download = completed[operation]
        require(row['release_sha256'] == record_hash and
                row['target'] == pointer and (row['archive'] or row['slot']), _ERROR)
        if row['archive'] is not None:
            require(type(download.get('staged')) is str and
                    row['archive']['kind'] == 'file' and row['archive_bytes'] == download['length'] and
                    row['archive']['sha256'] == download['sha256'], _ERROR)
        if row.get('retired') is not None:
            from .removal_history import retired_slots
            if retired is None:
                retired = retired_slots(home, operation_dirs)
            require(operation in retired and row['slot'] is not None, _ERROR)
            retirement, index, node = retired[operation]
            require(row['retired'] == [retirement.operation, index] and
                    node['slot'] == pointer and retirement.reinstall in completed and
                    _retired_matches(home, plan['home'][0], row['slot']['nodes']['.'], node['snapshot']), _ERROR)
        if row['slot'] is not None:
            hashes, dirs = _slot_members(row['slot']['manifest'], pointer)
            nodes = row['slot']['nodes']
            require(set(nodes) == hashes.keys() | dirs and
                    all(nodes[name].get('sha256') == value for name, value in hashes.items()) and
                    all(nodes[name]['kind'] == 'directory' for name in dirs), _ERROR)
    seal = canonical_bytes({'version': 1, 'receipt': receipt})
    deleting = present(area/'delete.json')
    done = present(area/'completed.json')
    for name, exists in (('delete.json', deleting), ('completed.json', done)):
        if exists:
            require(files.read(area/name) == seal, _ERROR)
    require(not done or deleting, _ERROR)
    current = files.directory_identity(home.root)
    if canonical_bytes(plan['home']) != canonical_bytes(current):
        require(done and not pinned, 'release-cleanup-home-changed')
        require(history, _ERROR)
        _past_device(home, plan['home'], current, plan['targets'])
        # This record cannot supply a receipt or a seal to the apply path.
        return None, plan, None, True, True
    return receipt, plan, seal, deleting, done


def _sources(home, plan):
    for row in plan['targets']:
        name = row['operation']
        if row['archive'] is not None:
            yield home.root/'operations'/name/'release.zip', {'.': row['archive']}
        if row['slot'] is not None:
            if row.get('retired') is not None:
                operation, index = row['retired']
                source = home.root/'operations'/operation/'retired'/str(index)
            else:
                source = home.slots.root/'slots'/row['target']['slot']
            yield source, row['slot']['nodes']



def _short_holding(home, work):
    if home.os_name != 'windows':
        return None
    from ..storage.windows import LOCAL_PATH_LIMIT, local_path

    if not any(len(str(held/name).encode('utf-16-le'))//2 > LOCAL_PATH_LIMIT
               for _, nodes, held in work for name in nodes):
        return None
    holding = home.root/'runtime'/'retire'
    for _, nodes, held in work:
        for name in nodes:
            local_path(holding/held.name/name)
    return holding


def _prepare_holding(files, holding, seal, names):
    if not present(holding):
        files.create_directory(holding)
    files.private_directory(holding)
    owner = holding/'owner.json'
    if not present(owner):
        require(not any(holding.iterdir()), _ERROR)
        files.create(owner, seal)
        files.sync_directory(holding)
    require(files.read(owner) == seal and
            {path.name for path in holding.iterdir()} <= {'owner.json', *names}, _ERROR)


def _finish_holding(files, holding, seal):
    owner = holding/'owner.json'
    require({path.name for path in holding.iterdir()} == {'owner.json'} and files.read(owner) == seal, _ERROR)
    owner.unlink()
    files.sync_directory(holding)
    remove_empty(files, holding, _fingerprint(files, holding))

def _journals(home, completed, *, operation_dirs=None):
    retired_archives, retired_slots, pending, records = set(), {}, [], []
    for area in (home.root/'operations').iterdir():
        if not _JOURNAL.fullmatch(area.name):
            continue
        home.files.private_directory(area)
        if not any(area.iterdir()):
            pending.append(_JOURNAL.fullmatch(area.name).group(1))
            continue
        receipt, plan, _, _, done = _record(home, area, completed, history=True, operation_dirs=operation_dirs)
        if not done:
            pending.append(receipt)
            continue
        names = {'plan.json', 'delete.json', 'completed.json'}
        require({path.name for path in area.iterdir()} == names and
                not any(present(source) for source, _ in _sources(home, plan)), _ERROR)
        records.extend(area/name for name in sorted(names))
        for row in plan['targets']:
            name = row['operation']
            if row['archive'] is not None:
                require(name not in retired_archives, _ERROR)
                retired_archives.add(name)
            if row['slot'] is not None:
                require(name not in retired_slots, _ERROR)
                retired_slots[name] = row['slot']['manifest']
    return retired_archives, retired_slots, pending, records


def require_finished_cleanup(home):
    for area in (home.root/'operations').iterdir():
        if match := _JOURNAL.fullmatch(area.name):
            complete = area/'completed.json'
            require(present(complete), 'release-cleanup-resume-required')
            require(home.files.read(complete) == canonical_bytes({'version': 1, 'receipt': match.group(1)}),
                    _ERROR)


def completed_release_version(home, manifest_sha256):
    """Identify the release that wrote the record, even after its slot retired."""
    completed, _ = _release_records(home, _areas(home))
    versions = {download['custom']['colvia']['release'] for target, _, download in completed.values()
                if target['manifest_sha256'] == manifest_sha256}
    require(len(versions) <= 1, _ERROR)
    return next(iter(versions), None)


def completed_release_manifest(home, manifest_sha256):
    return completed_release_version(home, manifest_sha256) is not None


def retirement_evidence(home, areas):
    """Use the private operation directories already checked by removal."""
    if not any(_JOURNAL.fullmatch(area.name) for area in (home.root/'operations').iterdir()):
        return set(), {}, set(), []
    verified = {a.name: a for a in areas if not _JOURNAL.fullmatch(a.name)}
    completed, pending_slots = _release_records(home, verified)
    archives, slots, pending, records = _journals(home, completed, operation_dirs=areas)
    _, selection = home.slots.selection()
    require(not pending, 'release-cleanup-resume-required')
    require(not slots.keys() & (_scope(selection) | pending_slots), _ERROR)
    receiver_hashes = {item['sha256'] for manifest in slots.values()
                       for item in manifest['inventory'] if item['path'] in _RECEIVERS}
    return archives, slots, receiver_hashes, records


def _retired_for_cleanup(home):
    if home.os_name != "windows":
        return {}
    from .removal_history import retired_slots
    return retired_slots(home)


class ReleaseCleanup:
    def __init__(self, home):
        self.home = home
        self.files = home.files

    @contextmanager
    def _locked(self):
        home, files = self.home, self.files
        with files.exclusion(home.root/'management.lock'), files.exclusion(home.slots.root/'runtime.lock'):
            require(not any(present(home.root/name) for name in (MARKER, *OTHER_PENDING)),
                    'release-cleanup-maintenance-pending')
            home.requirements()
            _, selection = home.slots.selection()
            for key in ('selected', 'recovery'):
                if selection[key] is not None:
                    home.slots.verify(selection[key])
            completed, busy = _release_records(home, _areas(home))
            yield completed, busy | _scope(selection)

    def _make_plan(self, completed, protected, archives, slots, *, archive_operation=None):
        home, files = self.home, self.files
        targets = []
        live = files.directory_identity(home.root)
        saved = directory_pin(files, home.root, live, _ERROR) if home.os_name == 'macos' else live
        plan = dict(version=1, home=saved, selection=home.slots.selection()[1], targets=targets)
        selected = plan['selection']['selected']
        retired = _retired_for_cleanup(home) if selected is not None else {}
        # Fit the active download before older slots can exhaust the plan
        # budget. Preserve the existing canonical order of the resulting set.
        ordered = sorted(completed.items(), key=lambda item: (item[1][0] != selected, item[0]))
        for operation, (pointer, record_hash, download) in ordered:
            unselected = pointer['slot'] not in (protected | slots.keys())
            held = None
            if unselected and operation in retired:
                history, index, node = retired[operation]
                if history.reinstall in completed and node['slot'] == pointer and (
                        pointer['manifest_sha256'] == selected['manifest_sha256']):
                    held = home.root/'operations'/history.operation/'retired'/str(index)
                    require(present(held) and not present(home.slots.root/'slots'/operation), _ERROR)
            if archive_operation is not None and operation != archive_operation and held is None:
                continue
            if archive_operation is None and unselected and held is None and not present(home.slots.root/'slots'/operation):
                continue
            archive, slot = None, None
            same_archive = held is None or (selected['slot'] in completed and
                                      download['sha256'] == completed[selected['slot']][2]['sha256'])
            if same_archive and download.get('staged') is not None and operation not in archives:
                path = home.root/'operations'/operation/'release.zip'
                require(type(download['staged']) is str, _ERROR)
                archive = _fingerprint(files, path)
                require(archive.get('sha256') == download['sha256'] and
                        path.stat().st_size == download['length'], _ERROR)
            if held is not None:
                slot = _slot_plan(home, pointer, retired=held)
                require(_retired_matches(home, live[0], slot['nodes']['.'], node['snapshot']), _ERROR)
            elif archive_operation is None and unselected:
                slot = _slot_plan(home, pointer)
            if archive or slot:
                targets.append(dict(operation=operation, target=pointer, release_sha256=record_hash,
                                    archive=archive, archive_bytes=download['length'] if archive else 0,
                                    slot=slot))
                if held is not None:
                    targets[-1]['retired'] = [history.operation, index]
                if saved != live:
                    _remap_nodes(targets[-1], live[0], saved[0])
                try:
                    canonical_bytes(plan)
                except RecordError as error:
                    if error.code not in ('metadata-size-limit', 'metadata-structure-limit'):
                        raise
                    require(len(targets) > 1, 'release-cleanup-plan-limit')
                    targets.pop()
                    break
        targets.sort(key=lambda row: row['operation'])
        return plan

    def _result(self, plan, *, state, receipt):
        rows = plan['targets']
        archived_bytes = sum(row['archive_bytes'] for row in rows)
        manifests = [row['slot']['manifest'] for row in rows if row['slot'] is not None]
        slot_bytes = sum(len(canonical_bytes(manifest)) + sum(item['size'] for item in manifest['inventory'])
                         for manifest in manifests)
        return dict(state=state, receipt=receipt, logical_bytes=archived_bytes + slot_bytes,
                    archives=[row['operation'] for row in rows if row['archive']],
                    slots=[row['target']['slot'] for row in rows if row['slot']])

    def preview(self, *, completed_operation=None, archive_only=False):
        with self._locked() as (completed, protected):
            archives, slots, pending, _ = _journals(self.home, completed)
            require(not slots.keys() & protected, _ERROR)
            if pending:
                require(len(pending) == 1, _ERROR)
                return dict(state='release-cleanup-resume-required', receipt=pending[0])
            if completed_operation is not None:
                operation = completed.get(completed_operation)
                if operation is None or operation[0] != self.home.slots.selection()[1]['selected']:
                    return dict(state='release-cleanup-deferred', reason='release-cleanup-update-not-confirmed')
            require(not archive_only or completed_operation is not None, _ERROR)
            archive_operation = completed_operation if archive_only else None
            plan = self._make_plan(completed, protected, archives, slots, archive_operation=archive_operation)
            if not plan['targets']:
                return self._result(plan, state='nothing-to-clean', receipt=None)
            raw = canonical_bytes(plan)
            return self._result(plan, state='release-cleanup-preview', receipt=digest(raw))

    def finish_update(self, operation, output):
        # Keep the replayable installer-cleanup receipt independent.
        result = output['cleanup'] = self.after_update(operation)
        if self.home.os_name in ('windows', 'macos') and result['state'] in (
                'release-cleanup-complete', 'nothing-to-clean'):
            from .backup_retention import rotate
            output['backup_retention'] = rotate(self.home, operation)
        from ..agent_skills import after_activation

        after_activation(self.home, output)

    def after_update(self, operation):
        result = self._after_activation(operation, archive_only=False)
        if result['state'] != 'release-cleanup-deferred':
            return result
        # An unverified older payload must not retain every subsequent
        # download. Rebuild the scoped plan under the same completion guards.
        archive = self._after_activation(operation, archive_only=True)
        if archive['state'] == 'release-cleanup-resume-required':
            return archive
        if archive['state'] == 'release-cleanup-complete':
            result['archive_cleanup'] = archive
        return result

    def after_install(self, operation):
        """Retire just the current installation archive after its durable completion."""
        return self._after_activation(operation, archive_only=True)

    def _after_activation(self, operation, *, archive_only):
        # Updating and cleaning are independent effects. A cleanup refusal cannot
        # invalidate an already committed update or turn unknown files into candidates.
        receipt = None
        try:
            if archive_only:
                review = self.preview(completed_operation=operation, archive_only=True)
            else:
                review = self.preview(completed_operation=operation)
            if review['state'] != 'release-cleanup-preview':
                return review
            receipt = review['receipt']
            if archive_only:
                return self.apply(receipt, archive_operation=operation)
            return self.apply(receipt)
        except (OSError, ValueError, TypeError, KeyError) as error:
            reason = error.code if isinstance(error, RecordError) else 'release-cleanup-access-unavailable'
            if receipt is not None:
                area = self.home.root/'operations'/('release-cleanup-'+receipt)
                try:
                    raw = self.files.read(area/'plan.json', METADATA_LIMIT)
                    if digest(raw) == receipt:
                        return dict(state='release-cleanup-resume-required', receipt=receipt, reason=reason)
                except FileNotFoundError:
                    if archive_only and present(area):
                        try:
                            self.files.private_directory(area)
                            if not any(area.iterdir()):
                                return dict(state="release-cleanup-resume-required", receipt=receipt, reason=reason)
                        except (OSError, RecordError):
                            pass
                except (OSError, RecordError):
                    pass
            return dict(state='release-cleanup-deferred', reason=reason)

    def apply(self, receipt, *, checkpoint=lambda _: None, archive_operation=None):
        require(type(receipt) is str and re.fullmatch('[a-f0-9]{64}', receipt), _ERROR)
        home, files = self.home, self.files
        area = home.root/'operations'/('release-cleanup-'+receipt)
        with self._locked() as (completed, protected):
            archives, slots, pending, _ = _journals(home, completed)
            require(not slots.keys() & protected, _ERROR)
            require(not pending or pending == [receipt], 'release-cleanup-resume-required')
            if not present(area/'plan.json'):
                require(not present(area) or not any(area.iterdir()), _ERROR)
                # An interrupted create may leave an empty journal. Try only the
                # exact current archive plan before rebuilding the ordinary plan.
                current = self.home.slots.selection()[1]["selected"]
                if pending and archive_operation is None and current is not None:
                    scoped = self._make_plan(completed, protected, archives, slots,
                                             archive_operation=current["slot"])
                    if scoped["targets"] and digest(canonical_bytes(scoped)) == receipt:
                        archive_operation = current["slot"]
                require(archive_operation is None or
                        (current is not None and current["slot"] == archive_operation),
                        "release-cleanup-review-changed")
                plan = self._make_plan(completed, protected, archives, slots, archive_operation=archive_operation)
                raw = canonical_bytes(plan)
                require(plan['targets'] and digest(raw) == receipt,
                        'release-cleanup-review-changed')
                if not present(area):
                    files.create_directory(area)
                create_plan = getattr(files, 'create_release_cleanup_plan', files.create)
                create_plan(area/'plan.json', raw)
                files.sync_directory(area)
                checkpoint('planned')
            _, plan, seal, deleting, done = _record(home, area, completed)
            if done:
                return self._result(plan, state='release-cleanup-complete', receipt=receipt)
            require(not any(row['slot'] is not None and row['target']['slot'] in protected
                            for row in plan['targets']), _ERROR)
            if not deleting:
                selected = self.home.slots.selection()[1]['selected']
                require(all(row.get('retired') is None or (selected is not None and
                            row['target']['manifest_sha256'] == selected['manifest_sha256'])
                            for row in plan['targets']), 'release-cleanup-review-changed')
            work = [(source, nodes, area/f'payload-{i:06d}')
                    for i, (source, nodes) in enumerate(_sources(home, plan))]
            names = {held.name for _, _, held in work}
            allowed = {'plan.json', 'delete.json', *names}
            require({path.name for path in area.iterdir()} <= allowed, _ERROR)
            holding = _short_holding(home, work)
            if holding is not None:
                _prepare_holding(files, holding, seal, names)
                for source, nodes, legacy in work:
                    held = holding/legacy.name
                    if present(legacy):
                        require(not present(source) and not present(held), _ERROR)
                        # A previously claimed tree can exceed the NTFS path limit.
                        # Move its verified root and inspect every member at the shorter path before removal.
                        move(files, legacy, held, nodes['.'], verified_tree=True, inspect=_fingerprint)
                        checkpoint('relocated')
                work = [(source, nodes, holding/held.name) for source, nodes, held in work]
            for source, nodes, held in work:
                left, right = present(source), present(held)
                require(not (left and right) and (not left if deleting else left or right), _ERROR)
                if left or right:
                    actual = _tree(files, source if left else held, nodes)
                    require((actual.items() <= nodes.items() if deleting else actual == nodes), _ERROR)
            if not deleting:
                for source, nodes, held in work:
                    if present(source):
                        move(files, source, held, nodes['.'], verified_tree=True, inspect=_fingerprint)
                        checkpoint('claimed')
                    require(not present(source) and _tree(files, held, nodes) == nodes, _ERROR)
                for parent in {source.parent for source, _, _ in work}:
                    files.sync_directory(parent)
                if holding is not None:
                    files.sync_directory(holding)
                files.sync_directory(area)
                files.create(area/'delete.json', seal)
                files.sync_directory(area)
                checkpoint('retired')
            files.sync_directory(area)
            for source, nodes, held in work:
                require(not present(source), _ERROR)
                order = sorted(nodes, key=lambda path: (path != '.', path.count('/'), path), reverse=True)
                for name in order:
                    path, expected = held/name, nodes[name]
                    if present(path):
                        require(_fingerprint(files, path) == expected, _ERROR)
                        if expected['kind'] == 'directory':
                            remove_empty(files, path, expected)
                        else:
                            path.unlink()
                            files.sync_directory(path.parent)
                        checkpoint('removed')
            require(all(not present(source) and not present(held) for source, _, held in work), _ERROR)
            if holding is not None:
                _finish_holding(files, holding, seal)
            files.sync_directory(area)
            files.create(area/'completed.json', seal)
            files.sync_directory(area)
            return self._result(plan, state='release-cleanup-complete', receipt=receipt)
