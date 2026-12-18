"""Discover installed Windows images without executing them or reading login data."""
from contextlib import ExitStack, contextmanager
from hashlib import sha256
import json
import ntpath
import os
from pathlib import Path
import re
import sys

from ..codec import RecordError, require
from ..storage.windows import local_path
from ..release_protected_tools import Image, Package, WINDOWS_CLAUDE_MINIMUM, WINDOWS_CLAUDE_SIGNER
from .windows_codex_native_inputs import check_machine, checked_content
from .windows_codex_versions import (WINDOWS_TARGETS, build, installed_release_version,
                                     installed_version_tuple)
from .windows_observation import Observer


_PATH_MAX_UTF16_BYTES = 2 * 32767
_MOUNT_POINT = 0xa0000003  # IO_REPARSE_TAG_MOUNT_POINT
_ERROR = 'protected-tool-local-source-changed'


def _codex_standalone_roots():
    homes = [os.environ.get('CODEX_HOME')]
    if profile := os.environ.get('USERPROFILE'):
        homes.append(ntpath.join(profile,'.codex'))
    roots = {}
    for home in filter(None,homes):
        try:
            root = Path(local_path(ntpath.join(home,'packages','standalone')))
        except (RecordError,ValueError):
            continue
        roots.setdefault(str(root).casefold(),root)
    return tuple(roots.values())


def _codex_current(files, root, leaf=None):
    # Observe only the installer-managed junction. The loader receives the
    # exact release path, never the alias that the updater can retarget.
    current = root/'current'
    try:
        with files.api.ancestors(str(current)):
            if getattr(os.lstat(current),'st_reparse_tag',None) != _MOUNT_POINT:
                return None
            raw = os.readlink(current)
        for prefix in ('\\\\?\\','\\??\\'):
            if raw.startswith(prefix):
                raw = raw[len(prefix):]
                break
        target = Path(local_path(raw))
        if target.parent != root/'releases' or (leaf is not None and target.name != leaf):
            return None
        return target
    except (OSError,RecordError,ValueError):
        return None


_CODEX_INSTALL_ERROR = 'protected-tool-codex-standalone-unverified'
_CODEX_IMAGE_LIMIT = 512 * 1024 * 1024
_CODEX_EXECUTABLES = (
    'bin/codex.exe',
    'bin/codex-code-mode-host.exe',
    'bin/codex-exec-server.exe',
    'codex-resources/codex-command-runner.exe',
    'codex-resources/codex-windows-sandbox-setup.exe',
)
_CODEX_SEARCH = 'codex-path/rg.exe'
_CODEX_VOICE = 'codex-resources/voice/bin/codex-voice-host.exe'


def _codex_programs_root():
    if appdata := os.environ.get('LOCALAPPDATA'):
        try:
            return Path(local_path(ntpath.join(appdata, 'Programs', 'OpenAI', 'Codex')))
        except (RecordError, ValueError):
            pass
    return None


def installed_codex_version(root, architecture):
    """Recognize both package layouts without qualifying their contents."""
    if any(root.parent == standalone / 'releases' for standalone in _codex_standalone_roots()):
        return installed_release_version(root.name, architecture)
    if root.parent == _codex_programs_root() and installed_version_tuple(root.name) is not None:
        return root.name
    return None


def installed_codex_roots(files, architecture):
    """Find version directories; callers never execute an installer alias."""
    candidates = {}
    for standalone in _codex_standalone_roots():
        root = _codex_current(files, standalone)
        if root is not None:
            version = installed_release_version(root.name, architecture)
            if version is not None:
                candidates[root] = version
    if programs := _codex_programs_root():
        try:
            with files.api.ancestors(str(programs / 'codex-package.json')):
                for root in programs.iterdir():
                    if root.is_dir() and installed_version_tuple(root.name) is not None:
                        candidates[root] = root.name
        except (OSError, RecordError):
            pass
    return sorted(candidates.items(), key=lambda pair: installed_version_tuple(pair[1]), reverse=True)


def _codex_descriptor(stream, version, architecture):
    def unique(pairs):
        value = dict(pairs)
        require(len(value) == len(pairs), _CODEX_INSTALL_ERROR)
        return value

    try:
        value = json.loads(stream.read(4097), object_pairs_hook=unique)
    except (ValueError, RecursionError) as error:
        raise RecordError(_CODEX_INSTALL_ERROR) from error
    require(type(value) is dict and type(value.get('layoutVersion')) is int and value == {
        'layoutVersion': 1, 'version': version, 'target': WINDOWS_TARGETS[architecture],
        'variant': 'codex', 'entrypoint': 'bin/codex.exe', 'execServer': 'bin/codex-exec-server.exe',
        'resourcesDir': 'codex-resources', 'pathDir': 'codex-path',
    }, _CODEX_INSTALL_ERROR)


@contextmanager
def observe_installed_codex(files, root, version, architecture, signature):
    """Hold native images and report identity without granting execution."""
    require(version is not None and installed_codex_version(root, architecture) == version,
            _CODEX_INSTALL_ERROR)
    observer = Observer(files=files)
    with ExitStack() as held:
        def capture(relative, limit):
            path = root / relative
            handle, state = held.enter_context(observer.opened(path, read=True))
            require(not state['directory'] and state['links'] == 1 and 0 < state['size'] <= limit,
                    _CODEX_INSTALL_ERROR)
            observer.api.check_final_path(handle, path, exact=True)
            with files._stream_handle(handle) as stream:
                if relative == 'codex-package.json':
                    _codex_descriptor(stream, version, architecture)
                    stream.seek(0)
                else:
                    check_machine(stream, state['size'], architecture, _CODEX_INSTALL_ERROR)
                    if relative != _CODEX_SEARCH:
                        signature(path)
                digest = sha256()
                length = 0
                while data := stream.read(1024 * 1024):
                    length += len(data)
                    require(length <= state['size'], _CODEX_INSTALL_ERROR)
                    digest.update(data)
                require(length == state['size'], _CODEX_INSTALL_ERROR)
            return relative, length, digest.hexdigest()

        inventory = [capture('codex-package.json', 4096)]
        inventory.extend(capture(relative, _CODEX_IMAGE_LIMIT) for relative in _CODEX_EXECUTABLES)
        inventory.append(capture(_CODEX_SEARCH, 32 * 1024 * 1024))
        if os.path.lexists(root / 'codex-resources/voice'):
            inventory.append(capture(_CODEX_VOICE, _CODEX_IMAGE_LIMIT))
        yield tuple(inventory)


def _candidate_roots(package, architecture):
    roots = {}
    winget_links = None
    raw_path = os.environ.get('PATH', '')
    entries = (raw_path.split(os.pathsep)
               if len(raw_path.encode('utf-16-le', errors='surrogatepass')) <= _PATH_MAX_UTF16_BYTES else [])
    if package.name == 'codex':
        target = build(architecture).target
        entries[:0] = [str(root/'releases'/(package.version+'-'+target)) for root in _codex_standalone_roots()]
        if programs := _codex_programs_root():
            entries.append(str(programs / package.version))
        if appdata := os.environ.get('APPDATA'):
            npm = ntpath.join(appdata,'npm','node_modules','@openai')
            native = 'codex-win32-'+architecture
            entries.extend(ntpath.join(npm,*parts,'vendor',target) for parts in (
                ('codex',), (native,), ('codex','node_modules','@openai',native),
            ))
    elif package.name == 'node':
        entries += [ntpath.join(value, suffix) for variable, suffix in (
            ('ProgramFiles','nodejs'), ('LOCALAPPDATA',r'Programs\nodejs'),
        ) if (value := os.environ.get(variable))]
    elif package.name == 'claude':
        entries += [ntpath.join(value, suffix) for variable, suffix in (
            ('USERPROFILE',r'.local\bin'), ('LOCALAPPDATA',r'Programs\Claude'),
        ) if (value := os.environ.get(variable))]
        if appdata := os.environ.get('LOCALAPPDATA'):
            winget = ntpath.join(appdata, 'Microsoft', 'WinGet')
            try:
                winget_links = Path(local_path(ntpath.join(winget, 'Links')))
            except (RecordError, ValueError):
                pass
            entries.append(ntpath.join(
                winget, 'Packages', 'Anthropic.ClaudeCode_Microsoft.Winget.Source_8wekyb3d8bbwe'))
    for entry in entries:
        try:
            path = Path(local_path(entry.strip('"')))
        except (RecordError, ValueError):
            continue
        if winget_links is not None and (path == winget_links or path.is_relative_to(winget_links)):
            continue
        if package.name == 'codex' and path.name.casefold() == 'bin':
            roots.setdefault(str(path.parent).casefold(), path.parent)
        roots.setdefault(str(path).casefold(), path)
    return roots.values()


@contextmanager
def open_image(files, path, image, architecture, verify):
    observer = Observer(files=files)
    with observer.opened(path, read=True) as (handle, state):
        require(not state['directory'] and state['links'] == 1 and state['size'] == image.bytes, _ERROR)
        observer.api.check_final_path(handle, path, exact=True)
        with files._stream_handle(handle) as stream:
            checked_content(stream, image.bytes, image.sha256, image=image.signer is not None,
                            architecture=architecture)
            if image.signer is not None:
                verify(path, image.signer)
            stream.seek(0)
            yield stream


@contextmanager
def hold_package(files, root, package, architecture, verify):
    with ExitStack() as members:
        for image in package.images:
            members.enter_context(open_image(files,root/image.path,image,architecture,verify))
        yield


def find_package(files, package, architecture, verify):
    if sys.platform != 'win32':
        return None
    roots = _candidate_roots(package,architecture)
    if package.name=='codex':
        leaf = package.version+'-'+build(architecture).target
        current = (target for root in _codex_standalone_roots() if (target := _codex_current(files,root,leaf)))
        roots = dict.fromkeys((*current,*roots))
    for root in roots:
        try:
            for image in package.images:
                with open_image(files, root/image.path, image, architecture, verify):
                    pass
        except (OSError, RecordError):
            continue
        return root
    return None


_CLAUDE_LIMIT = 512 * 1024 * 1024
_CLAUDE_VERSION = re.compile(r'(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})(?:\.0)?')


def claude_version_tuple(value):
    match = _CLAUDE_VERSION.fullmatch(value) if type(value) is str else None
    require(match is not None, _ERROR)
    version = tuple(int(part) for part in match.groups())
    require(version >= WINDOWS_CLAUDE_MINIMUM, _ERROR)
    return version


def inspect_claude(files, path, architecture, signature):
    observer = Observer(files=files)
    with observer.opened(path, read=True) as (handle, state):
        size = state['size']
        require(not state['directory'] and state['links'] == 1 and 0 < size <= _CLAUDE_LIMIT, _ERROR)
        observer.api.check_final_path(handle, path, exact=True)
        with files._stream_handle(handle) as stream:
            check_machine(stream, size, architecture, _ERROR)
            resource_version = signature(path, WINDOWS_CLAUDE_SIGNER)
            digest = sha256()
            length = 0
            while data := stream.read(1024 * 1024):
                length += len(data)
                require(length <= size, _ERROR)
                digest.update(data)
            require(length == size, _ERROR)
        image = digest.hexdigest()
        version = claude_version_tuple(resource_version)
        return Package('claude', '.'.join(map(str, version)), '', size, image, 'raw',
                       (Image('', 'claude.exe', size, image, WINDOWS_CLAUDE_SIGNER),))


def find_claude(files, fixed, architecture, signature):
    if sys.platform != 'win32':
        return None
    newest = None
    for root in _candidate_roots(fixed, architecture):
        try:
            package = inspect_claude(files, root/'claude.exe', architecture, signature)
        except (OSError, RecordError):
            continue
        if newest is None or claude_version_tuple(package.version) > claude_version_tuple(newest[0].version):
            newest = package, root
    return newest
