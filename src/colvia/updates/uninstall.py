"""Record-preserving removal, driven by the verified installer, outside the live slot."""

import hashlib
import os
import re
import uuid
from contextlib import closing
from pathlib import Path, PurePosixPath

from ..codec import canonical_bytes, decode_canonical, require
from ..platforms.owned_install_files import (
    checked_capture, checked_directory, move, present, saved_capture, saved_directory,
)
from ..storage.sqlite import _token
from .initial_files import InitialFiles
from .purge_projects import removal_work
from .slots import verify_payload

MARKER = 'uninstall.json'
LIMIT = 4 * 1024 * 1024
OTHER_PENDING = ('native-update.json', 'notice-app.pending',
                 'connection-repair.pending', 'notice-registration.pending')


def require_default_home(home):
    if home.os_name == 'windows':
        import ctypes
        from ..platforms.windows_paths import local_appdata
        standard = Path(local_appdata()) / 'Colvia'
        require(not ctypes.windll.shell32.IsUserAnAdmin(), 'uninstall-standard-account-required')
    else:
        from ..platforms.darwin_notices import standard_root
        standard = standard_root()
        require(os.geteuid() == os.getuid() and os.getuid() != 0, 'uninstall-standard-account-required')
    require(home.files.directory_identity(standard) == home.files.directory_identity(home.root),
            'uninstall-default-home-required')


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _recorder(home):
    if home.os_name == 'windows':
        from ..platforms.windows_notices import WindowsNotices
        return WindowsNotices(home)
    return None


def _check_first_install(home, config, slot, record, native):
    """Check a Windows setup receipt offline, even after its ZIP has been retired."""
    from .initial_home import (check_initial_download, initial_head, initial_intent, initial_target,
                               recovery_trust_type)
    from .installation import configuration
    from .reauthentication import forward_allowed
    from .slots import pointer

    files = home.files
    area = home.root / 'operations' / slot.slot
    require(not files.exists(area / 'download-intent.json'), 'uninstall-release-receipt-changed')
    kind = recovery_trust_type(home, config)
    check_initial_download(kind, config, record['download'])
    if getattr(kind, 'initial_pin', None) is None:
        # Older ordinary installs can predate the first-install journal.
        intent = area / 'install-intent.json'
        if files.exists(intent):
            require(decode_canonical(files.read(intent)) == initial_intent(slot.slot, initial_target(kind, config)),
                    'uninstall-release-receipt-changed')
        return

    # Removal verifies the saved installation, not today's catalog or expiry.
    location = home.slots.root / 'slots' / slot.slot
    installed = configuration(files, location)
    require(all(installed[key] == value for key, value in config.items()),
            'uninstall-release-receipt-changed')
    require(set(record) == {'version', 'target', 'download', 'native_sha256'} and
            type(record['version']) is int and record['version'] == 1,
            'installation-preparation-invalid')
    if native is None:
        native = files.read(location / installed['native_entry'], 64 * 1024 * 1024)
    require(_sha(native) == record['native_sha256'], 'native-entry-changed')
    anchor = files.read(location / installed['anchor'], 512 * 1024)
    trust = kind(home.root / 'trust', metadata_url=config['metadata_url'],
                 target_url=config['target_url'], files=files, fetcher=object())
    require(initial_head(home, trust, config, anchor) == slot.slot,
            'uninstall-release-receipt-changed')
    forward_allowed(home, slot.slot)
    # A later recovery can keep a higher sequence in the live selection.
    original = dict(version=1, selected=pointer(slot), recovery=None, high_sequence=slot.sequence)
    require(files.read(area / 'completed.json') == canonical_bytes(dict(version=1, selection=original)),
            'uninstall-release-receipt-changed')


class Uninstall:
    def __init__(self, home):
        require_default_home(home)
        self.home = home
        self.root = home.root
        self.f = home.files
        self.marker = self.root / MARKER

    def _area(self, operation):
        _token(operation)
        require(len(operation) <= 110, 'uninstall-operation-limit')
        return self.root / 'operations' / operation

    def _installed_target(self, pointer, *, native=None):
        from .package import descriptor
        from ..manager_entry import update_configuration
        slot = self.home.slots.verify(pointer)
        require('managed-uninstall' in slot.features, 'uninstall-runtime-not-supported')
        area = self.root / 'operations' / slot.slot
        release = self.f.exists(area / 'release.json')
        if release:
            require(not self.f.exists(area / 'prepared.json'), 'uninstall-release-receipt-changed')
            record = decode_canonical(self.f.read(area / 'release.json', LIMIT))
            if self.home.os_name == 'windows':
                from .release import require_release_completion
                require(not self.f.exists(area / 'install-intent.json') and
                        self.f.exists(area / 'download-intent.json') and
                        record.get('operation') == slot.slot and record.get('unchanged') is False,
                        'uninstall-release-receipt-changed')
                require_release_completion(self.home, pointer)
        else:
            record = decode_canonical(self.f.read(area / 'prepared.json', LIMIT))
        require(record['target'] == pointer, 'uninstall-release-receipt-changed')
        download = record['download']
        config = update_configuration(self.home)
        info = descriptor(download['custom'], channel=config['channel'], os_name=self.home.os_name,
                          architecture=self.home.architecture)
        if self.home.os_name == 'windows' and not release:
            _check_first_install(self.home, config, slot, record, native)
        else:
            from .release_targets import install_path
            require(download['path'] == install_path(config['target'], slot.release),
                    'uninstall-release-receipt-changed')
        require(info['manifest_sha256'] == slot.manifest_sha256
                and info['sequence'] == slot.sequence and info['release'] == slot.release,
                'uninstall-release-receipt-changed')
        return download['sha256']

    def _bin_inventory(self, root):
        bin_root = root / 'bin'
        names = set()
        if present(bin_root):
            self.f.private_directory(bin_root)
            for path in bin_root.rglob('*'):
                names.add(path.relative_to(root).as_posix())
        return names

    def _snapshot(self, operation):
        from .installation import configuration
        h, f = self.home, self.f
        from .release_cleanup import require_finished_cleanup

        require_finished_cleanup(h)
        require(not present(self.marker), 'uninstall-already-started')
        require(not any(present(self.root / name) for name in OTHER_PENDING), 'uninstall-other-operation-pending')
        selection = h.slots.selection()[1]
        selected = selection['selected']
        _, _, states = h.requirements()
        for state in states:
            with closing(h.authority(state['project']).store(readonly=True)) as store:
                _, pending_work, ordinary_active = removal_work(store)
                require(not pending_work and not ordinary_active, 'uninstall-active-work')
        receipt = decode_canonical(f.read(self.root / 'trust/state.json'))
        slot = h.slots.verify(selected)
        location = h.slots.root / 'slots' / slot.slot
        config = configuration(f, location)
        native = f.read(location / config['native_entry'], 64 * 1024 * 1024)
        target_hash = self._installed_target(selected, native=native)
        dirs, files = InitialFiles(h, operation, selected, native).expected()
        require(self._bin_inventory(self.root) == (dirs | set(files)) - {'bin', 'entry.json', 'receiver.json'},
                'uninstall-extra-installed-file')
        nodes = []
        changed = set()
        for name, (expected, executable) in sorted(files.items()):
            path = self.root / name
            observed = saved_capture(f, path)
            mode = '100755' if executable and h.os_name != 'windows' else '100644'
            require(observed['mode'] == mode, 'uninstall-owned-file-changed')
            if observed['sha256'] != _sha(expected):
                require(slot.release == '0.7.2' and selection['recovery'] is None and
                        selection['high_sequence'] > slot.sequence, 'uninstall-owned-file-changed')
                changed.add(name)
            nodes.append(dict(path=name, snapshot=observed))
        # Empty descendants are relocated after their children. In particular,
        # the retained receiver executable never remains in a recognized .app.
        for name in sorted(dirs, key=lambda item: (-len(PurePosixPath(item).parts), item)):
            nodes.append(dict(path=name, snapshot=saved_capture(f, self.root / name)))
        for pointer in (selected, selection['recovery']):
            if pointer is None:
                continue
            slot = h.slots.verify(pointer)
            name = 'runtime/slots/' + slot.slot
            nodes.append(dict(path=name, snapshot=saved_capture(f, self.root / name), slot=pointer))
        recorder = _recorder(h)
        notice = recorder.current() if recorder is not None else None
        if notice is not None:
            source = recorder.executable(notice)
            nodes.append(dict(path=source.relative_to(self.root).as_posix(), snapshot=saved_capture(f, source)))
        plan = dict(version=1, operation=operation, home=saved_directory(f, self.root, 'uninstall-intent-changed'),
                    selected=selection, target_sha256=target_hash, trust=receipt, records=states,
                    notice=notice, nodes=nodes)
        if changed:
            from .recovered_entry import recovered_entry
            plan['recovered_entry_sha256'] = recovered_entry(
                h, slot, selection, config, native, changed, nodes, notice)
        from ..agent_skills import removal_plan
        if (skills := removal_plan(h)) is not None:
            plan['agent_skills'] = skills
        self._validate_paths(plan)
        return plan

    def preview(self, operation):
        require(not present(self._area(operation)), 'uninstall-operation-already-used')
        with self.f.exclusion(self.root / 'management.lock'), self.f.exclusion(self.home.slots.root / 'runtime.lock'):
            plan = self._snapshot(operation)
        from ..agent_skills import removed_paths

        result = dict(state='uninstall-preview', operation=operation, receipt=_sha(canonical_bytes(plan)),
                      remove=[row['path'] for row in plan['nodes']],
                      retained=['Work, records, backups, settings, project links and update trust'],
                      projects=len(plan['records']))
        if plan.get('agent_skills') is not None:
            result['remove_agent_skills'] = removed_paths(plan['agent_skills'])
        return result

    def _validate_paths(self, plan):
        from .notice_app import APP, PARTS
        aliases = ('bin/colvia.exe', 'bin/colvia-manage.exe') if self.home.os_name == 'windows' else (
            'bin/colvia', 'bin/colvia-manage')
        files = {*aliases, 'entry.json'}
        recorded = {node['path']: node for node in plan['nodes']}
        require(len(recorded) == len(plan['nodes']), 'uninstall-intent-invalid')
        if 'receiver.json' in recorded:
            require(self.home.os_name == 'macos', 'uninstall-intent-invalid')
            files.update({'receiver.json', *('bin/' + APP + '/' + part for part in PARTS)})
        directories = {str(path) for name in files for path in PurePosixPath(name).parents if str(path) != '.'}
        pointers = {}
        for pointer in (plan['selected']['selected'], plan['selected']['recovery']):
            if pointer is None:
                continue
            _token(pointer['slot'])
            pointers['runtime/slots/' + pointer['slot']] = pointer
        if plan['notice'] is not None:
            require(self.home.os_name == 'windows' and re.fullmatch('[0-9a-f]{64}', plan['notice']),
                    'uninstall-intent-invalid')
            files.add('notification-tools/' + plan['notice'] + '.exe')
        require(set(recorded) == files | directories | set(pointers), 'uninstall-intent-invalid')
        for name, node in recorded.items():
            if name in pointers:
                require(node.get('slot') == pointers[name] and node['snapshot']['kind'] == 'directory',
                        'uninstall-intent-invalid')
            else:
                kind = 'directory' if name in directories else 'file'
                require('slot' not in node and node['snapshot']['kind'] == kind, 'uninstall-intent-invalid')

    def _record(self):
        return self._read_record(self.f.read(self.marker, LIMIT))

    def _read_record(self, raw):
        marker = decode_canonical(raw)
        require(type(marker) is dict and set(marker) == {'version', 'operation', 'sha256'} and marker['version'] == 1,
                'uninstall-marker-invalid')
        area = self._area(marker['operation'])
        self.f.private_directory(area)
        intent = self.f.read(area / 'uninstall-intent.json', LIMIT)
        require(_sha(intent) == marker['sha256'], 'uninstall-intent-changed')
        value = decode_canonical(intent)
        plan = value['plan']
        require(plan['operation'] == marker['operation'], 'uninstall-intent-changed')
        checked_directory(self.f, self.root, plan['home'], 'uninstall-intent-changed')
        checked_directory(self.f, area / 'retired', value['retained'], 'uninstall-intent-changed')
        self._validate_paths(plan)
        return raw, area, value

    def _position(self, area, node, index, *, verified_slots=None):
        old, held = self.root / node['path'], area / 'retired' / str(index)
        live = present(old)
        require(live != present(held), 'uninstall-file-position-unknown')
        path = old if live else held
        checked_capture(self.f, path, node['snapshot'], 'uninstall-owned-file-changed')
        if 'slot' in node:
            pointer = node['slot']
            verified = verify_payload(path, pointer['slot'], pointer['manifest_sha256'], files=self.f,
                                      os_name=self.home.os_name, architecture=self.home.architecture)
            if verified_slots is not None:
                verified_slots.append(verified)
        return old if live else None

    def apply(self, operation, receipt, *, resume=False, checkpoint=lambda _: None):
        from .windows_package import registration_snapshot, remove_registration

        area = self._area(operation)
        with self.f.exclusion(self.root / 'management.lock'), self.f.exclusion(self.home.slots.root / 'runtime.lock'):
            approved_registration = registration_snapshot(self.root)
            if not present(self.marker):
                require(not resume, 'uninstall-operation-not-started')
                plan = self._snapshot(operation)
                require(_sha(canonical_bytes(plan)) == receipt, 'uninstall-review-changed')
                self.f.create_directory(area)
                self.f.create_directory(area / 'retired')
                record = canonical_bytes(dict(plan=plan, retained=saved_directory(
                    self.f, area / 'retired', 'uninstall-intent-changed')))
                self.f.create(area / 'uninstall-intent.json', record)
                self.f.create(self.marker, canonical_bytes(dict(version=1, operation=operation, sha256=_sha(record))))
                checkpoint('uninstall-intent')
            else:
                require(resume, 'uninstall-resume-required')
            marker, recorded_area, value = self._record()
            plan = value['plan']
            require(recorded_area == area and _sha(canonical_bytes(plan)) == receipt, 'uninstall-review-changed')
            require(not present(area / 'reinstall-intent.json'), 'uninstall-reinstall-pending')
            require(not present(area / 'restore-removal.json'), 'uninstall-restore-pending')
            require(self.home.slots.selection()[1] == plan['selected'] and self.home.requirements()[2] == plan['records'],
                    'uninstall-state-changed')
            # The slot can be live or held. Check evidence before further removal,
            # never while restoring the exact nodes that were already moved.
            verified_slots = []
            locations = [self._position(area, node, index, verified_slots=verified_slots)
                         for index, node in enumerate(plan['nodes'])]
            guard = None
            if 'recovered_entry_sha256' in plan:
                from .recovered_entry import entry_guard
                require(len(verified_slots) == 1 and
                        verified_slots[0].slot == plan['selected']['selected']['slot'], 'uninstall-state-changed')
                guard = entry_guard(self.home, verified_slots[0], plan)
            expected = {node['path'] for node, location in zip(plan['nodes'], locations)
                        if location is not None and node['path'].startswith('bin/')}
            require(self._bin_inventory(self.root) == expected, 'uninstall-extra-installed-file')
            recorder = _recorder(self.home)
            if recorder is not None:
                recorder.disable_for_uninstall(operation, plan['notice'])
            for index, node in enumerate(plan['nodes']):
                live = self._position(area, node, index)
                if live is not None:
                    checkpoint('uninstall-before-move')
                    require(self._position(area, node, index) == live, 'uninstall-state-changed')
                    if guard:
                        guard()
                    move(self.f, live, area / 'retired' / str(index),
                         checked_capture(self.f, live, node['snapshot'], 'uninstall-owned-file-changed'),
                         verified_tree='slot' in node)
                    checkpoint('uninstall-after-move')
            require(not any(self._position(area, node, index) is not None
                            for index, node in enumerate(plan['nodes'])), 'uninstall-not-complete')
            from ..agent_skills import remove_reviewed

            if guard:
                guard()
            retained_skills = remove_reviewed(self.home, plan.get('agent_skills'))
            if guard and plan.get('agent_skills'):
                guard()
            done = canonical_bytes(dict(version=1, intent_sha256=_sha(marker)))
            path = area / 'uninstall-complete.json'
            if present(path):
                require(self.f.read(path) == done, 'uninstall-completion-changed')
            else:
                self.f.create(path, done)
            remove_registration(self.root, approved_registration)
            result = dict(state='removed', operation=operation, records_preserved=True)
            if retained_skills:
                result['retained_agent_skills'] = retained_skills
            return result

    def restore(self, operation, receipt, *, checkpoint=lambda _: None):
        area = self._area(operation)
        with self.f.exclusion(self.root / 'management.lock'), self.f.exclusion(self.home.slots.root / 'runtime.lock'):
            marker, recorded_area, value = self._record()
            plan = value['plan']
            require(area == recorded_area and _sha(canonical_bytes(plan)) == receipt, 'uninstall-review-changed')
            require(not present(area / 'reinstall-intent.json'), 'uninstall-reinstall-pending')
            require(self.home.slots.selection()[1] == plan['selected'] and self.home.requirements()[2] == plan['records'],
                    'uninstall-state-changed')
            locations = [self._position(area, node, index) for index, node in enumerate(plan['nodes'])]
            live = {node['path'] for node, location in zip(plan['nodes'], locations)
                    if location is not None and node['path'].startswith('bin/')}
            require(self._bin_inventory(self.root) == live, 'uninstall-extra-installed-file')
            intent = area / 'restore-removal.json'
            if present(intent):
                require(self.f.read(intent) == marker, 'uninstall-restore-intent-changed')
            else:
                self.f.create(intent, marker)
            # Restore directories before their contents; unpublished paths never
            # appear in the receipt and are never overwritten.
            for index in reversed(range(len(plan['nodes']))):
                node = plan['nodes'][index]
                if self._position(area, node, index) is None:
                    checkpoint('uninstall-before-restore')
                    held = area / 'retired' / str(index)
                    move(self.f, held, self.root / node['path'],
                         checked_capture(self.f, held, node['snapshot'], 'uninstall-owned-file-changed'),
                         verified_tree='slot' in node)
                    checkpoint('uninstall-after-restore')
            require(all(self._position(area, node, index) is not None
                        for index, node in enumerate(plan['nodes'])), 'uninstall-restore-incomplete')
            recorder = _recorder(self.home)
            if recorder is not None:
                recorder.disable_for_uninstall(operation, plan['notice'])
            done = area / 'restore-removal-complete.json'
            if present(done):
                require(self.f.read(done) == marker, 'uninstall-restore-intent-changed')
            else:
                self.f.create(done, marker)
            self.f.remove(self.marker, marker)
            result = dict(state='removal-restored', operation=operation, records_preserved=True,
                          windows_notifications_require_enable=plan['notice'] is not None)
            from .windows_package import synchronize_after_activation
            if status := synchronize_after_activation(self.home, restore=True):
                result['registration'] = status
            from ..agent_skills import after_activation

            after_activation(self.home, result, locked=True)
            return result

    def check_reinstall(self):
        marker, area, value = self._record()
        require(not present(area / 'restore-removal.json'), 'uninstall-restore-pending')
        done = dict(version=1, intent_sha256=_sha(marker))
        require(present(area / 'uninstall-complete.json') and decode_canonical(self.f.read(area / 'uninstall-complete.json')) == done,
                'uninstall-not-complete')
        return marker, area, value['plan']

    def _removed_state(self, area, plan):
        require(self.home.slots.selection()[1] == plan['selected'] and self.home.requirements()[2] == plan['records'],
                'uninstall-state-changed')
        require(not any(self._position(area, node, index) is not None
                        for index, node in enumerate(plan['nodes'])), 'uninstall-not-complete')
        recorder = _recorder(self.home)
        if recorder is not None:
            require(recorder.current() is None, 'notice-registration-foreign')

    def prepare_reinstall(self, *, resume=False):
        """Choose a single attempt under management and runtime exclusion."""
        marker, area, plan = self.check_reinstall()
        binding = _sha(marker)
        claim = area / 'reinstall-intent.json'
        prior = None
        if present(claim):
            require(resume, 'uninstall-reinstall-resume-required')
            prior = self.f.read(claim)
            saved = decode_canonical(prior)
            _token(saved['operation'])
            require(re.fullmatch('reinstall-[0-9a-f]{32}', saved['operation']) and saved['binding'] == binding,
                    'uninstall-reinstall-intent-changed')
            old_area = self._area(saved['operation'])
            if present(old_area / 'release.json'):
                return binding, saved['operation'], True
            require(not present(old_area / 'publication.json') and
                    not present(self._area(saved['operation'] + '-activate')), 'uninstall-reinstall-unknown')
        else:
            require(not resume, 'uninstall-reinstall-not-started')
        # An explicitly requested resume may restart a lost download. All
        # earlier staged bytes/results remain in their original operation.
        self._removed_state(area, plan)
        operation = 'reinstall-' + uuid.uuid4().hex
        raw = canonical_bytes(dict(version=1, binding=binding, operation=operation))
        if prior is None:
            self.f.create(claim, raw)
        else:
            self.f.replace(claim, raw, prior)
        return binding, operation, False

    def reinstall_guard(self, binding, operation):
        marker, area, plan = self.check_reinstall()
        claim = canonical_bytes(dict(version=1, binding=binding, operation=operation))
        require(_sha(marker) == binding and self.f.read(area / 'reinstall-intent.json') == claim,
                'uninstall-reinstall-intent-changed')
        return marker, area, plan

    def retired_entry_identity(self, binding, operation):
        """Use only the entry retired by this completed removal."""
        _, area, plan = self.reinstall_guard(binding, operation)
        # The removal plan's validated order differs from publication order.
        index, node = next((i, n) for i, n in enumerate(plan['nodes']) if n['path'] == 'entry.json')
        old = checked_capture(self.f, area/'retired'/str(index), node['snapshot'],
                              'uninstall-owned-file-changed')
        return old['identity']

    def verify_reinstall_download(self, binding, operation, download, verified, *, before=None):
        _, _, plan = self.reinstall_guard(binding, operation)
        selected = plan['selected']
        require(before is None or canonical_bytes(before) == canonical_bytes(selected), 'uninstall-state-changed')
        high = selected['high_sequence']
        require(verified.sequence >= high, 'uninstall-reinstall-target-changed')
        if verified.sequence == high:
            if verified.manifest_sha256 == selected['selected']['manifest_sha256']:
                require(download['sha256'] == plan['target_sha256'], 'uninstall-reinstall-target-changed')
            else:
                from .recovered_reinstall import require_recovered_download
                require_recovered_download(self.home, selected, download, verified)
        require(all(download['versions'][role] >= version for role, version in plan['trust']['versions'].items()),
                'uninstall-reinstall-trust-regressed')

    def finish_reinstall(self, binding, operation):
        marker, area, _ = self.reinstall_guard(binding, operation)
        path = area / 'reinstall-complete.json'
        if present(path):
            require(self.f.read(path) == marker, 'uninstall-reinstall-completion-changed')
        else:
            self.f.create(path, marker)
        self.f.remove(self.marker, marker)
