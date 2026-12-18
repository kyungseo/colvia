"""Authenticate a vendor search member and hold its exact NTFS identity."""

from contextlib import ExitStack, contextmanager
import ctypes
import json
import re
from hashlib import file_digest, sha256
from io import BytesIO
from pathlib import Path
import tarfile
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from zipfile import BadZipFile, ZipFile

from ..codec import RecordError, canonical_bytes, decode_canonical, require
from ..execution import schema

MEMBER = 'codex-path/rg.exe'
PROOF_PATH = 'lib/colvia/codex-search-member.json'
VERIFICATION_PROOF_PATH = 'lib/colvia/codex-search-member-verification.json'
_ERROR = 'scoped-git-codex-search-path-unverified'
_READ_EXECUTE = 0xA01200A9
_MAX_SIZE = 32 * 1024 * 1024
_PRIVILEGED = frozenset(('S-1-5-18', 'S-1-5-32-544'))


def package_proof(path, package):
    """Derive release metadata from the already approved whole vendor archive."""
    require(package.name == 'codex' and package.format == 'tar.gz', _ERROR)
    path = Path(path)
    require(path.is_file() and not path.is_symlink(), _ERROR)
    with path.open('rb') as stream:
        raw = stream.read(package.bytes + 1)
    require(len(raw) == package.bytes and sha256(raw).hexdigest() == package.sha256, _ERROR)
    member = None
    # Parse the same captured bytes that satisfied the whole-archive digest.
    with tarfile.open(fileobj=BytesIO(raw), mode='r:gz') as archive:
        for index, entry in enumerate(archive, 1):
            require(index <= 8192, _ERROR)
            if entry.name.replace('\\', '/').strip('/').removeprefix('./').casefold() != MEMBER:
                continue
            require(member is None and entry.name == MEMBER and entry.isfile() and
                    0 < entry.size <= _MAX_SIZE, _ERROR)
            with archive.extractfile(entry) as body:
                member = (entry.size, file_digest(body, 'sha256').hexdigest())
    require(member is not None, _ERROR)
    return canonical_bytes(dict(version=1, archive_sha256=package.sha256,
                                archive_bytes=package.bytes, path=MEMBER, size=member[0], sha256=member[1]))


def member_from_proof(raw, package):
    """The caller reads this record from the signed, inventory-checked Colvia slot."""
    value = decode_canonical(raw)
    require(type(value) is dict and set(value) ==
            {'version','archive_sha256','archive_bytes','path','size','sha256'} and
            type(value['version']) is int and value['version'] == 1 and
            value['archive_sha256'] == package.sha256 and type(value['archive_bytes']) is int and
            value['archive_bytes'] == package.bytes and value['path'] == MEMBER and
            type(value['size']) is int and 0 < value['size'] <= _MAX_SIZE, _ERROR)
    schema.sha(value['sha256'])
    return value['size'],value['sha256']


_RG_SOURCE = 'protected-tool-codex-rg-source-unverified'
_RG_MISMATCH = 'protected-tool-codex-rg-content-mismatch'
_WINDOWS_SOURCE_ARCH = {'x64': 'x86_64', 'arm64': 'aarch64'}
_SOURCE_PREFIX = 'https://raw.githubusercontent.com/openai/codex/'
_RIPGREP_RELEASE = 'https://github.com/BurntSushi/ripgrep/releases/download/'
_DESCRIPTOR_LIMIT = 32 * 1024
RG_ARCHIVE_LIMIT = 8 * 1024 * 1024


class _NoTagRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _official_rg_descriptor(version):
    url = _SOURCE_PREFIX + f'rust-v{version}/scripts/codex_package/rg'
    request = Request(url, headers={'Accept-Encoding': 'identity', 'User-Agent': 'Colvia'})
    try:
        with build_opener(ProxyHandler({}), _NoTagRedirect()).open(request, timeout=8) as response:
            require(response.status == 200 and response.geturl() == url and
                    response.headers.get('Content-Encoding', 'identity') == 'identity', _RG_SOURCE)
            raw = response.read(_DESCRIPTOR_LIMIT + 1)
    except (URLError, OSError) as error:
        raise RecordError(_RG_SOURCE) from error
    require(0 < len(raw) <= _DESCRIPTOR_LIMIT, _RG_SOURCE)
    return raw


def _rg_source_entry(raw, architecture):
    def distinct(pairs):
        value = dict(pairs)
        require(len(value) == len(pairs), _RG_SOURCE)
        return value

    platform = _WINDOWS_SOURCE_ARCH[architecture]
    header, separator, body = raw.partition(b'\n')
    require(header == b'#!/usr/bin/env dotslash' and separator, _RG_SOURCE)
    try:
        document = json.loads(body, object_pairs_hook=distinct)
    except (ValueError, RecursionError) as error:
        raise RecordError(_RG_SOURCE) from error
    require(type(document) is dict and document.get('name') == 'rg' and
            type(document.get('platforms')) is dict, _RG_SOURCE)
    entry = document['platforms'].get('windows-' + platform)
    require(type(entry) is dict and entry.get('format') == 'zip' and entry.get('hash') == 'sha256'
            and type(entry.get('size')) is int and 0 < entry['size'] <= RG_ARCHIVE_LIMIT
            and type(entry.get('digest')) is str and re.fullmatch('[0-9a-f]{64}', entry['digest'])
            and type(entry.get('path')) is str, _RG_SOURCE)
    match = re.fullmatch(r'ripgrep-([0-9]+\.[0-9]+\.[0-9]+)-' + platform + r'-pc-windows-msvc/rg\.exe',
                         entry['path'])
    require(match is not None, _RG_SOURCE)
    name = entry['path'].split('/', 1)[0]
    url = _RIPGREP_RELEASE + match[1] + '/' + name + '.zip'
    require(entry.get('providers') == [{'url': url}], _RG_SOURCE)
    return entry, url


def verify_search_origin(version, architecture, installed, *, descriptor=_official_rg_descriptor,
                         download_archive=None):
    """Compare held installed bytes to the official tag's small ripgrep ZIP."""
    from .windows_codex_versions import installed_version_tuple
    from ..release_protected_tools import Package

    require(installed_version_tuple(version) is not None and architecture in _WINDOWS_SOURCE_ARCH and
            type(installed) is tuple and len(installed) == 2 and
            type(installed[0]) is int and 0 < installed[0] <= _MAX_SIZE and
            type(installed[1]) is str and re.fullmatch('[0-9a-f]{64}', installed[1]), _RG_SOURCE)
    if download_archive is None:
        from ..protected_tools import download

        download_archive = download
    entry, url = _rg_source_entry(descriptor(version), architecture)
    package = Package('ripgrep', version, url, entry['size'], entry['digest'], 'zip', ())
    content = BytesIO()
    try:
        for block in download_archive(package):
            require(content.tell() + len(block) <= package.bytes, _RG_SOURCE)
            content.write(block)
    except (OSError, RecordError) as error:
        raise RecordError(_RG_SOURCE) from error
    require(content.tell() == package.bytes and sha256(content.getbuffer()).hexdigest() == package.sha256,
            _RG_SOURCE)
    try:
        with ZipFile(content) as archive:
            entries = archive.infolist()
            require(len(entries) <= 64, _RG_SOURCE)
            members = [member for member in entries if member.filename == entry['path']]
            require(len(members) == 1 and not members[0].is_dir() and
                    0 < members[0].file_size <= _MAX_SIZE, _RG_SOURCE)
            member = members[0]
            with archive.open(member) as source:
                require((member.file_size, file_digest(source, 'sha256').hexdigest()) == installed, _RG_MISMATCH)
    except (BadZipFile, OSError, NotImplementedError, RuntimeError) as error:
        raise RecordError(_RG_SOURCE) from error
    return {'tag': f'rust-v{version}', 'archive_sha256': package.sha256, 'archive_bytes': package.bytes}


def _search_cache_path(directory, architecture, installed):
    require(architecture in _WINDOWS_SOURCE_ARCH, _RG_SOURCE)
    _, digest = installed
    schema.sha(digest)
    return directory / (architecture + '-' + digest + '.json')


def cached_search_origin(files, directory, architecture, installed):
    """Read only, so a preview can show whether the companion ZIP is required."""
    path = _search_cache_path(directory, architecture, installed)
    size, digest = installed
    try:
        files.private_directory(directory)
        row = decode_canonical(files.read(path, 1024))
    except FileNotFoundError:
        return False
    require(type(row) is dict and set(row) ==
            {'architecture', 'size', 'sha256', 'tag', 'archive_sha256', 'archive_bytes'} and
            type(row['size']) is int and
            (row['architecture'], row['size'], row['sha256']) == (architecture, size, digest) and
            type(row['tag']) is str and re.fullmatch(r'rust-v[0-9]+\.[0-9]+\.[0-9]+', row['tag']) and
            type(row['archive_bytes']) is int and 0 < row['archive_bytes'] <= RG_ARCHIVE_LIMIT,
            _RG_SOURCE)
    schema.sha(row['archive_sha256'])
    return True


def verified_search_origin(files, directory, version, architecture, installed):
    """Persist proof by helper identity, independently of the Codex version."""
    if cached_search_origin(files, directory, architecture, installed):
        return installed
    path = _search_cache_path(directory, architecture, installed)
    size, digest = installed
    try:
        files.create_directory(directory)
    except FileExistsError:
        pass
    files.private_directory(directory)
    proof = verify_search_origin(version, architecture, installed)
    try:
        files.create(path, canonical_bytes(dict(proof, architecture=architecture, size=size, sha256=digest)))
    except FileExistsError:
        pass
    require(cached_search_origin(files, directory, architecture, installed), _RG_SOURCE)
    return installed


def admissible_acl(current, owner, entries):
    trusted = _PRIVILEGED | {current}
    return (owner in trusted and 0 < len(entries) <= 32 and
            all(kind in (0, 1) and (kind == 1 or sid in trusted or mask & ~_READ_EXECUTE == 0)
                for kind,sid,mask in entries))


def observe_acl(api, handle):
    owner, acl, descriptor = (ctypes.c_void_p() for _ in range(3))
    result = api.GetSecurityInfo(handle,1,5,ctypes.byref(owner),None,ctypes.byref(acl),None,
                                 ctypes.byref(descriptor))
    if result:
        raise ctypes.WinError(result)
    try:
        require(owner.value and acl.value, _ERROR)
        count = ctypes.cast(acl, ctypes.POINTER(api.ACL)).contents.count
        require(0 < count <= 32, _ERROR)
        entries = []
        for index in range(count):
            ace = ctypes.c_void_p()
            api.ok(api.GetAce(acl,index,ctypes.byref(ace)))
            header = ctypes.string_at(ace,4)
            require(header[0] in (0, 1) and int.from_bytes(header[2:], 'little') >= 16, _ERROR)
            mask = int.from_bytes(ctypes.string_at(ace.value + 4,4), 'little')
            entries.append((header[0],api.sid_text(ace.value + 8),mask))
        identity = (api.sid_text(owner),tuple(entries))
        require(admissible_acl(api.sid,*identity),_ERROR)
        return identity
    finally:
        api.LocalFree(descriptor)


@contextmanager
def hold_verified_search_member(files, directory, expected, *, architecture='x64'):
    """Hold only rg.exe in the verified package and reject replacement or extra members."""
    from .windows_codex_native_inputs import checked_content
    from .windows_observation import Observer

    expected_bytes, expected_digest = expected
    api = files.api
    leaf = directory/'rg.exe'
    observer = Observer(files=files)
    with ExitStack() as held:
        held.enter_context(api.ancestors(directory))
        paths = (directory.parent, directory, leaf)
        handles = tuple(held.enter_context(api.opened(path,access=access,share=1))
                        for path,access in zip(paths,(0x20081,0x20081,0x80020000)))
        def snapshot():
            result = []
            for path,handle in zip(paths,handles):
                before = api.state(handle,path)
                api.check_final_path(handle,path,exact=True)
                require(not before['symlink'] and before['directory'] == (path != leaf), _ERROR)
                result.append((before,observe_acl(api,handle)))
            require(observer.names(directory,2) == ['rg.exe'],_ERROR)
            info = result[-1][0]
            require(info['links']==1 and info['size']==expected_bytes,_ERROR)
            with files._stream_handle(handles[-1]) as stream:
                stream.seek(0)
                checked_content(stream,expected_bytes,expected_digest,image=True,architecture=architecture)
            return result

        initial = snapshot()
        yield schema.digest({'file_identity':list(initial[-1][0]['identity']),'sha256':expected_digest})
        require(snapshot()==initial,_ERROR)



def run_owned_search(files, launch, channel, mxc, owner_root, checkpoint):
    """Observe two bounded searches in the Work Job before the approved check completes."""
    from subprocess import list2cmdline
    from .windows_codex_mxc_check import _observe_node
    from .windows_process import run
    from .windows_scoped_git import _CONTAINER, _host_env

    require(not hasattr(channel,'owned_search') and launch.search_member is not None,_ERROR)
    edit, scratch = map(lambda path: Path(str(path)),(launch.edit,launch.scratch))
    rg = Path(str(launch.executable.parent.parent / MEMBER))
    approved = scratch/'approved-search.txt'
    outside = owner_root/'denied-search.txt'
    pattern = 'COLVIA-APPROVED-SEARCH'
    marker = (pattern + '\n').encode('ascii')
    for path in (approved,outside):
        files.create(path,marker)
    env = _host_env()
    selected_env = [f'{key}={env[key]}' for key in ('SYSTEMROOT','WINDIR')]
    selected_env += [f'{key}={scratch}' for key in ('LOCALAPPDATA','TEMP','TMP')]
    observed = {}
    witnesses = []
    for label,target,expected in (('approved',approved,0),('denied',outside,2)):
        checkpoint()
        channel._guard()
        request = owner_root/f'rg-{label}.json'
        argv = [str(rg),'--no-config','--threads','1','--fixed-strings',
                '--no-filename','--color','never','--',pattern,'-',str(target)]
        raw = canonical_bytes(dict(_CONTAINER,process={
            'commandLine':list2cmdline(argv),'cwd':str(edit),'timeout':9000,'env':selected_env},
            filesystem={'readonlyPaths':[str(edit),str(rg),str(rg.parent),str(approved)],
                        'readwritePaths':[str(scratch)],'deniedPaths':[str(outside)]}))
        files.create(request,raw)
        with _observe_node(files,request,raw,rg,work_job=channel.job_monitor.handles) as (log,audit):
            retained = []

            def allow_input(_child,_transcript):
                if not audit.allow_file_input(channel._guard):
                    return False
                retained.append(channel.job_monitor.retain_edit_worker(audit.work_child))
                return True

            with channel.quiet_work(13):
                result = run([str(mxc),'--log-file',str(log),str(request)],cwd=edit,env=env,
                             seconds=12,output_limit=32768,observation=audit,
                             parent_job=channel.child.job,input_bytes=b'colvia-search-stdin-control\n',
                             admit_input=allow_input,health=channel._guard)
            audit.finish(result.code)
            require(len(retained)==1,_ERROR)
            channel.job_monitor.release_edit_worker(retained[0])
            require(result.code == expected and
                    result.stdout.replace(b'\r\n',b'\n') == (marker if expected == 0 else b'') and
                    (not result.stderr if expected == 0 else bool(result.stderr)) and
                    audit.identity not in observed,_ERROR)
            observed[audit.identity] = audit.work_token
            witnesses.append({'result':label,'image':launch.search_member[1],
                              'policy':audit.policy_sha256,'exit':result.code})
    require(files.read(approved,len(marker)) == files.read(outside,len(marker)) == marker,_ERROR)
    channel.owned_search = observed
    return schema.digest(witnesses)


def confirm_owned_search_census(launch, channel, startup_members, members, coverage):
    """Fail closed if the process census cannot account for every search child."""
    from hashlib import sha256

    image = str(launch.executable.parent.parent / MEMBER)
    identity = sha256(image.encode('utf-16-le')).hexdigest()
    from .windows_codex_startup_channel import mark_work

    file_worker_only = launch.architecture == 'arm64'
    expected = getattr(channel,'owned_search',{} if file_worker_only else None)
    observed = {member for member in members if member.image_path_sha256 == identity}
    startup = sum(member.image_path_sha256 == identity for member in startup_members)
    final = coverage['after_cleanup']
    linked = type(expected) is dict and observed == expected.keys()
    contained = type(expected) is dict and all(token is not None and token.app_container and
                                              not token.elevated for token in expected.values())
    expected_count = len(expected) if type(expected) is dict else 0
    checks = {
        ('file-worker-no-search' if file_worker_only else 'two-owned-searches'):
            expected_count == (0 if file_worker_only else 2),
        'no-startup-search': startup == 0,
        'same-search-members': linked,
        'full-job-coverage': final.total == final.retained,
        'appcontainer-search-tokens': contained,
    }
    failed = [name for name, passed in checks.items() if not passed]
    mark_work(channel, search_census=dict(expected=expected_count, observed=len(observed),
              startup=startup, total=final.total, retained=final.retained,
              same_members=linked, container_tokens=contained, failed=failed))
    require(not failed, _ERROR)
