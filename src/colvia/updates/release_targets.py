"""Select a signed channel without rewriting an installed trust configuration.

The legacy name stays on the bridge. Both names resolve to a single local
object on the bridge. A newer release has its own signed delivery policy.
"""
import re

from ..codec import require
from .package import descriptor

_BRIDGE = (0, 7, 2)
_NAME = re.compile(r'colvia-(macos-arm64|windows-(?:x64|arm64))\.zip')
_VERSION = re.compile(r'(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}')
_POLICY = 'colvia_delivery'
_ERROR = 'update-channel-inconsistent'


def latest_name(ordinary):
    """Unrelated repositories and already-pinned operation names stay exact."""
    return 'release-' + ordinary if _NAME.fullmatch(ordinary) else ordinary


def _version(value):
    require(type(value) is str and _VERSION.fullmatch(value), _ERROR)
    return tuple(map(int, value.split('.')))


def install_path(ordinary, release):
    if _NAME.fullmatch(ordinary) and _version(release) > _BRIDGE:
        return latest_name(ordinary)
    return ordinary


def _identity(item, platform, channel):
    digest = item.hashes.get('sha256')
    require(type(item.length) is int and 0 < item.length < 2**31 and
            set(item.hashes) == {'sha256'} and type(digest) is str and
            re.fullmatch('[a-f0-9]{64}', digest), _ERROR)
    system, arch = platform.split('-')
    fields = item.unrecognized_fields
    data = descriptor(fields.get('custom'), channel=channel, os_name=system, architecture=arch)
    return item.length, digest, data


def _check_pair(trusted, ordinary):
    entries = trusted.targets.targets
    platform = _NAME.fullmatch(ordinary)[1]
    current = latest_name(ordinary)
    require(trusted.root.consistent_snapshot and ordinary in entries and current in entries, _ERROR)
    old, new = entries[ordinary], entries[current]
    require(old.path == ordinary and new.path == current and _POLICY not in old.unrecognized_fields, _ERROR)
    custom = old.unrecognized_fields.get('custom')
    require(type(custom) is dict and type(custom.get('colvia')) is dict, _ERROR)
    channel = custom['colvia'].get('channel')
    baseline = _identity(old, platform, channel)
    active = _identity(new, platform, channel)
    require(_version(baseline[2]['release']) == _BRIDGE, _ERROR)
    if active == baseline:
        require(_POLICY not in new.unrecognized_fields, _ERROR)
    else:
        require(_version(active[2]['release']) > _BRIDGE and
                active[2]['sequence'] > baseline[2]['sequence'] and
                active[1] != baseline[1] and
                active[2]['manifest_sha256'] != baseline[2]['manifest_sha256'], _ERROR)
        from .delivery import validate_delivery
        validate_delivery(new.unrecognized_fields.get(_POLICY))
    return baseline, active


def validate_target(trusted, name, item):
    """Check fresh, renewed and cached targets before staging or activation."""
    fields = item.unrecognized_fields
    if name.startswith('release-colvia-'):
        ordinary = name[len('release-'):]
        require(_NAME.fullmatch(ordinary), _ERROR)
        _check_pair(trusted, ordinary)
    elif _NAME.fullmatch(name):
        # A legacy-only metadata cache can predate the transition.
        require(_POLICY not in fields, _ERROR)
        if latest_name(name) in trusted.targets.targets:
            _check_pair(trusted, name)
    elif name.startswith('winget-') and '-colvia-windows-' in name:
        release, _, suffix = name[len('winget-'):].partition('-colvia-')
        ordinary = 'colvia-' + suffix
        match = _NAME.fullmatch(ordinary)
        require(match, _ERROR)
        version = _version(release)
        if version < _BRIDGE:
            require(_POLICY not in fields, _ERROR)
        else:
            baseline, active = _check_pair(trusted, ordinary)
            exact = _identity(item, match[1], baseline[2]['channel'])
            require(exact[2]['release'] == release, _ERROR)
            if version == _BRIDGE:
                require(exact == baseline and _POLICY not in fields, _ERROR)
            else:
                from .delivery import validate_delivery
                validate_delivery(fields.get(_POLICY))
                if version == _version(active[2]['release']):
                    require(exact == active and fields[_POLICY] ==
                            trusted.targets.targets[latest_name(ordinary)].unrecognized_fields[_POLICY], _ERROR)
                else:
                    require(version < _version(active[2]['release']) and
                            baseline[2]['sequence'] < exact[2]['sequence'] < active[2]['sequence'], _ERROR)
    else:
        require(_POLICY not in fields, _ERROR)
    return item


def bundle_chunks(fetcher, trusted, item, name, base, cancelled):
    """Use the current top-level signature. Never persist a storage URL."""
    policy = item.unrecognized_fields.get(_POLICY)
    if policy is not None:
        transport = getattr(type(fetcher), 'fetch_release', None)
        require(transport is not None, 'update-release-transport-unavailable')
        return transport(fetcher, policy, length=item.length, cancelled=cancelled)
    if name.startswith('release-colvia-'):
        name = name[len('release-'):]
    if trusted.root.consistent_snapshot:
        parent, sep, filename = name.rpartition('/')
        name = parent + sep + item.hashes['sha256'] + '.' + filename
    url = base + name
    transport = getattr(type(fetcher), 'fetch_target', None)
    return (transport(fetcher, url, length=item.length, cancelled=cancelled)
            if transport is not None else fetcher.fetch(url))
