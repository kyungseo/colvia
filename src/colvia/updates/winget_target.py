"""Versioned names for the first install of a Windows catalog package.

The signed logical name survives interruption. Only the download URL uses the
physical, content-addressed file shared with the ordinary update channel.
"""
import re

from ..codec import require
from .package import descriptor
from .delivery import MAX_RELEASE_BYTES
from .release_targets import install_path
from .trust import Trust


_UNAVAILABLE = 'winget-exact-signed-target-unavailable'
_VERSION = re.compile(r'(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}')


def install_name(pin):
    require(type(pin) is dict and set(pin) == {
        'name', 'length', 'sha256', 'channel', 'architecture', 'descriptor'
    }, _UNAVAILABLE)
    arch = pin['architecture']
    require(arch in ('x64', 'arm64') and pin['name'] == f'colvia-windows-{arch}.zip'
            and type(pin['length']) is int and 0 < pin['length'] <= MAX_RELEASE_BYTES
            and type(pin['sha256']) is str and re.fullmatch('[0-9a-f]{64}', pin['sha256']), _UNAVAILABLE)
    signed = descriptor({'colvia': pin['descriptor']}, channel=pin['channel'],
                        os_name='windows', architecture=arch)
    release = signed['release']
    require(_VERSION.fullmatch(release) and tuple(map(int, release.split('.'))) >= (0, 7, 1),
            _UNAVAILABLE)
    return f"winget-{release}-{pin['name']}"


def require_target(expected, name, length, sha256, custom):
    signed = descriptor(custom, channel=expected['channel'], os_name='windows',
                        architecture=expected['architecture'])
    require((name, length, sha256, signed) ==
            (expected['name'], expected['length'], expected['sha256'], expected['descriptor']),
            _UNAVAILABLE)


def pinned_trust(expected, *, initial=True):
    """Bind both new downloads and offline activation to the exact setup bytes."""
    alias = install_name(expected)
    target_name = alias if initial else install_path(expected['name'], expected['descriptor']['release'])

    class PinnedTrust(Trust):
        initial_pin = expected if initial else None
        initial_name = alias if initial else None

        def _check(self, target, info):
            require(target == target_name and info.path == target and
                    info.hashes == {'sha256': expected['sha256']}, _UNAVAILABLE)
            require_target(expected, expected['name'], info.length, info.hashes['sha256'],
                           info.unrecognized_fields.get('custom'))
            return info

        def _target_info(self, updater, target, max_bytes):
            # Do not search delegations or fall back to a different release.
            trusted = updater._trusted_set
            require(target == target_name and trusted.root.consistent_snapshot
                    and target in trusted.targets.targets, _UNAVAILABLE)
            return self._check(target, super()._target_info(updater, target, max_bytes))

        def _download_name(self, target, info):
            self._check(target, info)
            return expected['name']

        def _cached_info(self, trusted, target):
            require(trusted.root.consistent_snapshot, _UNAVAILABLE)
            return self._check(target, super()._cached_info(trusted, target))

    return PinnedTrust
