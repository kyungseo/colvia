"""A new installer can cross the fixed target after an older manager recovers.

The signed target and the selection are bound again inside normal preparation.
No anchor, counters, home configuration or history come from the setup seed.
"""
from contextlib import ExitStack
import uuid

from ..codec import require
from ..platforms.owned_install_files import present
from .fetch import https_fetcher
from .initial_home import initial_target, require_initial_completion
from .package import descriptor
from .release import ReleaseUpdate, require_release_completion
from .release_cleanup import ReleaseCleanup
from .release_targets import install_path, latest_name, validate_target
from .trust import Trust, updater_factory
from .winget_target import install_name, require_target


def preflight_install(trust_type, config, slot, anchor, fetcher, stage):
    """A newly visible release asset may precede its channel publication.

    Check that exact target before claiming a new installation. The normal
    persistent verifier must still authenticate it during installation.
    """
    ordinary = config['target']
    if latest_name(ordinary) == ordinary:
        return
    pin = getattr(trust_type, 'initial_pin', None)
    release = pin['descriptor']['release'] if pin is not None else slot.release
    if release != '0.7.2' and install_path(ordinary, release) == ordinary:
        return
    cache = stage / '.initial-lookup'
    require(not present(cache), 'installation-preflight-unavailable')
    probe = updater_factory(transient=True, metadata_dir=str(cache),
                            metadata_base_url=config['metadata_url'], target_base_url=config['target_url'],
                            fetcher=fetcher, bootstrap=anchor)
    probe.refresh()
    trusted = probe._trusted_set
    name = initial_target(trust_type, config)
    require(latest_name(ordinary) in trusted.targets.targets and name in trusted.targets.targets,
            'installation-target-not-published')
    item = validate_target(trusted, name, trusted.targets.targets[name])
    if pin is not None:
        require(name == install_name(pin), 'installation-release-description-changed')
        require_target(pin, ordinary, item.length, item.hashes['sha256'], item.unrecognized_fields['custom'])
    else:
        system, arch = ordinary.removeprefix('colvia-').removesuffix('.zip').split('-')
        info = descriptor(item.unrecognized_fields['custom'], channel=config['channel'],
                          os_name=system, architecture=arch)
        require((info['release'], info['sequence'], info['manifest_sha256']) ==
                (release, slot.sequence, slot.manifest_sha256), 'installation-release-description-changed')


def upgrade_existing(home, expected):
    """Use a newer Windows setup's manager with the existing home's TUF root.

    This entry is for an old manager that cannot see beyond the bridge.
    An installer cannot replay the bridge after recovery or choose a different
    build of the requested release.
    """
    from ..manager_entry import update_configuration
    from .windows_package import paths

    install_name(expected)
    config = update_configuration(home)
    ordinary = config['target']
    signed = expected['descriptor']
    name = latest_name(ordinary)
    require(home.os_name == 'windows' and home.architecture == expected['architecture']
            and config['channel'] == expected['channel'] and ordinary == expected['name']
            and name != ordinary and name == install_path(ordinary, signed['release']),
            'installation-channel-changed')
    target = dict(path=name, length=expected['length'], sha256=expected['sha256'], custom={'colvia': signed})
    with ExitStack() as stack:
        package = paths(home.root)[0]
        if present(package):
            home.files.private_directory(package)
            stack.enter_context(home.files.empty_lock(package/'update.lock'))
        _, state = home.slots.selection()
        selected = state['selected']
        current = home.slots.verify(selected)
        require(current.release in ('0.7.0', '0.7.1') and signed['sequence'] > state['high_sequence'],
                'runtime-sequence-rollback')
        require_initial_completion(home, selected)
        require_release_completion(home, selected)
        fetcher = https_fetcher(metadata_url=config['metadata_url'], target_url=config['target_url'])
        stack.callback(fetcher.close)
        trust = Trust(home.root/'trust', metadata_url=config['metadata_url'],
                      target_url=config['target_url'], fetcher=fetcher, files=home.files)
        service = ReleaseUpdate(home, trust, channel=config['channel'])
        approval = service._expectation(state, target)
        require(service.check(name).get('expected') == approval, 'release-update-approval-changed')
        operation = 'update-' + uuid.uuid4().hex
        review = None
        try:
            review = service.prepare(operation=operation, target=name, expected=approval)
            result = service.apply(operation=operation, receipt=review['receipt'])
        except Exception as error:
            error.operation = operation
            if review is not None:
                error.prepared_receipt = review['receipt']
            raise
    require(result['state'] == 'updated', 'release-update-approval-changed')
    ReleaseCleanup(home).finish_update(operation, result)
    return result


def _bridge_download(files, stage, slot, config, system, architecture):
    """Identify the exact bridge from the installer, independent of old slot health."""
    from hashlib import file_digest
    from .trust import MAX_RELEASE_BYTES

    files.private_directory(stage.parent)
    with files.read_stream(stage.parent / 'bundle.zip', MAX_RELEASE_BYTES) as stream:
        checksum = file_digest(stream, 'sha256').hexdigest()
        length = stream.seek(0, 2)
    info = dict(version=1, channel=config['channel'], os=system, architecture=architecture,
                manifest_sha256=slot.manifest_sha256, sequence=slot.sequence, release=slot.release)
    return dict(path=config['target'], length=length, sha256=checksum, custom={'colvia': info})


def after_recovery(root, stage, digest, *, release, resume_operation=None, receipt=None,
                   announce=lambda *_: None, checkpoint=lambda _: None):
    """Advance an installation that recovered from the bridge to a legacy manager.

    Only the explicitly named newer release may be selected. The caller's
    bootstrap archive proves the old transition, never the next release.
    """
    from pathlib import Path
    import re
    from ..codec import decode_canonical
    from ..managed_entry import current_platform, process_runtime
    from ..management import ManagerHome
    from ..manager_entry import update_configuration
    from ..storage.files import platform_files
    from .installation import configuration
    from .recovered_reinstall import require_recovered_download
    from .release import inspect_release
    from .slots import verify_payload

    changed = 'release-update-approval-changed'
    require((receipt is None and resume_operation is None) or
            (type(resume_operation) is str and re.fullmatch('update-[0-9a-f]{32}', resume_operation)
             and type(receipt) is str and re.fullmatch('[0-9a-f]{64}', receipt)), 'release-review-changed')
    system, arch = current_platform()
    files = platform_files()
    root, stage = Path(root), Path(stage)
    require(root.is_absolute() and stage.is_absolute(), 'installation-absolute-path-required')
    slot = verify_payload(stage, 'bootstrap', digest, os_name=system, architecture=arch, files=files)
    manifest = decode_canonical(files.read(stage/'manifest.json', 4*1024*1024))
    require(process_runtime() == (slot.python, manifest['python_version'], manifest['sqlite_version']),
            'dedicated-runtime-mismatch')
    require(slot.release == '0.7.2', changed)
    home = ManagerHome(root, os_name=system, architecture=arch, files=files)
    config = update_configuration(home)
    packaged = configuration(files, stage)
    require(all(packaged[key] == value for key, value in config.items()), 'installation-channel-changed')
    ordinary = config['target']
    name = latest_name(ordinary)
    require(name != ordinary and name == install_path(ordinary, release), changed)
    original = _bridge_download(files, stage, slot, config, system, arch)
    operation = resume_operation or 'update-' + uuid.uuid4().hex
    with ExitStack() as stack:
        if system == 'windows':
            from .windows_package import paths
            package = paths(root)[0]
            if present(package):
                files.private_directory(package)
                stack.enter_context(files.empty_lock(package/'update.lock'))
        fetcher = https_fetcher(metadata_url=config['metadata_url'], target_url=config['target_url'])
        stack.callback(fetcher.close)
        trust = Trust(root/'trust', metadata_url=config['metadata_url'], target_url=config['target_url'],
                      fetcher=fetcher, files=files)
        service = ReleaseUpdate(home, trust, channel=config['channel'])
        if resume_operation:
            plan, actual = service._read(operation)
            require(actual == receipt, 'release-review-changed')
            info = descriptor(plan['download']['custom'], channel=config['channel'],
                              os_name=system, architecture=arch)
            require(plan['replacement'] is False and plan['unchanged'] is False and 'uninstall' not in plan
                    and plan['download']['path'] == name and info['release'] == release
                    and info['sequence'] > slot.sequence and plan['target']['slot'] == operation
                    and plan['target']['manifest_sha256'] == info['manifest_sha256'], changed)
            before = plan['before']
        else:
            before = home.slots.selection()[1]
        prior = before['selected']
        old = home.slots.verify(prior)
        require(old.release in ('0.7.0', '0.7.1') and before['recovery'] is None and
                old.sequence < before['high_sequence'] == slot.sequence, 'runtime-sequence-rollback')
        require_initial_completion(home, prior)
        require_release_completion(home, prior)
        require_recovered_download(home, before, original, slot)
        announce(home, operation, None)
        try:
            if resume_operation:
                result = service.resume(operation=operation, receipt=receipt, checkpoint=checkpoint)
            else:
                offer = service.check(name)
                require(offer['state'] == 'available' and offer['candidate']['release'] == release and
                        offer['candidate']['sequence'] > before['high_sequence'] and
                        home.slots.selection()[1] == before, changed)
                review = service.prepare(operation=operation, target=name, expected=offer['expected'])
                receipt = review['receipt']
                announce(home, operation, receipt)
                result = service.apply(operation=operation, receipt=receipt, checkpoint=checkpoint)
            proof = inspect_release(home, operation)
            require(result['state'] == proof['state'] == 'updated' and proof['receipt'] == receipt
                    and proof['selected'] is True, changed)
        except Exception as error:
            error.operation = operation
            if receipt is not None:
                error.prepared_receipt = receipt
            raise
    ReleaseCleanup(home).finish_update(operation, result)
    if 'completion' in proof:
        result['completion'] = proof['completion']
    return dict(result, operation=operation, receipt=receipt)
