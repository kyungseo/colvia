"""Resolve removable account files from installation, backup and connection receipts.

Only a complete removal preview may collect additional account items. All
later passes compare the exact reviewed set, including identity and content.
"""
from contextlib import ExitStack, closing, contextmanager
import hashlib
import os
import re
import stat
import sqlite3
from pathlib import Path
from ..codec import ObjectRef, RecordError, canonical_bytes, decode_canonical, require
from ..connect_plan import LIMIT as CONNECT_PLAN_LIMIT, check_saved_plan, saved_plan_directory
from ..maps import map_get, scan_map
from ..platforms.owned_install_files import _info, present
from ..records import application_registry, link
from ..tree import logical_path
from .initial_files import InitialFiles
from .installation import configuration
from .uninstall import LIMIT


PROTECTED_TOOL_CACHE = 'protected-tools'
DEDICATED_PROVIDER_HOMES = frozenset(('claude-home','codex-home'))


class RemovalVolume:
    """Bind one removal invocation to a live device, never a saved device number."""
    def __init__(self, files, parent):
        from ..platforms.posix import directory_location
        self.files = files
        location, live = directory_location(parent)
        self.volume, self.device = location.volume, int(live[0])

    def __getattr__(self, name):
        return getattr(self.files, name)

    def pin(self, identity):
        require(identity[0] == self.device, 'purge-parent-changed')
        return [self.volume, *identity[1:]]

    def live(self, identity):
        require(identity[0] == self.volume, 'purge-parent-changed')
        return [self.device, *identity[1:]]


def durable(files, identity):
    return files.pin(identity) if isinstance(files, RemovalVolume) else identity


def live(files, identity):
    return files.live(identity) if isinstance(files, RemovalVolume) else identity


@contextmanager
def removal_item(name, root=None):
    """Annotate a failure with an account-relative location, never the target."""
    try:
        yield
    except (RecordError, OSError, ValueError) as exc:
        if not getattr(exc, 'removal_location', None):
            parts = name.split('/')
            if parts[0] in DEDICATED_PROVIDER_HOMES or parts[0].startswith('knowledge-'):
                parts = parts[:1]
            elif parts[0] == 'authorities':
                # No file names inside editing, checking or restored copies.
                parts = parts[:3] if len(parts) > 1 and re.fullmatch('[a-fA-F0-9-]{36}',parts[1]) else parts[:1]
            label = '/'.join(parts)
            if label and all(c.isprintable() for c in label) and len(label) <= 512:
                if root and root.name.startswith(('Colvia-retired-','Colvia-removal-')):
                    label = root.name + '/' + label
                    exc.removal_beside_home = True
                exc.removal_location = label
        raise


def _movable(st):
    require(not getattr(st, 'st_flags', 0) & (stat.UF_IMMUTABLE | stat.SF_IMMUTABLE |
            stat.UF_APPEND | stat.SF_APPEND) and (not stat.S_ISDIR(st.st_mode) or
            st.st_mode & 0o700 == 0o700), 'purge-read-only-file')


def _provider_symlink(path):
    # Open each ancestor without following a link, including on resume.
    error = 'purge-account-item-changed'
    with ExitStack() as handles:
        parent = None
        for part in path.parts[:-1]:
            parent = os.open(part, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY, dir_fd=parent)
            handles.callback(os.close, parent)
        owner = os.fstat(parent)
        require(owner.st_uid == os.getuid() and not owner.st_mode & 0o022, error)
        st = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        require(stat.S_ISLNK(st.st_mode) and st.st_uid == os.getuid() and st.st_nlink == 1, error)
        target = os.readlink(os.fsencode(path.name), dir_fd=parent)
        after = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        require(os.path.samestat(st, after) and st.st_ctime_ns == after.st_ctime_ns, error)
        birth = getattr(st, 'st_birthtime_ns', round(st.st_birthtime * 1_000_000_000))
        require(birth > 0, error)
        return dict(kind='provider-link', identity=[st.st_dev, st.st_ino, birth],
                    sha256=hashlib.sha256(target).hexdigest())


def _reparse_hash(data):
    # REPARSE_DATA_BUFFER. Reject actual volume mounts and unknown tags.
    error = 'windows-reparse-or-changing-file'
    require(len(data) >= 16 and int.from_bytes(data[4:6], 'little') + 8 == len(data), error)
    tag = int.from_bytes(data[:4], 'little')
    require(tag in (0xa000000c, 0xa0000003), error)
    start = 20 if tag == 0xa000000c else 16
    offset, size = (int.from_bytes(data[i:i+2], 'little') for i in (8,10))
    require(size > 0 and not (offset | size) & 1 and start + offset + size <= len(data), error)
    if tag == 0xa0000003:
        target = data[start+offset:start+offset+size].decode('utf-16-le')
        require(re.match(r'^\\\?\?\\[A-Za-z]:\\',target) and '\0' not in target, error)
    return hashlib.sha256(data).hexdigest()


def windows_provider_leaf(files, path, kind, *, delete=None, journal=None):
    """Observe the leaf, or dispose of the same reverified handle after claiming."""
    import ctypes
    api = files.api
    link = kind == 'provider-link'
    error = 'purge-account-item-changed'
    access = 0x20080 if link or kind == 'directory' else 0x80020000
    if delete is not None:
        access |= 0x10000  # DELETE
    with api.ancestors(path), api.opened(path, access=access, share=0 if delete is not None else 1) as h:
        attrs = []
        opaque = 'ordinary-leaf' if link else False
        before = api.state(h, path, opaque_symlink=opaque, observed_attributes=attrs)
        api.private(h)
        require(before['links'] == 1 and before['symlink'] == link, error)
        node = dict(kind=kind, identity=list(before['identity']), read_only=bool(attrs[0] & 1))
        if kind == 'directory':
            require(before['directory'] and node['read_only'], error)
            node.update(provider_directory=True,mode='100644',permissions=0)
        elif link:
            raw = ctypes.create_string_buffer(16384)
            used = api.W.DWORD()
            api.ok(api.DeviceIoControl(h, 0x900a8, None, 0, raw, len(raw), ctypes.byref(used), None))
            node.update(sha256=_reparse_hash(raw.raw[:used.value]), directory_link=before['directory'])
        else:
            require(not before['directory'] and node['read_only'], error)
            with files._stream_handle(h) as stream:
                node['sha256'] = hashlib.file_digest(stream, 'sha256').hexdigest()
        require(api.state(h, path, opaque_symlink=opaque, observed_attributes=attrs) == before
                and attrs[0] == attrs[1], error)
        if delete is not None:
            require(node == delete and files.directory_identity(path.parent) == journal, error)
            # FileDispositionInfoEx, DELETE | IGNORE_READONLY_ATTRIBUTE.
            # Never change attributes by path, or leave a writable intermediate.
            flags = api.W.DWORD(0x11 if node['read_only'] else 1)
            api.ok(api.SetFileInformationByHandle(h, 21, ctypes.byref(flags), ctypes.sizeof(flags)))
        return node


def fingerprint(files, path, expected=None):
    node = _fingerprint(files, path, expected)
    if expected and expected.get('additional'):
        node['additional'] = True
    return dict(node, identity=durable(files, node['identity']))


def _fingerprint(files, path, expected=None):
    if expected and expected.get('cache_directory'):
        # TUF creates root_history with the parent metadata directory's
        # owner-only inheritable ACE. Verify its effective owner and every ACE.
        api = files.api
        with api.ancestors(path), api.opened(path) as h:
            state = api.state(h,path)
            require(state['directory'], 'purge-root-cache-changed')
            api.private(h)
            return dict(kind='directory', identity=list(state['identity']), cache_directory=True)
    if expected and expected.get('provider_directory'):
        # A private provider home can contain inherited owner-only Windows
        # ACLs or POSIX directories created with the provider's normal umask.
        node = dict(_info(files,path,provider_directory=True),provider_directory=True)
        if hasattr(files,'api') and not expected.get('additional') and path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY:
            node['read_only'] = True
        return node
    kind = (expected or {}).get('kind')
    if kind in ('provider-link','provider-read-only'):
        if hasattr(files,'api'):
            return windows_provider_leaf(files,path,kind)
        require(kind == 'provider-link','purge-account-item-changed')
        return _provider_symlink(path)
    if kind == 'root-cache-symlink':
        st = path.lstat()
        files.private_directory(path.parent)
        require(stat.S_ISLNK(st.st_mode) and st.st_uid == os.getuid() and st.st_nlink == 1,
                'purge-root-alias-changed')
        return dict(kind=kind, identity=[st.st_dev,st.st_ino,getattr(st,'st_birthtime_ns',round(st.st_birthtime*1000000000))],
                    target=os.readlink(path))
    if kind == 'root-cache-file':
        api = files.api
        with api.ancestors(path), api.opened(path,access=0x80020000,share=1) as h:
            state = api.state(h,path)
            api.private(h)
            require(not state['directory'] and state['links'] in (1,2) and state['size'] <= 512*1024,
                    'purge-root-alias-changed')
            with files._stream_handle(h) as stream:
                digest = hashlib.file_digest(stream,'sha256').hexdigest()
            require(api.state(h,path)==state,'purge-root-alias-changed')
            return dict(kind=kind,identity=list(state['identity']),sha256=digest)
    node = _info(files, path)
    if node['kind'] == 'directory':
        return node
    size = path.lstat().st_size
    if size == 0:
        # Windows runtime locks permit shared metadata handles but not a second
        # deny-write content handle while this process owns the writer lock.
        require(_info(files, path) == node and path.lstat().st_size == 0, 'purge-file-changed')
        return dict(node, sha256=hashlib.sha256(b'').hexdigest())
    with files.read_stream(path, size) as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    require(_info(files, path) == node, 'purge-file-changed')
    return dict(node, sha256=digest)


def _verify_recorded_backup(files, destination, backup, windows_audit, *, previous=None):
    from ..backup import ExportBudget, ExportReader

    stamp = fingerprint(files, windows_audit) if windows_audit is not None else None
    with ExitStack() as stack:
        rows = None
        try:
            if windows_audit is not None:
                db = stack.enter_context(closing(sqlite3.connect(
                    windows_audit.as_uri()+'?mode=ro&immutable=1', uri=True)))
                db.execute('PRAGMA trusted_schema=OFF')
                schema = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
                require(schema in ({'nodes','edges','ready'}, {'nodes','edges','ready','map_checks'}),
                        'purge-backup-audit-changed')
                rows = db.execute('SELECT digest, kind, version, size FROM nodes ORDER BY kind, version, digest')
            if backup is None:
                from ..graph import BACKUP_GRAPH
                budget = ExportBudget(BACKUP_GRAPH.objects, BACKUP_GRAPH.total_bytes)
            else:
                budget = ExportBudget(backup['manifest']['objects'], backup['bytes'])
            stream = stack.enter_context(files.read_stream(destination, budget.total_bytes))
            reader = ExportReader(stream, budget)
            if backup is None:
                require(previous == (reader.header['project'], reader.root.as_dict()), 'purge-restore-unverified')
            for ref, _ in reader.objects():
                if rows is not None:
                    require(rows.fetchone() == (ref.sha256, ref.kind, ref.version, ref.byte_length),
                            'purge-backup-audit-changed')
            require(backup is None or reader.manifest == backup['manifest'], 'purge-backup-changed')
            if rows is not None:
                require(rows.fetchone() is None, 'purge-backup-audit-changed')
        except sqlite3.Error as error:
            raise RecordError('purge-backup-audit-changed') from error
    return stamp


def _private_project_data(home, authority, project, claim):
    """Only claim managed names with product-shaped records. Never follow a source locator."""
    from ..knowledge import PROFILE_LIMIT, fields, profile_path, validate
    files = home.files
    error = 'purge-unclaimed-account-item'

    def checked(path, limit):
        raw = files.read(path, limit)
        claim(path, hashlib.sha256(raw).hexdigest())
        return raw

    def regular(path, expected):
        require(claim(path, expected)['kind'] == 'file', error)

    profile = profile_path(home.root, project)
    if present(profile):
        data = decode_canonical(checked(profile, PROFILE_LIMIT))
        fields(data, ('project','instance','catalog','pins'), ('notices','folders','agent_docs','agent_work','scope'))
        require(data['project'] == project and type(data['instance']) is str and type(data['pins']) is dict
                and type(data.get('agent_work', False)) is bool and type(data.get('scope', {})) is dict
                and all(type(data.get(k, [])) is list for k in ('notices','folders','agent_docs')), error)
        validate(data['catalog'])

    owner = authority.root / 'pseudonym-work'
    if not present(owner):
        return
    require(claim(owner)['kind'] == 'directory', error)
    from ..platforms.windows_pseudonym_work import _MILESTONES, validate_grant_record
    from ..pseudonym_intake import NAMES_LIMIT, REVIEW_POSITIONS, _REVIEW_LIMIT, _mapping
    from ..scoped_git_records import digest, pseudonym_target
    from ..storage.sqlite import _token

    empty = hashlib.sha256(b'').hexdigest()
    indexes = {}
    grants = {}
    for item in owner.iterdir():
        if re.fullmatch(r'i-[0-9a-f]{32}\.lock', item.name):
            regular(item, empty)
        elif re.fullmatch(r'i-[0-9a-f]{32}\.draft', item.name):
            raw = checked(item, 68 + NAMES_LIMIT + _REVIEW_LIMIT)
            n = int.from_bytes(raw[64:68], 'big')
            require(re.fullmatch(rb'[0-9a-f]{64}', raw[:64]) and 0 < n <= NAMES_LIMIT
                    and 32 <= len(raw)-68-n <= _REVIEW_LIMIT and (len(raw)-68-n-32)%8 == 0, error)
            names = raw[68:68+n]
            require(_mapping(decode_canonical(names)) == names, error)
        elif re.fullmatch(r'i-[0-9a-f]{32}\.json', item.name):
            index = decode_canonical(checked(item, 1024))
            require(type(index) is dict and set(index) == {'key','grant'}, error)
            digest(index['key'])
            digest(index['grant'])
            require(item.stem == 'i-' + index['key'][:32], error)
            indexes[index['key']] = index['grant']
        elif re.fullmatch('[0-9a-f]{64}', item.name):
            require(claim(item)['kind'] == 'directory', error)
            raw = checked(item/'grant.json', 16384)
            require(hashlib.sha256(raw).hexdigest() == item.name, error)
            from ..pseudonym_chat_store import APPROVED, FORMAT, validate_mapping, validate_record

            record = decode_canonical(raw)
            if isinstance(record, dict) and record.get('format') == FORMAT:
                grant = validate_record(record)
                names = checked(item/'names.json', NAMES_LIMIT)
                require(hashlib.sha256(names).hexdigest() == grant['names_sha256'], error)
                validate_mapping(names, grant['code'])
                locator = checked(item/'source-locator.json', 16384)
                require(hashlib.sha256(locator).hexdigest() == grant['source_locator_sha256']
                        and type(decode_canonical(locator)) is str
                        and Path(decode_canonical(locator)).is_absolute(), error)
                from ..pseudonym_chat_store import MASKS, MASK_LIMIT, validate_masks
                masks = checked(item / MASKS, MASK_LIMIT)
                require(hashlib.sha256(masks).hexdigest() == grant['masks_sha256'], error)
                validate_masks(masks)
                regular(item / APPROVED, grant['preview_sha256'])
                for proof in item.iterdir():
                    if re.fullmatch(r'v4-[0-9a-f]{32}\.sha', proof.name):
                        value = checked(proof, 64)
                        require(re.fullmatch(rb'[0-9a-f]{64}', value), error)
                        if present(proof.with_suffix('.md')):
                            regular(proof.with_suffix('.md'), value.decode('ascii'))
                continue
            grant = validate_grant_record(raw)
            _token(grant['work'])
            pseudonym_target([grant['target']])
            key = hashlib.sha256(canonical_bytes([grant['registration_sha256'],grant['work'],grant['target']])).hexdigest()
            require(key not in grants, error)
            grants[key] = item.name
            if 'approved_copy_version' in grant:
                regular(item / APPROVED, grant['preview_sha256'])
            if 'approved_word_sha256' in grant:
                regular(item / 'approved-word.json', grant['approved_word_sha256'])
            regular(item/'source.pptx', grant['source_sha256'])
            regular(item/'names.json', grant['names_sha256'])
            if 'source_locator_sha256' in grant:
                regular(item/'source-locator.json', grant['source_locator_sha256'])
            if present(item/REVIEW_POSITIONS):
                positions = checked(item/REVIEW_POSITIONS, _REVIEW_LIMIT)
                require(len(positions) >= 32 and (len(positions)-32)%8 == 0, error)
            for event in _MILESTONES:
                path = item/('state-'+event+'.json')
                if present(path):
                    require(checked(path, 512) == canonical_bytes({'grant':item.name,'event':event}), error)
            if present(item/'restored.md') and present(item/'state-restored.json'):
                require(claim(item/'restored.md')['kind'] == 'file', error)
            for path in item.iterdir():
                if re.fullmatch(r'v4-[0-9a-f]{32}\.lock', path.name):
                    regular(path, empty)
                elif re.fullmatch(r'v4-[0-9a-f]{32}\.sha', path.name):
                    proof = checked(path, 64)
                    require(re.fullmatch(rb'[0-9a-f]{64}', proof), error)
                    body = path.with_suffix('.md')
                    if present(body):
                        regular(body, proof.decode('ascii'))
    # Missing evidence, incomplete intake, unverified legacy bodies and all
    # other unexpected entries must remain intact. check_tree rejects extras.
    require(indexes == grants, error)


def _verified_bindings(store, pending):
    if not pending:
        return
    registry = application_registry()
    for op, info in pending:
        ref = store.head('connect:' + op)
        require(ref is not None, 'purge-restore-unverified')
        state = registry.inspect(ref, store.load(ref), required=True)
        require(ref.kind == 'lifecycle.connect-state' and state.payload['phase'] == 'completed'
                and state.payload['operation'] == op, 'purge-restore-unverified')
        plan_ref = link(state, 'plan')
        plan = registry.inspect(plan_ref, store.load(plan_ref), required=True)
        binding_ref = link(plan, 'binding')
        binding = registry.inspect(binding_ref, store.load(binding_ref), required=True)
        saved = info['plan']
        require(plan_ref.kind == 'lifecycle.connect-plan' and plan.payload['operation'] == op and
                plan.payload['statement'] == info['statement'] and binding_ref.kind == 'project.binding' and
                binding.payload['locator'] == saved['locator'] and
                [(item['role'],item['root'],item['path']) for item in plan.payload['manifest']['steps']] ==
                [(item['role'],item['root'],item['path']) for item in saved['changes']], 'purge-restore-unverified')


def _restore_history(home, authority, pointer, claim, record, bindings, moves, previous_home):
    """Walk authenticated generation transitions backwards. Never consume a pending restore."""
    from ..backup_service import backup_audit_paths
    from ..storage.sqlite import _token

    files = home.files
    error = 'purge-restore-unverified'
    instances = {}
    historical = []
    while pointer['generation'].startswith('restore-'):
        op = pointer['generation'][len('restore-'):]
        _token(op)
        area = home.root/'operations'/op
        require(present(area/'restore-intent.json'), error)
        require(pointer['instance'] not in instances, error)
        require(record(area/'restore-intent.json') == dict(version=1,operation=op), error)
        plan = record(area/'restore.json')
        transition = authority._plan(op+'-switch')
        require(transition['kind'] == 'instance-restore' and transition['new'] == pointer and
                plan['operation'] == op and plan['project'] == authority.project and plan['version'] == 1 and
                plan['generation'] == pointer['generation'] and plan['instance'] == pointer['instance'] and
                plan['old_pointer'] == transition['old'] and plan['old_root'] == transition['old_root'] and
                plan['target_root'] == transition['new_root'], error)
        instances[pointer['instance']] = ObjectRef.parse(plan['target_root'])
        switch = authority.root/'lifecycle'/(op+'-switch.json')
        claim(switch, hashlib.sha256(canonical_bytes(transition)).hexdigest())
        done = area/'restore-completed.json'
        require(present(done) and record(done) == dict(version=1,pointer=pointer,root=plan['target_root']), error)
        old = transition['old']
        source = authority.root/'stores'/old['generation']/'state.sqlite3'
        historical.append((op, old, source, fingerprint(files, source)))

        # Both indexes are private, pinned files. Only read their known tables.
        incoming = area/'import.sqlite3'
        stamp = fingerprint(files, incoming)
        try:
            with closing(sqlite3.connect(incoming.as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
                db.execute('PRAGMA trusted_schema=OFF')
                tables = {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
                require(tables - {'map_checks'} == {'nodes','edges','ready','incoming'} and
                        db.execute('SELECT count(*) FROM incoming').fetchone()[0] == plan['export_manifest']['objects']
                        and db.execute("SELECT 1 FROM incoming WHERE digest=? AND kind='state.root'",
                                       (plan['target_root']['sha256'],)).fetchone(), error)
        except sqlite3.Error as exc:
            raise RecordError(error) from exc
        require(claim(incoming) == stamp, error)
        backup = home.root/'backups'/(op+'.colvia-export')
        scratch = area/'backup-scratch'
        claim(scratch)
        if hasattr(files, 'api'):
            audits = [p for p in scratch.iterdir() if re.fullmatch(r'a-[a-f0-9]{16}\.db', p.name)]
        else:
            audits = [p for p in backup_audit_paths(scratch, op+'-before') if present(p)]
        require(len(audits) == 1, error)
        audit, = audits
        original = fingerprint(files, backup)
        proof = _verify_recorded_backup(files, backup, None, audit,
                                        previous=(authority.project, transition['old_root']))
        require(claim(backup) == original and claim(audit) == proof, error)
        pointer = old
    for op, old, source, before in historical:
        with closing(authority.historical_store(op+'-switch')) as retired:
            _verified_bindings(retired, bindings.pop((authority.project,old['instance']), ()))
            _verified_effects(files, authority.root, retired, instances.get(old['instance']), claim, previous_home)
            _verified_moves(home, retired, old, moves)
        require(claim(source) == before, error)
    return instances


def _effect_identity(files, directory, reference):
    if hasattr(files, 'api'):
        return files.directory_identity(directory)
    from ..platforms.darwin_effects import identity, legacy_effect_volume, effect_volume
    from ..platforms.posix import directory_location
    info = directory.lstat()
    result = identity(info)
    if not legacy_effect_volume(reference['volume']):
        persistent, live = directory_location(directory)
        require(live == (result['volume'],result['inode']), 'purge-managed-effect-changed')
        result['volume'] = effect_volume(persistent.volume)
    return result


def _same_effect(files, recorded, current, previous_home):
    if recorded == current:
        return True
    # Historical connection records are evidence for a new inventory only.
    # A connection can postdate the first installation by several mounts.
    # Its authority and stage must agree with each other, not the first mount.
    return (isinstance(files, RemovalVolume) and previous_home is not None and
            current['volume'] == str(files.device) and
            len(recorded['volume']) <= 20 and recorded['volume'].isascii() and recorded['volume'].isdecimal() and
            0 < int(recorded['volume']) < 2**64 and
            dict(recorded, volume=current['volume']) == current)


def _verified_effects(files, base, store, imported, claim, previous_home):
    registry = application_registry()
    imported_heads = None
    owners = {}
    for key, ref in scan_map(store.root().heads, store.load):
        if not key.startswith(('connect:', 'detach:')):
            continue
        state = registry.inspect(ref, store.load(ref), required=True)
        plan_ref = link(state, 'plan')
        plan = registry.inspect(plan_ref, store.load(plan_ref), required=True)
        for step in plan.payload['manifest']['steps']:
            native = step['native']
            stage = base / 'effects' / native['application']
            reference = native['authority']
            legacy = False
            if not hasattr(files,'api'):
                from ..platforms.darwin_effects import legacy_effect_volume
                legacy = legacy_effect_volume(reference['volume'])
            if legacy not in owners:
                owners[legacy] = _effect_identity(files, base, reference)
            if not _same_effect(files, reference, owners[legacy], previous_home):
                # A restored ledger can refer to the previous device.
                # Its absent directory is not a local deletion target.
                require(imported is not None and not present(stage), 'purge-managed-effect-changed')
                if imported_heads is None:
                    origin = registry.inspect(imported, store.load(imported), required=True)
                    imported_heads = link(origin, 'heads')
                require(map_get(imported_heads, key, store.load) == ref, 'purge-managed-effect-missing')
                continue
            require(present(stage) and _same_effect(files, native['stage'],
                    _effect_identity(files, stage, reference), previous_home) and
                    (not legacy or native['stage']['volume'] == reference['volume']),
                    'purge-managed-effect-missing')
            claim(stage)
            for item in native['items']:
                for name, content in (('evacuated_name','pre'), ('post_name','post')):
                    path = stage / item[name]
                    if present(path):
                        require(item[content] is not None, 'purge-unclaimed-effect')
                        claim(path, item[content]['sha256'])

def _verified_moves(home, store, pointer, moves):
    from ..move_setup import MoveSetup

    pending = moves.pop((store.project, store.instance), ())
    mover = MoveSetup(home)
    for value in pending:
        require(value['plan']['authority'] == pointer
                and mover._status(store, value)['state'] in ('moved','subsequently-changed'),
                'purge-move-unverified')


def inventory(home):
    files, root = home.files, home.root
    allowed = {}

    def claim(path, digest=None, *, kind=None, provider_directory=False):
        name = path.relative_to(root).as_posix()
        with removal_item(name):
            require(logical_path(name) == name, 'purge-invalid-account-path')
            hint = dict(provider_directory=True) if provider_directory else dict(kind=kind)
            node = fingerprint(files,path,hint)
            if digest is not None:
                require(node.get('sha256') == digest, 'purge-owned-file-changed')
            allowed[name] = node
            for ancestor in path.parents:
                if ancestor == root:
                    break
                key = ancestor.relative_to(root).as_posix()
                if key not in allowed:
                    hint = None
                    if hasattr(files,'api') and ancestor == root/'trust/metadata/root_history':
                        files.private_directory(ancestor.parent)
                        hint = dict(cache_directory=True)
                    allowed[key] = fingerprint(files, ancestor, hint)
        return node

    def record(path):
        raw = files.read(path, LIMIT)
        value = decode_canonical(raw)
        require(isinstance(value, dict), 'purge-invalid-account-record')
        claim(path, hashlib.sha256(raw).hexdigest())
        return value

    def known_regular(path, content):
        claim(path, hashlib.sha256(content).hexdigest())

    from .windows_package import cache_inventory
    cache_inventory(home, claim)
    for name in ('authorities', 'operations', 'backups', 'runtime/slots'):
        claim(root / name)
    for name in ('home.json','updates.json','trust/state.json','runtime/runtime.json'):
        record(root / name)
    for name in ('management.lock', 'runtime/runtime.lock'):
        known_regular(root / name, b'')
    from ..agent_skills import RECORD as SKILL_RECORD

    for name in ('tools.json', 'notice-registration.json', 'ui-language.json', SKILL_RECORD):
        if present(root / name):
            record(root / name)
    if present(root/'git-source.json'):
        from ..git_registration import read_git_sources

        source_path, _, _ = read_git_sources(home)
        claim(source_path)
    previous_home = None
    if present(root/'initial-install.json'):
        initial = record(root/'initial-install.json')
        from .initial_home import matches_home
        require(initial['final_root'] == str(root), 'purge-initial-home-changed')
        old = initial['identity']
        legacy = (isinstance(files, RemovalVolume) and type(old) is list and len(old) == 2
                  and all(type(x) is int and x > 0 for x in old))
        if not matches_home(files, root, old) or (legacy and 'anchor_sha256' in initial):
            # A legacy marker describes the original installation only. Build
            # fresh deletion authority from today's inventory, never this pair.
            anchor = initial.get('anchor_sha256')
            require(legacy and initial.get('version') == 1 and
                    old[1] == files.directory_identity(root)[1] and
                    type(anchor) is str and re.fullmatch('[a-f0-9]{64}', anchor) and
                    anchor == record(root/'trust/state.json').get('anchor_sha256') and
                    initial.get('config') == record(root/'updates.json'), 'purge-initial-home-changed')
            previous_home = old
    from ..auto_notice import MODE_FILE, preference
    if present(root / MODE_FILE):
        preference(home)
        claim(root / MODE_FILE)
    if present(root/'notice-choice.json'):
        from ..platforms.darwin_notices import DarwinNotices
        DarwinNotices(home).choice()
        claim(root/'notice-choice.json')
    from ..notice_origin import inventory_origins
    inventory_origins(home, claim)
    if present(root/'notice-events'):
        from ..notice_routes import NoticeRoutes
        routes = NoticeRoutes(home)
        claim(routes.root)
        for path in routes.root.iterdir():
            if not re.fullmatch(r'[a-f0-9]{32}\.json', path.name):
                continue
            routes.read(path.stem)
            claim(path)
    from ..notice_dispatch import DIRECTORY as dispatch_directory, read as read_dispatch

    if present(root / dispatch_directory):
        directory = root / dispatch_directory
        claim(directory)
        for path in directory.iterdir():
            if not re.fullmatch(r'[a-f0-9]{32}\.json', path.name):
                continue
            raw, _ = read_dispatch(home, path)
            claim(path, hashlib.sha256(raw).hexdigest())
    metadata = root/'trust/metadata'
    if present(metadata):
        from .trust import Trust
        from ..manager_entry import update_configuration
        cfg = update_configuration(home)
        trust = Trust(root/'trust', metadata_url=cfg['metadata_url'], target_url=cfg['target_url'],
                      fetcher=object(),files=files)
        _, state = trust.state()
        versions = state['versions']
        hashes = trust.metadata_digests(versions)
        known_regular(root/'trust/update.lock', b'')
        for role in ('timestamp','snapshot','targets'):
            claim(metadata/(role+'.json'),hashes[role])
        alias = metadata/'root.json'
        for path in (metadata/'root_history').iterdir():
            if not path.name.endswith('.root.json'):
                continue
            require(re.fullmatch(r'[1-9][0-9]*\.root\.json',path.name), 'purge-root-history-changed')
            version = int(path.name.split('.')[0])
            require(version <= versions['root'], 'purge-root-history-changed')
            raw = trust._read_root_history(version,current=versions['root'])
            current = version == versions['root']
            kind = 'root-cache-file' if current and hasattr(files,'api') else None
            claim(path, hashlib.sha256(raw).hexdigest(), kind=kind)
            if current:
                if alias.is_symlink() and not hasattr(files,'api'):
                    claim(alias, kind='root-cache-symlink')
                else:
                    claim(alias, hashes['root'], kind=kind)
    selection = home.slots.selection()[1]
    pointers = {p['slot']:p for p in (selection['selected'], selection['recovery']) if p}
    projects = home.projects()
    restored = {}
    bindings = {}
    moves = {}
    from ..move_setup import MoveSetup

    mover = MoveSetup(home)
    areas = []
    for area in (root/'operations').iterdir():
        if not saved_plan_directory(area.name):
            if stat.S_ISREG(area.lstat().st_mode):
                continue
            # Inspect names only after validating the owner, object and volume.
            # Any possible operation record still needs a private parent.
            node = fingerprint(files, area, dict(provider_directory=True))
            require(node['identity'][0] == allowed['operations']['identity'][0], 'purge-parent-changed')
            if not any(p.suffix.lower() in ('.json', '.sqlite3', '.db') for p in area.iterdir()):
                continue
        files.private_directory(area)
        areas.append(area)
        if present(area/'rebind.json'):
            info = record(area/'rebind.json')
            plan = info.get('plan')
            require(info.get('operation') == area.name and info.get('version') == 1 and type(plan) is dict and
                    type(plan.get('instance')) is str and type(plan.get('project')) is str and
                    info.get('receipt') == hashlib.sha256(canonical_bytes(plan)).hexdigest(), 'purge-restore-unverified')
            bindings.setdefault((plan['project'],plan['instance']), []).append((area.name,info))
        if present(area/'move.json'):
            info = mover._journal(area.name)
            require(record(area/'move.json') == info, 'purge-move-unverified')
            plan = info['plan']
            require(type(plan) is dict, 'purge-move-unverified')
            owner = plan.get('authority')
            require(type(owner) is dict and type(owner.get('project')) is str
                    and type(owner.get('instance')) is str, 'purge-move-unverified')
            moves.setdefault((owner['project'],owner['instance']), []).append(info)
    for project in projects:
        authority = home.authority(project)
        base = authority.root
        pointer = authority.pointer_value()
        record(base / 'active.json')
        _private_project_data(home, authority, project, claim)
        claim(base / 'stores' / pointer['generation'] / 'state.sqlite3')
        for name in ('lifecycle.lock','effect.lock','detach.lock'):
            if present(base / name):
                known_regular(base / name, b'')
        claim(base / 'lifecycle')
        restored[project] = _restore_history(home, authority, pointer, claim, record, bindings, moves, previous_home)
        if present(base / 'last-export.json'):
            record(base / 'last-export.json')
        with closing(authority.store(readonly=True)) as store:
            imported = restored[project].get(store.instance)
            if imported is not None:
                _verified_bindings(store, bindings.pop((project,store.instance), ()))
            _verified_effects(files, base, store, imported, claim, previous_home)
            _verified_moves(home, store, pointer, moves)
    # A prepared import is not part of the active chain. A completion file
    # alone is insufficient: _restore_history must have verified this operation.
    for area in areas:
        for name in ('restore-intent.json','restore.json','restore-completed.json','import.sqlite3'):
            path = area/name
            require(not present(path) or path.relative_to(root).as_posix() in allowed,
                    'purge-restore-unverified')
    require(not bindings, 'purge-restore-unverified')
    require(not moves, 'purge-move-unverified')
    from .release_cleanup import retirement_evidence

    retired_archives, retired_slots, receiver_hashes, retirement_records = retirement_evidence(home, areas)
    for path in retirement_records:
        record(path)
    retirement_areas = {path.parent for path in retirement_records}
    from .removal_history import closed_removals
    from .slots import verify_payload
    parked = set()
    for history in closed_removals(home, areas):
        area = root/'operations'/history.operation
        for path in history.records:
            record(path)
        claim(area/'retired')
        if history.reinstall is None:
            continue
        for index, item in enumerate(history.plan['nodes']):
            path = area/'retired'/str(index)
            pointer = item.get('slot')
            if pointer is not None:
                parked.add(pointer['slot'])
                if pointer['slot'] in retired_slots:
                    require(not present(path), 'purge-retired-slot-changed')
                    continue
            snapshot = dict(item['snapshot'])
            snapshot.pop('size', None)
            actual = claim(path, snapshot.get('sha256'))
            if actual != snapshot:
                # Inventory also runs outside a purge session. Verify either
                # receipt format against a fresh capture, then bind it to the
                # exact node already claimed. Never change the purge plan.
                from ..platforms.owned_install_files import checked_capture
                native = checked_capture(files, path, item['snapshot'], 'purge-retired-file-changed')
                native.pop('size', None)
                snapshot = dict(native, identity=durable(files, native['identity']))
            require(actual == snapshot, 'purge-retired-file-changed')
            if pointer is not None:
                verify_payload(path, pointer['slot'], pointer['manifest_sha256'], files=files,
                               os_name=home.os_name, architecture=home.architecture)
                manifest = record(path/'manifest.json')
                for member in manifest['inventory']:
                    if member['path'] in ('native/colvia-notice.exe', 'native/colvia.exe'):
                        receiver_hashes.add(member['sha256'])
                    claim(path/member['path'], member['sha256'])
    completed_repairs = set()
    for area in sorted(areas):
        if area in retirement_areas:
            continue
        files.private_directory(area)
        if saved_plan_directory(area.name):
            path = area / 'plan.json'
            raw = files.read(path, CONNECT_PLAN_LIMIT)
            check_saved_plan(area.name, raw)
            claim(path, hashlib.sha256(raw).hexdigest())
            continue
        from .staging import StagingAttempt

        first = area / 'prepared.json'
        release = area / 'release.json'
        if not present(release) and not present(first):
            StagingAttempt(home, area).claim_empty_update_intent(claim)
        else:
            rec = record(release if present(release) else first)
            if 'download' in rec:
                StagingAttempt(home, area).claim_prepared_markers(claim)
                pointer = rec['target']
                if pointer['slot'] not in retired_slots and pointer['slot'] not in parked:
                    pointers[pointer['slot']] = pointer
                if rec['download'].get('staged') is not None and area.name not in retired_archives:
                    claim(area / 'release.zip', rec['download']['sha256'])
            if present(first):
                prepared = record(first)
                if 'effects' in prepared:
                    effect = prepared['effects']
                    op = effect['application']
                    require(area.name in (op+'-entry', op+'-notice-app') and
                            logical_path(op) == op and '/' not in op, 'purge-operation-changed')
                    complete = record(area/'completed.json')
                    require(complete['target'] == prepared['target'], 'purge-operation-changed')
                    known_regular(area/'effect.lock', b'')
                    stage = area/'effects'/op
                    claim(stage)
                    for index, item in enumerate(effect['items']):
                        for suffix, key, state in (('original','evacuated_name','pre'),('post','post_name','post')):
                            name = f'{index:06d}.{suffix}'
                            require(item[key] == name, 'purge-effect-path-changed')
                            path = stage/name
                            if present(path):
                                require(item[state] is not None, 'purge-unclaimed-effect')
                                claim(path, item[state]['sha256'])
                for backup in prepared.get('backups', []):
                    destination = Path(backup['destination'])
                    require(destination.parent == root/'backups'/area.name and
                            destination.name in {p+'.colvia-export' for p in projects},
                            'purge-backup-path-changed')
                    project = destination.stem
                    scratch = area/project
                    from .backup_retention import claim_retirement
                    if claim_retirement(files, area, project, prepared, backup, destination, claim):
                        continue
                    windows_audit = None
                    if home.os_name == 'windows' and present(scratch):
                        files.private_directory(scratch)
                        matches = [node for node in scratch.iterdir() if re.fullmatch(r'a-[a-f0-9]{16}\.db', node.name)]
                        require(len(matches) <= 1, 'purge-backup-audit-changed')
                        if matches:
                            windows_audit = matches[0]
                    stamp = _verify_recorded_backup(files, destination, backup, windows_audit)
                    claim(destination)
                    if stamp is not None:
                        claim(windows_audit, stamp['sha256'])
                    from ..backup_service import backup_audit_paths
                    compact, legacy = backup_audit_paths(scratch, area.name+'-'+project)
                    paths = (compact, legacy) if home.os_name == 'macos' else (legacy,)
                    audits = [path for path in paths if present(path)]
                    require(len(audits) <= 1, 'purge-backup-audit-changed')
                    if audits:
                        audit, = audits
                        before = fingerprint(files, audit)
                        try:
                            with closing(sqlite3.connect(audit.as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
                                db.execute('PRAGMA trusted_schema=OFF')
                                tables = {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
                                require(tables in ({'nodes','edges','ready'}, {'nodes','edges','ready','map_checks'}) and
                                        db.execute('SELECT count(*) FROM nodes').fetchone()[0] == backup['manifest']['objects']
                                        and db.execute('SELECT 1 FROM nodes WHERE digest=? AND kind=?',
                                                       (backup['root']['sha256'], 'state.root')).fetchone(),
                                        'purge-backup-audit-changed')
                        except sqlite3.Error as error:
                            raise RecordError('purge-backup-audit-changed') from error
                        claim(audit, before['sha256'])
                if present(root/'backups'/area.name) and 'backups' in prepared:
                    claim(root/'backups'/area.name)
                for p in projects:
                    if present(area/p) and 'backups' in prepared:
                        claim(area/p)
            for n in ('started.json','completed.json','install-intent.json','download-intent.json','intent.json','publication.json'):
                path = area/n
                if present(path):
                    info = record(path)
                    if n == 'publication.json':
                        stage = area/info['stage']
                        from .initial_home import matches_home
                        require(stage.parent == area, 'purge-publication-changed')
                        if not matches_home(files,stage,info['stage_identity']):
                            require(previous_home is not None and info['home'] == previous_home and
                                    info['stage_identity'] == [previous_home[0],files.directory_identity(stage)[1]],
                                    'purge-publication-changed')
                        claim(stage)
        if present(area/'intent.json') and present(area/'completed.json'):
            intent = decode_canonical(files.read(area/'intent.json', LIMIT))
            if intent.get('replacement') is True or intent.get('recovery') is True:
                done = decode_canonical(files.read(area/'completed.json', LIMIT))
                target = intent['target']
                require(intent['operation'] == area.name and intent['version'] == done['version'] == 1 and
                        done['selection']['selected'] == target, 'purge-repair-record-changed')
                completed_repairs.add((intent['selection_sha256'], target['slot'],
                                       target['manifest_sha256'], intent['replacement'] is True))
        for name in ('connect.json', 'detach.json'):
            path = area/name
            if present(path):
                info = record(path)
                require(info['operation'] == area.name, 'purge-operation-changed')
        if area.name.startswith('notice-') and present(area/'intent.json'):
            receipt = record(area/'intent.json')
            require(receipt['operation'] == area.name, 'purge-notice-changed')
            record(area/'completed.json')
    from .release_cleanup import _pointer
    for path in (root/'runtime').glob('repair-*.json'):
        body = files.read(path, LIMIT)
        value = decode_canonical(body)
        require(path.name == 'repair-'+hashlib.sha256(body).hexdigest()+'.json' and
                type(value) is dict and set(value) in ({'version', 'before', 'target'},
                    {'version', 'before', 'target', 'kind'}) and value['version'] == 1 and
                value.get('kind') in (None, 'authenticated-replacement'), 'purge-repair-record-changed')
        target = _pointer(value['target'])
        prior = hashlib.sha256(canonical_bytes(value['before'])).hexdigest()
        require((prior, target['slot'], target['manifest_sha256'],
                 value.get('kind') == 'authenticated-replacement') in completed_repairs,
                'purge-repair-record-changed')
        claim(path, hashlib.sha256(body).hexdigest())
    for pointer in pointers.values():
        with removal_item('runtime/slots/'+pointer['slot']):
            slot = home.slots.verify(pointer)
        folder = home.slots.root/'slots'/slot.slot
        manifest = record(folder/'manifest.json')
        for item in manifest['inventory']:
            if item['path'] in ('native/colvia-notice.exe', 'native/colvia.exe'):
                receiver_hashes.add(item['sha256'])
            claim(folder/item['path'], item['sha256'])
        if pointer == selection['selected']:
            config = configuration(files, folder)
            native = files.read(folder/config['native_entry'], 64*1024*1024)
            _, entries = InitialFiles(home, slot.slot, pointer, native).expected()
            for name, (content, _) in entries.items():
                known_regular(root/name, content)
    # These exact private destinations belong to ProtectedTools. User
    # environment variables and external vendor installation paths do not
    # participate in their discovery.
    for name in sorted({PROTECTED_TOOL_CACHE, *DEDICATED_PROVIDER_HOMES}):
        directory = root/name
        if not present(directory):
            continue
        with removal_item(name):
            if not hasattr(files,'api'):
                _movable(directory.lstat())
            identity = files.directory_identity(directory)
            volume = claim(directory)['identity'][0]
            pending = list(directory.iterdir())
            while pending:
                child = pending.pop()
                kind = None
                inherited = False
                if name in DEDICATED_PROVIDER_HOMES:
                    st = child.lstat()
                    if not hasattr(files,'api'):
                        _movable(st)
                    attrs = getattr(st, 'st_file_attributes', 0)
                    if stat.S_ISLNK(st.st_mode) or attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                        kind = 'provider-link'
                    elif stat.S_ISDIR(st.st_mode):
                        inherited = True
                    elif attrs & stat.FILE_ATTRIBUTE_READONLY:
                        kind = 'provider-read-only'
                node = claim(child, kind=kind, provider_directory=inherited)
                require(node['identity'][0] == volume,'purge-protected-tool-volume-changed')
                if node['kind'] == 'directory':
                    pending.extend(child.iterdir())
            require(files.directory_identity(directory) == identity,'purge-account-item-changed')
    tools = root/'notification-tools'
    if present(tools):
        claim(tools)
        from ..platforms.windows_brand import NOTICE_ICON, NOTICE_ICON_SHA256

        for path in tools.iterdir():
            if home.os_name == 'windows' and path.name == NOTICE_ICON:
                claim(path, NOTICE_ICON_SHA256)
            else:
                if path.suffix.lower() != '.exe':
                    continue
                require(path.suffix == '.exe' and path.stem in receiver_hashes, 'purge-unclaimed-notice-tool')
                claim(path, path.stem)
    return allowed


def _additional(root, files, path, volume):
    """Bind a local item to this preview, never to a product-wide allowlist."""
    parts = path.relative_to(root).parts
    name = '/'.join(parts)
    error = 'purge-unclaimed-account-item'
    logical_path(name)
    # Private payloads, interrupted transactions and unverified database
    # generations must not become eligible just because their proof is absent.
    if parts[0] == 'authorities' and len(parts) >= 3:
        require(parts[2] not in ('pseudonym-work','lifecycle','pending.json'), error)
        require(parts[2] not in ('active.json','lifecycle.lock','effect.lock','detach.lock'), error)
        if parts[2] == 'stores':
            require(len(parts) > 3 and not any(p.lower().startswith('state.sqlite3') for p in parts[3:]), error)
    require(not parts[0].startswith('.purge-'), error)
    if parts[0] == 'backups':
        require(not name.endswith(('.colvia-export','.sqlite3','.db')), error)
    if parts[0] == 'trust':
        require(not name.endswith('.json'), error)
    st = path.lstat()
    directory = stat.S_ISDIR(st.st_mode)
    require(directory or stat.S_ISREG(st.st_mode), error)
    if hasattr(files,'api'):
        attrs = st.st_file_attributes
        require(not (attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT) and
                (directory or not attrs & stat.FILE_ATTRIBUTE_READONLY), error)
    else:
        require(not getattr(st,'st_flags',0) & (stat.UF_IMMUTABLE | stat.SF_IMMUTABLE |
                stat.UF_APPEND | stat.SF_APPEND) and (not directory or st.st_mode & 0o700 == 0o700), error)
    # The existing inherited-directory check still requires the current owner,
    # an owner-only Windows DACL or a POSIX directory not writable by others.
    hint = dict(additional=True, provider_directory=directory)
    node = fingerprint(files, path, hint)
    require(node['identity'][0] == volume and (node['kind'] == 'directory') == directory, error)
    return node


def check_tree(root, files, approved, *, partial=False, collect=False, resume=False):
    """Discover extras only while computing a preview or reproducing its digest."""
    require(not (partial and collect), 'purge-review-changed')
    with removal_item('.',root):
        if hasattr(files, 'api'):
            require(not root.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY, 'purge-read-only-file')
        else:
            _movable(root.lstat())
    volume = fingerprint(files, root)['identity'][0] if collect else None
    remaining = {}
    pending = [root]
    while pending:
        directory = pending.pop()
        with removal_item(directory.relative_to(root).as_posix(),root):
            children = list(directory.iterdir())
        for path in children:
            name = path.relative_to(root).as_posix()
            with removal_item(name,root):
                if hasattr(files, 'api'):
                    attrs = path.lstat().st_file_attributes
                    require(not attrs & stat.FILE_ATTRIBUTE_READONLY
                            or approved.get(name, {}).get('read_only'), 'purge-read-only-file')
                if name in approved:
                    node = fingerprint(files, path, approved[name])
                    require(node == approved[name], 'purge-account-item-changed')
                else:
                    require(collect, 'purge-unclaimed-account-item')
                    node = _additional(root, files, path, volume)
                remaining[name] = node
                if node['kind'] == 'directory':
                    pending.append(path)
    # Once approved.json exists, a resume may only shrink the set of
    # additional items. New or changed entries still fail above.
    if not partial:
        for missing in approved.keys() - remaining.keys():
            with removal_item(missing,root):
                require(resume and approved[missing].get('additional'), 'purge-account-item-missing')
    return remaining
