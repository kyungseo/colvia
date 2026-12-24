"""Source continuity and executable guards for registered Git."""

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from subprocess import TimeoutExpired
import sys

from .platforms.owned_install_files import present
from .adapters.git import inspect_executable
from .codec import RecordError, require

_APPLE_GIT = {
    Path('/Library/Developer/CommandLineTools/usr/bin/git'): 'apple-command-line-tools',
    Path('/Applications/Xcode.app/Contents/Developer/usr/bin/git'): 'apple-xcode',
}
_WINDOWS_PUBLISHER = 'CN=Johannes Schindelin, O=Johannes Schindelin, L=Bruehl, C=DE'
_SOURCE_ERROR = 'managed-git-source-unverified'
_SIGNATURE_ERROR = 'managed-git-signature-invalid'
GIT_PROVIDERS = frozenset((*_APPLE_GIT.values(), 'git-for-windows'))


@dataclass(frozen=True)
class GitSource:
    provider: str
    native: Path | None = None
    native_pin: tuple | None = None

    @contextmanager
    def guard(self):
        if self.native is None:
            yield
            return
        from .platforms.windows_observation import Observer

        with Observer().opened_git_executable(self.native) as observed:
            require(observed == self.native_pin, 'git-executable-changed')
            yield

def _signed_details(check, *args, **kwargs):
    try:
        return check(*args, **kwargs)
    except (OSError, RecordError, TimeoutExpired) as error:
        if isinstance(error, RecordError) and error.code == 'protected-tool-host-trust-unavailable':
            raise RecordError('managed-git-host-trust-unavailable') from error
        if (isinstance(error, (OSError, TimeoutExpired)) or
                error.code == 'protected-tool-trust-unavailable'):
            raise RecordError('managed-git-trust-unavailable') from error
        raise RecordError(_SIGNATURE_ERROR) from error


def _windows_install_roots():
    """The host installation can differ from a packaged process's environment."""
    from .platforms.windows_paths import local_appdata, program_files

    unavailable = False
    for lookup, suffix in ((program_files, 'Git'), (local_appdata, 'Programs/Git')):
        try:
            base = lookup()
        except (OSError, RecordError):
            unavailable = True
            continue
        yield Path(base) / suffix
    if unavailable:
        raise RecordError('managed-git-trust-unavailable')


def _windows_source(stack, path, stamp, sha256):
    from .platforms.windows_observation import Observer
    from .protected_tools import _windows_sign_details

    for root in _windows_install_roots():
        if path.parent.parent != root or path.name.casefold() != 'git.exe':
            continue
        if path.parent.name.casefold() not in ('cmd', 'bin'):
            continue
        candidates = [root / family / 'bin/git.exe' for family in ('ucrt64', 'mingw64', 'clangarm64')]
        native = [candidate for candidate in candidates if present(candidate)]
        require(len(native) == 1, _SOURCE_ERROR)
        observer = Observer()
        observed = stack.enter_context(observer.opened_git_executable(path))
        require(observed == (stamp, sha256), 'git-executable-changed')
        native_pin = stack.enter_context(observer.opened_git_executable(native[0]))
        require(native_pin[0].size > 0 and native_pin[1] != sha256, _SOURCE_ERROR)
        versions = [_signed_details(_windows_sign_details, image, None, version=True,
                                    publisher=_WINDOWS_PUBLISHER)
                    for image in (path, native[0])]
        require(versions[0] and versions[0] == versions[1], 'managed-git-version-unsupported')
        return GitSource('git-for-windows', native[0], native_pin)
    return None


@contextmanager
def observe_git_source(path, stamp, sha256, *, strict=False):
    """Hold a recognized source while the caller validates Git."""
    with ExitStack() as stack:
        source = None
        try:
            if sys.platform == 'win32':
                source = _windows_source(stack, path, stamp, sha256)
            elif sys.platform == 'darwin' and path in _APPLE_GIT:
                from .protected_tools import _mac_sign

                _signed_details(_mac_sign, path, 'anchor apple and identifier "com.apple.git"', diagnose_trust=True)
                source = GitSource(_APPLE_GIT[path])
            if source is not None and source.native is None:
                require(inspect_executable(path) == (path, stamp, sha256), 'git-executable-changed')
        except (OSError, RecordError, TimeoutExpired):
            if strict:
                raise
            source = None
        yield source
        if source is not None and source.native is None:
            require(inspect_executable(path) == (path, stamp, sha256), 'git-executable-changed')
