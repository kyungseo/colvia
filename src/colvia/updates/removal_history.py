"""Verified receipts and product-file locations from a finished record-preserving removal."""
from dataclasses import dataclass
from hashlib import sha256
import re

from ..codec import METADATA_LIMIT, canonical_bytes, decode_canonical, require
from ..platforms.owned_install_files import present
from .uninstall import Uninstall


@dataclass(frozen=True)
class ClosedRemoval:
    operation: str
    plan: dict
    records: tuple
    reinstall: str | None


def closed_removals(home, areas):
    """Bind the original removal to a committed reinstall or restore."""
    files = home.files
    for area in areas:
        replace = area / 'reinstall-complete.json'
        restore = area / 'restore-removal-complete.json'
        if not (present(replace) or present(restore)):
            continue
        require(not (present(replace) and present(restore)), 'uninstall-history-changed')
        reinstated = present(replace)
        complete = replace if reinstated else restore
        marker = files.read(complete, METADATA_LIMIT)
        _, recorded, value = Uninstall(home)._read_record(marker)
        require(recorded == area, 'uninstall-history-changed')
        all_records = [area / 'uninstall-intent.json', complete]
        removed = area / 'uninstall-complete.json'
        if reinstated or present(removed):
            done = canonical_bytes(dict(version=1, intent_sha256=sha256(marker).hexdigest()))
            require(files.read(removed) == done, 'uninstall-history-changed')
            all_records.append(removed)
        operation = None
        if reinstated:
            claim = area / 'reinstall-intent.json'
            binding = sha256(marker).hexdigest()
            data = decode_canonical(files.read(claim))
            operation = data['operation']
            require(re.fullmatch(r'reinstall-[a-f0-9]{32}', operation) and
                    data == dict(version=1, binding=binding, operation=operation),
                    'uninstall-history-changed')
            release = decode_canonical(files.read(area.parent / operation / 'release.json', METADATA_LIMIT))
            require(release.get('uninstall') == binding and release.get('replacement') is True and
                    release.get('operation') == operation and release.get('before') == value['plan']['selected'],
                    'uninstall-history-changed')
            all_records.append(claim)
        else:
            claim = area / 'restore-removal.json'
            require(files.read(claim) == marker, 'uninstall-history-changed')
            all_records.append(claim)
            require(not any((area / 'retired').iterdir()), 'uninstall-history-changed')
        yield ClosedRemoval(area.name, value['plan'], tuple(all_records), operation)


def retired_slots(home, areas=None):
    """The operation and numeric location are authenticated by the removal receipt."""
    paths = {}
    if areas is None:
        areas = (home.root / 'operations').iterdir()
    for history in closed_removals(home, areas):
        if history.reinstall is None:
            continue
        for index, node in enumerate(history.plan['nodes']):
            if 'slot' in node:
                pointer = node['slot']
                require(pointer['slot'] not in paths, 'uninstall-history-changed')
                paths[pointer['slot']] = (history, index, node)
    return paths
