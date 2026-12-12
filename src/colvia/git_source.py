"""Source continuity for installed Git before a new managed Work."""

from contextlib import ExitStack, contextmanager
from pathlib import Path
from subprocess import TimeoutExpired
import os
import sys

from .adapters.git import inspect_executable
from .codec import RecordError, require

_APPLE_GIT = {
    Path('/Library/Developer/CommandLineTools/usr/bin/git'): 'apple-command-line-tools',
    Path('/Applications/Xcode.app/Contents/Developer/usr/bin/git'): 'apple-xcode',
}
_WINDOWS_PUBLISHER = 'CN=Johannes Schindelin, O=Johannes Schindelin, L=Bruehl, C=DE'
_SOURCE_ERROR = 'managed-git-source-unverified'
GIT_PROVIDERS = frozenset((*_APPLE_GIT.values(), 'git-for-windows'))


def _windows_source(stack, path, stamp, sha256):
    from .platforms.windows_observation import Observer
    from .protected_tools import _windows_sign_details

    install_roots = [Path(os.environ[key]) / suffix for key, suffix in
                     (('LOCALAPPDATA', 'Programs/Git'), ('ProgramFiles', 'Git')) if os.environ.get(key)]
    for root in install_roots:
        if path.parent.parent != root or path.name.casefold() != 'git.exe':
            continue
        if path.parent.name.casefold() not in ('cmd', 'bin'):
            continue
        candidates = [root / family / 'bin/git.exe' for family in ('ucrt64', 'mingw64', 'clangarm64')]
        native = [candidate for candidate in candidates if os.path.lexists(candidate)]
        require(len(native) == 1, _SOURCE_ERROR)
        observer = Observer()
        observed = stack.enter_context(observer.opened_git_executable(path))
        require(observed == (stamp, sha256), _SOURCE_ERROR)
        native_stamp, native_sha256 = stack.enter_context(observer.opened_git_executable(native[0]))
        require(native_stamp.size > 0 and native_sha256 != sha256, _SOURCE_ERROR)
        versions = [_windows_sign_details(image, None, version=True, publisher=_WINDOWS_PUBLISHER)
                    for image in (path, native[0])]
        require(versions[0] and versions[0] == versions[1], _SOURCE_ERROR)
        return 'git-for-windows'
    return None


@contextmanager
def observe_git_source(path, stamp, sha256):
    """Hold a recognized source while the caller validates and publishes Git."""
    with ExitStack() as stack:
        provider = None
        try:
            if sys.platform == 'win32':
                provider = _windows_source(stack, path, stamp, sha256)
            elif sys.platform == 'darwin' and path in _APPLE_GIT:
                from .protected_tools import _mac_sign

                _mac_sign(path, 'anchor apple and identifier "com.apple.git"')
                provider = _APPLE_GIT[path]
            if provider is not None:
                require(inspect_executable(path) == (path, stamp, sha256), _SOURCE_ERROR)
        except (OSError, RecordError, TimeoutExpired):
            provider = None
        yield provider
        if provider is not None:
            require(inspect_executable(path) == (path, stamp, sha256), _SOURCE_ERROR)
