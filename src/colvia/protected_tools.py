"""Prepare and select verified, per-user protected Work executables."""

from contextlib import ExitStack, closing, contextmanager
from hashlib import sha256
from http.client import HTTPException
from pathlib import Path
from subprocess import DEVNULL, PIPE, TimeoutExpired, run
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from zipfile import ZipFile
import json
import os
import shutil
import sys
import tarfile

from .codec import RecordError, canonical_bytes, decode_canonical, require
from .release_protected_tools import (APPLE_SANDBOX_PATH, APPLE_SANDBOX_REQUIREMENT,
                                      BUNDLED_MXC_PATH, BUNDLED_MXC_LICENSE, BUNDLED_MXC_LICENSE_SHA256,
                                      BUNDLED_NODE_PATH, BUNDLED_NODE_LICENSE,
                                      WINDOWS_CLAUDE_MINIMUM, WINDOWS_CLAUDE_SIGNER,
                                      installed_codex_packages, windows_node_image, windows_node_license_sha256,
                                      INVENTORY_PATH, supply_for, package_record, release_inventory, supply_record)
from .updates.space import STAGING_ALLOWANCE, require_space, write_space

_ERROR = 'protected-tool-verification-failed'
_SOURCE = 'protected-tool-source-unavailable'
_CODEX_SOURCE_PENDING = 'protected-tool-codex-installed-protection-unverified'
_CODEX_PUBLISHER = 'CN="OpenAI OpCo, LLC", O="OpenAI OpCo, LLC", L=San Francisco, S=California, C=US'
_CHUNK = 1024 * 1024
_FREE_GUARD = 16 * 1024 * 1024
_APPLE_SANDBOX = Path(APPLE_SANDBOX_PATH)
_OFFICIAL_HOSTS = frozenset(('downloads.claude.ai','nodejs.org','github.com','release-assets.githubusercontent.com',
                            'persistent.oaistatic.com'))


def digest(value):
    return sha256(canonical_bytes(value)).hexdigest()


def _https_url(url):
    p = urlsplit(url)
    require(p.scheme == 'https' and p.hostname in _OFFICIAL_HOSTS and p.port in (None,443)
            and p.username is None and p.password is None and not p.fragment,_SOURCE)
    return p


class _ReleaseRedirects(HTTPRedirectHandler):
    max_redirections = 3

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        origin, target = _https_url(req.full_url), _https_url(newurl)
        require(target.hostname == origin.hostname or
                (origin.hostname,target.hostname)==('github.com','release-assets.githubusercontent.com'),_SOURCE)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(package):
    _https_url(package.url)
    end = monotonic()+180
    try:
        request = Request(package.url,headers={'Accept-Encoding':'identity','User-Agent':'Colvia-Preview-download'})
        opener = build_opener(ProxyHandler({}),_ReleaseRedirects())
        with opener.open(request, timeout=12) as response:
            require(response.status==200 and response.headers.get('Content-Encoding','identity')=='identity',_SOURCE)
            if response.headers.get('Content-Length') is not None:
                require(response.headers['Content-Length']==str(package.bytes),_ERROR)
            while part := response.read(_CHUNK):
                require(monotonic()<end,'protected-tool-download-interrupted')
                yield part
    except HTTPError as error:
        raise RecordError(_SOURCE if error.code in (404,410) else 'protected-tool-download-interrupted') from None
    except (URLError, TimeoutError, HTTPException, OSError):
        raise RecordError('protected-tool-download-interrupted') from None


def _copy(parts, output, size, expected):
    sha, length = sha256(), 0
    for data in parts:
        length += len(data)
        require(length<=size,_ERROR)
        sha.update(data)
        if output is not None:
            output.write(data)
    require(length==size and sha.hexdigest()==expected,_ERROR)


def _blocks(stream):
    return iter(lambda:stream.read(_CHUNK),b'')


def _mac_signature(path, requirement, timeout):
    return run(['/usr/bin/codesign','--verify','--strict','-R','='+requirement,str(path)],
               stdin=DEVNULL, stdout=DEVNULL, stderr=PIPE, timeout=timeout,
               env={'PATH':'/usr/bin:/bin','LANG':'C'})


def _untrusted(result):
    first = (result.stderr or b'').partition(b'\n')[0]
    return result.returncode == 1 and first.rsplit(b': ', 1)[-1] == b'CSSMERR_TP_NOT_TRUSTED'


def _mac_sign(path, requirement, *, diagnose_trust=False):
    result = _mac_signature(path, requirement, 20)
    if result.returncode == 0:
        return
    if diagnose_trust and (result.returncode < 0 or result.returncode == 2):
        raise RecordError('protected-tool-trust-unavailable')
    if _untrusted(result) and str(path) != '/usr/bin/codesign':
        # Diagnostic only. Neither result can authorize the rejected image.
        try:
            control = _mac_signature('/usr/bin/codesign', 'anchor apple', 5)
        except (OSError, TimeoutExpired):
            control = None
        if control is not None and control.returncode and _untrusted(control):
            raise RecordError('protected-tool-host-trust-unavailable')
        if diagnose_trust and (control is None or control.returncode):
            raise RecordError('protected-tool-trust-unavailable')
    raise RecordError(_ERROR)


def _windows_sign(path, expected):
    _windows_sign_details(path, expected, version=False)


def _windows_sign_details(path, expected, *, version, publisher=None):
    # Use the OS's Authenticode verifier through its native system PowerShell.
    # No command text, path, profile or script is supplied by the project.
    import ctypes

    get_system = ctypes.WinDLL('kernel32',use_last_error=True).GetSystemDirectoryW
    get_system.argtypes = [ctypes.c_wchar_p,ctypes.c_uint]
    get_system.restype = ctypes.c_uint
    buffer = ctypes.create_unicode_buffer(32768)
    require(0<get_system(buffer,len(buffer))<len(buffer),_ERROR)
    system = Path(buffer.value)
    exe = system/'WindowsPowerShell/v1.0/powershell.exe'
    script = (
        "$ErrorActionPreference='Stop';"
        "$sig=Get-AuthenticodeSignature -LiteralPath $env:COLVIA_TOOL_IMAGE;"
        "if ($sig.Status -ne 'Valid' -or $null -eq $sig.SignerCertificate) { exit 3 };"
        "if ($env:COLVIA_TOOL_PUBLISHER -and $sig.SignerCertificate.Subject -cne $env:COLVIA_TOOL_PUBLISHER) { exit 3 };"
        "$sha=[Security.Cryptography.SHA256]::Create();"
        "[BitConverter]::ToString($sha.ComputeHash($sig.SignerCertificate.RawData)).Replace('-','').ToLowerInvariant();"
        + ("(Get-Item -LiteralPath $env:COLVIA_TOOL_IMAGE).VersionInfo.ProductVersion" if version else "")
    )
    env = {'SystemRoot':str(system.parent),'PATH':str(system),'COLVIA_TOOL_IMAGE':str(path)}
    if publisher is not None:
        env['COLVIA_TOOL_PUBLISHER'] = publisher
    result = run([str(exe),'-NoProfile','-NonInteractive','-NoLogo','-Command',script],
                 cwd=str(system),env=env,stdin=DEVNULL,stdout=PIPE,stderr=DEVNULL,timeout=25)
    lines = result.stdout.decode('ascii','replace').splitlines()
    require(result.returncode==0 and 1<=len(lines)<=1+int(version),_ERROR)
    if expected is None:
        require(publisher is not None and len(lines[0])==64 and
                all(character in '0123456789abcdef' for character in lines[0]),_ERROR)
    else:
        require(lines[0]==expected,_ERROR)
    return lines[1] if len(lines)==2 else ''


def setup_service(entry, agent, pseudonym, *, node=None):
    home = entry.home
    if (home.os_name, home.architecture, agent, pseudonym) == ('macos','arm64','claude-code',True):
        from .platforms.darwin_pptx_in_place import InPlaceSetup

        return InPlaceSetup(entry, node)
    require(node is None, _SOURCE)
    if (home.os_name, home.architecture, agent, pseudonym) == ('macos','arm64','codex',True):
        require(supply_for((home.os_name, home.architecture, agent, pseudonym), entry=entry) is not None,
                'scoped-git-release-unqualified')
        from .platforms.darwin_codex_in_place import CodexSetup
        return CodexSetup(entry)
    return ProtectedTools(entry, agent, pseudonym)


def protected_tool_arguments(agent, pseudonym):
    return agent + (' --pseudonym' if pseudonym else '')


def tool_setup_message(value):
    if value.get('authentication') == 'existing-claude-login':
        from .platforms.darwin_pptx_in_place import setup_text

        return setup_text(value)
    state = value['state']
    if state=='login-command-completed':
        from .ui_language import ui_text

        return ui_text('로그인 명령이 끝났습니다. 채팅으로 돌아가 보호 Work 미리보기를 이어가세요. Colvia는 Work를 시작할 때 로그인 상태를 확인합니다.',
                       'The sign-in command finished. Return to the chat to continue the protected Work preview. Colvia checks your sign-in when the Work starts.')
    if state=='agent-choice-required':
        lines = ['이 보호 Work의 조건을 충족하는 기존 에이전트를 찾지 못했습니다. '
                 '공식 설치를 확인한 뒤 미리보기를 다시 실행하세요.']
        if members := value.get('required_members'):
            lines.append('필요한 Codex 공식 묶음 · '+value['qualified_agent_version'])
            lines.extend(members)
            lines.append('확인한 npm 묶음에 없는 별도 실행 파일 · '+', '.join(value['npm_missing_members']))
            lines.append('공식 standalone 설치 안내 · '+value['standalone_install_reference'])
        return '\n'.join(lines)
    if state=='source-verification-required':
        return '이 보호 실행 조합은 공식 공급본을 더 확인해야 합니다. 연결된 Work 기록과 기존 도구를 보존했습니다.'
    if state=='verification-required':
        if (value.get('os') == 'macos' and value.get('agent') == 'codex'
                and value.get('pseudonym') is True):
            from .release_protected_tools import MAC_CODEX_VERSION
            from .ui_language import ui_text

            return ui_text(
                'Mac 가명 Work의 실행 환경을 확인하지 못했습니다. '
                f'이 버전의 Colvia에서 검증한 Codex {MAC_CODEX_VERSION} 실행 파일과 보조 도구가 함께 설치돼 있는지 확인하세요.',
                'Colvia could not verify the environment for pseudonymous Work on Mac. '
                f'Check that the Codex {MAC_CODEX_VERSION} executable and helper verified for this Colvia release are installed together.')
        if value.get('error') == _CODEX_SOURCE_PENDING:
            return (f"공식 Codex {value['observed_agent_version']}의 서명된 실행 파일을 찾았습니다. "
                    "이 설치본의 보조 파일 출처와 보호 실행 조건을 확인해야 합니다. "
                    "설치 안내의 보호 Work 지원 환경을 확인하세요.")
        if value.get('error')=='protected-tool-codex-search-path-unverified':
            return ('기존 Codex의 실행 검색 폴더에서 파일 실행 조건을 확인하지 못했습니다. '
                    '공식 설치를 확인한 뒤 미리보기를 다시 실행하세요.')
        if value.get('error') in ('protected-tool-codex-rg-source-unverified',
                                  'protected-tool-codex-rg-content-mismatch'):
            from .presentation import failure

            return failure(value['error'])
        return '보호 실행 도구 또는 운영체제의 검증 조건을 확인하지 못했습니다. 현재 조합을 다시 확인해 주세요.'
    lines = [f"내려받을 크기 · {value['download_bytes']:,}바이트",
             f"복사할 크기 · {value['local_copy_bytes']:,}바이트",
             f"필요한 공간 · {value['required_bytes']:,}바이트",
             f"현재 여유 공간 · {value['available_bytes']:,}바이트"]
    if maximum := value.get('rg_verification_download_max_bytes'):
        lines.append(f'검색 도구 확인용 공식 ZIP · 최대 {maximum:,}바이트')
    if state=='ready':
        lines.insert(0,'보호 Work 도구가 준비됐습니다. 보호 Work 미리보기에서 이어가세요.')
    elif state=='home-setup-required':
        lines.insert(0,'검증된 도구가 준비됐습니다. Colvia 전용 로그인 폴더를 준비해 주세요.')
    elif state=='space-required':
        lines.append('공간을 확보한 뒤 같은 준비 명령으로 이어가세요.')
    else:
        lines.append('첫 보호 Work에 쓸 도구를 Colvia 전용 폴더에 준비할 수 있습니다.')
    reused = [tool['name'] for tool in value['tools'] if tool.get('source') == 'installed']
    if reused:
        lines.append('검증한 기존 파일 재사용 · '+', '.join(reused))
    bundled = [tool['name'] for tool in value['tools'] if tool.get('source') == 'bundled']
    if bundled:
        lines.append('설치판의 검증된 도구 사용 · '+', '.join(bundled))
    if state=='ready':
        lines.append('전용 로그인이 필요하면 · '+value['login_command'])
    else:
        lines.append('준비 명령 · '+value['prepare_command']+' --receipt '+value['receipt'])
    return '\n'.join(lines)


def _verify_system_mxc(expected):
    if expected is None:
        return
    require(_APPLE_SANDBOX.resolve(strict=True)==_APPLE_SANDBOX and _APPLE_SANDBOX.is_file(),
            'protected-tool-os-verification-required')
    try:
        with _APPLE_SANDBOX.open('rb') as stream:
            signature = sha256(stream.read(4*1024*1024+1)).hexdigest()
        require(signature==expected,_ERROR)
        _mac_sign(_APPLE_SANDBOX,APPLE_SANDBOX_REQUIREMENT)
    except (RecordError,OSError,TimeoutExpired):
        raise RecordError('protected-tool-os-verification-required') from None


class ProtectedTools:
    def __init__(self, entry, agent, pseudonym, *, fetch=download, verify=None, system=_verify_system_mxc,
                 slot_override=None):
        self._recovery_slot = slot_override
        self.entry, self.files = entry, entry.home.files
        self.key = entry.home.os_name,entry.home.architecture,agent,pseudonym
        self.supply = supply_for(self.key, entry=entry)
        self.root = entry.home.root/'protected-tools'
        self.fetch, self.system = fetch, system
        self.verify = verify or (_windows_sign if self.key[0]=='windows' else _mac_sign)

    def _slot(self):
        if self._recovery_slot is not None:
            self._recovery_pointer()
            return self._recovery_slot
        return self.entry.home.slots.root/'slots'/self.entry.lease.verified.slot

    def _recovery_pointer(self):
        self.entry.lease.check()
        slots = self.entry.home.slots
        _, state = slots.selection()
        prior = state['recovery']
        require(prior is not None and state['selected']==self.entry.pointer and
                self._recovery_slot==slots.root/'slots'/prior['slot'],_ERROR)
        return prior

    def _release_catalog(self):
        # The native launcher and RuntimeLease already authenticate the entire
        # installed slot. Check the readable catalog agrees with the code that
        # will select and run its exact images.
        self.entry.lease.check()
        slot = self._slot()
        expected = canonical_bytes(release_inventory(*self.key[:2]))
        try:
            raw = self.files.read(slot/INVENTORY_PATH,len(expected))
        except FileNotFoundError:
            raise RecordError('protected-tool-release-pins-changed') from None
        require(raw==expected,'protected-tool-release-pins-changed')
        return slot

    def _folder(self, package):
        if self.key[0] == 'windows' and self._installed_claude(package):
            return self.root/('claude-installed-'+package.sha256)
        return self.root/(package.name+'-'+digest(package_record(package))[:20])

    @staticmethod
    def _installed_claude(package):
        return package.name == 'claude' and not package.url

    def _windows_claude_version(self, path, signer):
        try:
            return _windows_sign_details(path, signer, version=True)
        except (OSError, TimeoutExpired):
            raise RecordError(_ERROR) from None

    def _retained_claude(self, agent):
        if self.key[0] != 'windows' or self.key[2] != 'claude-code':
            return None
        path = Path(agent)
        if path.parent.parent != self.root or not path.parent.name.startswith('claude-installed-'):
            return None
        from .platforms.windows_protected_tool_sources import inspect_claude

        require(path.name == 'claude.exe', _ERROR)
        self.files.private_directory(path.parent)
        package = inspect_claude(self.files, path, self.key[1], self._windows_claude_version)
        require(self._folder(package) == path.parent and self._ready(package), _ERROR)
        return package

    def claude_version(self, agent):
        if selected := self._retained_claude(agent):
            return selected.version+' (Claude Code)'
        return None

    def _live_claude_catalog(self):
        if self.supply is None or self.key[0] != 'windows' or self.key[2] != 'claude-code':
            return None
        return next((package for package in self.supply.packages
                     if package.name == 'claude' and package.images[0].signer == WINDOWS_CLAUDE_SIGNER),None)

    def _find_live_claude(self):
        if (fixed := self._live_claude_catalog()) is None:
            return None
        from .platforms.windows_protected_tool_sources import find_claude

        return find_claude(self.files,fixed,self.key[1],self._windows_claude_version)

    def is_live_claude(self, agent):
        if (fixed := self._live_claude_catalog()) is None:
            return False
        path = Path(agent)
        if not path.is_absolute() or path.name.casefold() != 'claude.exe' or path.is_relative_to(self.root):
            return False
        from .platforms.windows_protected_tool_sources import _candidate_roots

        return any(path.parent == root for root in _candidate_roots(fixed,self.key[1]))

    def find_live_claude(self):
        if found := self._find_live_claude():
            return found[1]/found[0].images[0].path
        return None

    def live_claude_version(self, tool):
        from .platforms.windows_protected_tool_sources import inspect_claude

        path = Path(tool['path'])
        require(self.is_live_claude(path),_ERROR)
        package = inspect_claude(self.files,path,self.key[1],self._windows_claude_version)
        require(package.sha256 == tool['sha256'],_ERROR)
        return package.version+' (Claude Code)'

    def _codex_package(self):
        if self.key[0] == 'windows' and self.key[2] == 'codex' and self.supply is not None:
            return next((package for package in self.supply.packages if package.name == 'codex'),None)
        return None

    def _existing_agent_required(self):
        return self._live_claude_catalog() is not None or self._codex_package() is not None

    def uses_installed_codex(self, tools):
        if self._codex_package() is None:
            return False
        path = Path(tools['agent']['path'])
        if path.is_relative_to(self.root):
            return False
        # New automatically prepared plans use the verified bundled roles.
        # Explicit paths from older plans keep the previous host staging path.
        slot = self._slot()
        return (Path(tools['mxc']['path'])==slot/BUNDLED_MXC_PATH and
                Path(tools['checker']['path'])==slot/BUNDLED_NODE_PATH)

    def verify_codex_signatures(self, executable, *, version=None):
        # The launch observer already holds and hashes the exact complete portable
        # inventory. Check the supplier of each PE while those handles are held.
        package = self._codex_package()
        require(package is not None,_SOURCE)
        if version is not None and version!=package.version:
            package = next((row for row in installed_codex_packages(self.key[1]) if row.version==version),None)
            require(package is not None,_SOURCE)
        self._release_catalog()
        root = Path(executable).parent.parent
        require(Path(executable)==root/'bin'/'codex.exe',_ERROR)
        for image in package.images:
            if image.signer is not None:
                self._verify_signature(root/image.path,image.signer)

    def _read_codex_search_proof(self, proof_path):
        slot = self._slot()
        self.entry.lease.check()
        manifest = self.files.read(slot/'manifest.json',4*1024*1024)
        require(sha256(manifest).hexdigest() == self.entry.lease.verified.manifest_sha256,
                'protected-tool-release-pins-changed')
        rows = [row for row in decode_canonical(manifest)['inventory'] if row['path'] == proof_path]
        if not rows:
            return None
        raw = self.files.read(slot/proof_path,1024)
        require(len(rows) == 1 and rows[0]['size'] == len(raw) and
                rows[0]['sha256'] == sha256(raw).hexdigest(),'protected-tool-release-pins-changed')
        return raw

    def codex_search_member(self, engine_sha256):
        from .platforms.windows_codex_search import PROOF_PATH, member_from_proof

        if self.key[:2] != ('windows','x64') or getattr(self.entry,'lease',None) is None:
            return None
        raw = self._read_codex_search_proof(PROOF_PATH)
        if raw is None:
            return None
        package = next((candidate for candidate in installed_codex_packages('x64')
                        if candidate.images[0].sha256 == engine_sha256),None)
        require(package is not None,'protected-tool-release-pins-changed')
        return member_from_proof(raw,package)

    @contextmanager
    def hold_x64_codex_verification_inputs(self):
        from .platforms.windows_codex_native_inputs import hold_package_search_path
        from .platforms.windows_codex_search import VERIFICATION_PROOF_PATH, member_from_proof
        from .platforms.windows_protected_tool_sources import hold_package
        from .release_protected_tools import x64_codex_verification_package

        require(self.key == ('windows', 'x64', 'codex', False) and
                getattr(self.entry, 'lease', None) is not None, _SOURCE)
        self._release_catalog()
        package = x64_codex_verification_package()
        raw = self._read_codex_search_proof(VERIFICATION_PROOF_PATH)
        require(raw is not None, _SOURCE)
        member = member_from_proof(raw, package)
        root = self._installed_source(package)
        require(root is not None, _SOURCE)
        with (hold_package(self.files, root, package, 'x64', self._verify_signature),
              hold_package_search_path(self.files, root/'codex-path', search_member=member) as identity):
            yield package, root, member, identity
            self.entry.lease.check()

    def _check_codex_search_path(self, root, engine_sha256=None):
        from .platforms.windows_codex_native_inputs import hold_package_search_path

        try:
            member = self.codex_search_member(engine_sha256) if engine_sha256 is not None else None
            with hold_package_search_path(self.files,root/'codex-path',search_member=member):
                pass
        except (OSError,RecordError) as error:
            raise RecordError('protected-tool-codex-search-path-unverified') from error

    def _known_codex_search(self, member):
        from .platforms.windows_codex_search import PROOF_PATH, member_from_proof

        package, = installed_codex_packages(self.key[1])
        signed = self._read_codex_search_proof(PROOF_PATH)
        if signed is not None and member_from_proof(signed, package) == member:
            return True
        from .platforms.windows_codex_search import cached_search_origin

        return cached_search_origin(self.files, self.root/'rg-origin', self.key[1], member)

    @contextmanager
    def _hold_vendor_codex(self, root, version, *, verify_search, prepare_search=False):
        from .platforms.windows_codex_search import MEMBER, verified_search_origin
        from .platforms.windows_codex_versions import CodexBuild, WINDOWS_TARGETS
        from .platforms.windows_protected_tool_sources import observe_installed_codex

        architecture = self.key[1]

        def verify(path):
            _windows_sign_details(path, None, version=False, publisher=_CODEX_PUBLISHER)

        with observe_installed_codex(self.files, root, version, architecture, verify) as inventory:
            engine = next(row for row in inventory if row[0] == 'bin/codex.exe')
            _, size, digest = next(row for row in inventory if row[0] == MEMBER)
            runtime = CodexBuild(architecture, version, WINDOWS_TARGETS[architecture],
                                 (engine, *(row for row in inventory if row[0] not in (engine[0], MEMBER))))
            search_member = (size, digest)
            if verify_search and not self._known_codex_search(search_member):
                require(prepare_search, 'protected-tool-codex-rg-verification-required')
                try:
                    self.files.create_directory(self.root)
                except FileExistsError:
                    pass
                self.files.private_directory(self.root)
                verified_search_origin(self.files, self.root/'rg-origin', version, architecture, search_member)
            self.entry.lease.check()
            yield runtime, search_member
            self.entry.lease.check()

    @staticmethod
    def _codex_minimum():
        from .platforms.windows_codex_versions import MINIMUM_INSTALLED_VERSION

        return '.'.join(map(str, MINIMUM_INSTALLED_VERSION)) + ' 이상'

    def current_verified_codex(self, *, verify_search=True, prepare_search=False):
        from .platforms.windows_protected_tool_sources import installed_codex_roots

        candidates = installed_codex_roots(self.files, self.key[1])
        if candidates:
            root, version = candidates[0]
            with self._hold_vendor_codex(root, version, verify_search=verify_search,
                                         prepare_search=prepare_search) as (runtime, search_member):
                from .platforms.windows_codex_native_inputs import hold_package_search_path

                with hold_package_search_path(self.files,root/'codex-path',search_member=search_member,
                                              architecture=self.key[1]):
                    return {'path':str(root/'bin'/'codex.exe'),'sha256':runtime.engine_sha256,
                            'version':runtime.version,'rg_sha256':search_member[1],'rg_size':search_member[0]}
        return None

    @contextmanager
    def hold_verified_codex(self, tool):
        from .platforms.windows_protected_tool_sources import installed_codex_version

        require(self._codex_package() is not None, _SOURCE)
        path = Path(tool['path'])
        root = path.parent.parent
        version = installed_codex_version(root, self.key[1])
        require(version is not None and path == root/'bin'/'codex.exe',
                'scoped-git-codex-runtime-changed')
        with self._hold_vendor_codex(root, version, verify_search=True) as (runtime, search_member):
            require(runtime.engine_sha256 == tool['sha256'], 'scoped-git-codex-runtime-changed')
            yield runtime, search_member

    def _choices(self, *, codex_engines=()):
        packages = self.supply.packages
        if found := self._find_live_claude():
            selected, root = found
            return tuple(selected if package.name == 'claude' else package for package in packages), root
        if self._codex_package() is not None:
            refused = None
            for codex in installed_codex_packages(self.key[1]):
                if codex_engines and codex.images[0].sha256 not in codex_engines:
                    continue
                if root := self._installed_source(codex):
                    try:
                        self._check_codex_search_path(root,codex.images[0].sha256)
                    except RecordError as error:
                        refused = error
                        continue
                    selected = tuple(codex if package.name=='codex' else package for package in packages)
                    return selected,root
            if refused is not None:
                raise refused
        return packages,None

    @contextmanager
    def hold_installed_codex(self, *, requested=None):
        from .platforms.windows_codex_native_inputs import hold_package_search_path

        self._release_catalog()
        selected = self.current_verified_codex()
        require(selected is not None, 'protected-tool-agent-choice-required')
        path = Path(selected['path'])
        require(requested is None or Path(requested) == path, 'group-worker-executable-unqualified')
        with ExitStack() as held:
            try:
                runtime, search = held.enter_context(self.hold_verified_codex(selected))
                require(runtime.version == selected['version'] and
                        search == (selected['rg_size'], selected['rg_sha256']),
                        'scoped-git-codex-runtime-changed')
                held.enter_context(hold_package_search_path(self.files, path.parent.parent/'codex-path',
                    search_member=search, architecture=self.key[1]))
            except (OSError, RecordError) as error:
                raise RecordError('scoped-git-codex-runtime-changed') from error
            yield dict(path=str(path), version=runtime.version, sha256=runtime.engine_sha256), search

    def _ready(self, package):
        folder = self._folder(package)
        try:
            self.files.private_directory(folder)
            stamp = self.files.read(folder/'ready.json',256)
        except FileNotFoundError:
            require(not os.path.lexists(folder),'protected-tool-cache-changed')
            return False
        require(stamp==canonical_bytes({'package':digest(package_record(package))}),'protected-tool-cache-changed')
        return True

    def _home_ready(self):
        try:
            self.files.private_directory(self._login_home())
        except FileNotFoundError:
            return False
        if self.key[2]=='codex':
            try:
                require(self.files.read(self._login_home()/'config.toml',1)==b'','protected-tool-login-unconfirmed')
            except FileNotFoundError:
                return False
        return True

    def _installed_source(self, package):
        if self.key[0] != 'windows':
            return None
        from .platforms.windows_protected_tool_sources import find_package

        return find_package(self.files, package, self.key[1], self._verify_signature)

    def _bundle_layout(self, package):
        if self.key[0] != 'windows' or package.name not in ('mxc','node'):
            return None
        if package.name == 'mxc':
            return BUNDLED_MXC_PATH,BUNDLED_MXC_LICENSE,BUNDLED_MXC_LICENSE_SHA256
        image, = package.images
        if image == windows_node_image(self.key[1]):
            return BUNDLED_NODE_PATH,BUNDLED_NODE_LICENSE,windows_node_license_sha256(self.key[1])
        return None

    def _bundled_source(self, package, layout, *, probe_mxc=False):
        binary_path, license_path, license_digest = layout
        image, = package.images
        slot = self._slot()
        raw = self.files.read(slot/'manifest.json',4*1024*1024)
        pointer = self.entry.pointer if self._recovery_slot is None else self._recovery_pointer()
        require(sha256(raw).hexdigest() == pointer['manifest_sha256'],_ERROR)
        inventory = {row['path']:row for row in decode_canonical(raw)['inventory']}
        binary = inventory.get(binary_path,{})
        license = inventory.get(license_path,{})
        require(binary.get('sha256') == image.sha256 and binary.get('size') == image.bytes and
                license.get('sha256') == license_digest,'protected-tool-bundled-input-unavailable')
        from .platforms.windows_protected_tool_sources import open_image

        path = slot/binary_path
        with open_image(self.files,path,image,self.key[1],self._verify_signature):
            if probe_mxc:
                from .platforms.windows_codex_mxc_check import probe_process_container
                from .platforms.windows_scoped_git import _host_env

                probe_process_container(path, _host_env())
            return path.parent

    def _direct_source(self, package, installed_agent):
        if installed_agent is not None and (self._installed_claude(package) or package.name=='codex'):
            return 'installed',installed_agent
        if layout := self._bundle_layout(package):
            return 'bundled',self._bundled_source(package,layout)
        return None

    def _local_source(self, package):
        if self.key[0]=='windows' and package.name in ('codex','claude'):
            return None
        if root := self._installed_source(package):
            return 'installed', root
        return None

    def _receipt(self, packages, reused=(), *, installed_codex=None):
        plan = dict(manifest=self.entry.pointer['manifest_sha256'], profile=list(self.key),
                    supply=digest(supply_record(self.supply)))
        if installed_codex is not None:
            plan['installed_codex'] = installed_codex
        if any(self._installed_claude(package) for package in packages):
            plan['windows_claude_installed'] = {'minimum_version':list(WINDOWS_CLAUDE_MINIMUM),
                                               'publisher_sha256':WINDOWS_CLAUDE_SIGNER}
        if not reused:
            return digest(plan)
        plan['local_packages'] = sorted(reused)
        return digest(plan)+'.'+'.'.join(plan['local_packages'])

    def _preparation(self):
        os_name,arch,agent,pseudonym = self.key
        suffix = protected_tool_arguments(agent, pseudonym)
        base = dict(kind='protected-tools',os=os_name,architecture=arch,agent=agent,pseudonym=pseudonym,
                    recovery_command='manage protected-tools-preview '+suffix)
        if self.supply is None:
            return dict(base,state='source-verification-required',error=_SOURCE), (), ()
        try:
            self._release_catalog()
            self.system(self.supply.system_mxc)
            native_windows = os_name == 'windows' and sys.platform == 'win32'
            if native_windows:
                from .platforms.windows_architecture import require_windows_protection_build

                require_windows_protection_build()
            selected_codex = None
            if native_windows and agent == 'codex':
                if selected_codex := self.current_verified_codex(verify_search=False):
                    base['installed_codex'] = {key:selected_codex[key] for key in ('sha256','version','rg_sha256')}
                    if not self._known_codex_search((selected_codex['rg_size'], selected_codex['rg_sha256'])):
                        from .platforms.windows_codex_search import RG_ARCHIVE_LIMIT

                        base['rg_verification_download_max_bytes'] = RG_ARCHIVE_LIMIT
            if native_windows and agent == 'codex' and selected_codex is None:
                packages, installed_agent = self.supply.packages, None
            elif selected_codex is None:
                packages, installed_agent = self._choices()
            else:
                packages, installed_agent = self.supply.packages, Path(selected_codex['path']).parent.parent
            if self._existing_agent_required() and installed_agent is None:
                shown = dict(base,state='agent-choice-required',error='protected-tool-agent-choice-required')
                if self._codex_package() is not None:
                    known = installed_codex_packages(self.key[1])
                    members = dict.fromkeys(image.path for package in known for image in package.images)
                    shown.update(qualified_agent_version=self._codex_minimum() if native_windows else ', '.join(row.version for row in known),
                                 required_members=list(members),
                                 npm_missing_members=['bin/codex-exec-server.exe'],
                                 standalone_install_reference='https://learn.chatgpt.com/docs/codex/cli#install-codex')
                return shown, (), packages
            missing, direct = [], []
            for package in packages:
                if native_windows and package.name == 'mxc':
                    location = 'bundled', self._bundled_source(package, self._bundle_layout(package), probe_mxc=True)
                else:
                    location = self._direct_source(package, installed_agent)
                if location:
                    direct.append((package, location))
                elif not self._ready(package):
                    missing.append((package,self._local_source(package)))
            if os_name == 'windows' and any(package.name in ('claude','codex') for package,_ in missing):
                return dict(base,state='agent-choice-required',error='protected-tool-agent-choice-required'), (), packages
            home_ready = self._home_ready()
        except (RecordError,OSError,TimeoutExpired) as error:
            code = error.code if isinstance(error,RecordError) else _ERROR
            shown = dict(base,state='verification-required',error=code)
            return shown, (), ()
        downloads = [package for package,local in missing if local is None]
        download_bytes = sum(package.bytes for package in downloads)
        local_copy_bytes = sum(image.bytes for package,local in missing if local for image in package.images)
        total = sum(image.bytes for package,_ in missing for image in package.images)
        scratch = max((package.bytes for package in downloads if package.format!='raw'),default=0)
        required = total+scratch+STAGING_ALLOWANCE+_FREE_GUARD if missing else 0
        free = shutil.disk_usage(self.entry.home.root).free
        state = 'ready' if home_ready else 'home-setup-required'
        if missing:
            state = 'space-required' if free<required else 'download-required' if downloads else 'local-setup-required'
        if state != 'space-required' and 'rg_verification_download_max_bytes' in base:
            state = 'download-required'
        reused = [package.name for package,local in missing if local is not None]
        return dict(base,state=state,
                    tools=[dict(name=p.name,version=p.version,download_bytes=p.bytes if local is None else 0,
                                local_copy_bytes=sum(image.bytes for image in p.images) if local else 0,
                                source='download' if local is None else local[0]) for p,local in missing]+
                          [dict(name=p.name,version=(selected_codex['version'] if selected_codex and p.name=='codex' else p.version),
                                download_bytes=0,local_copy_bytes=0,
                                source=location[0]) for p,location in direct],
                    download_bytes=download_bytes,local_copy_bytes=local_copy_bytes,required_bytes=required,available_bytes=free,
                    receipt=self._receipt(packages,reused,installed_codex=base.get('installed_codex')),prepare_command='manage protected-tools-prepare '+suffix,
                    login_command='manage protected-tools-login '+suffix), missing, packages

    def preview(self):
        return self._preparation()[0]

    def _verified_image(self, path, pin):
        with self.files.read_stream(path,pin.bytes) as stream:
            _copy(_blocks(stream),None,pin.bytes,pin.sha256)
            if pin.signer is not None:
                self._verify_signature(path,pin.signer)
            else:
                # The portable package descriptor is covered by the signed
                # release pin and is checked again during native startup.
                require(self.key[0]=='windows' and pin.member==pin.path=='codex-package.json',_ERROR)

    def _verify_signature(self, path, signer):
        try:
            self.verify(path,signer)
        except (OSError,TimeoutExpired):
            raise RecordError(_ERROR) from None

    def _install(self, package, *, local=None):
        with TemporaryDirectory(dir=self.root,prefix='fetch-') as temporary:
            # TemporaryDirectory uses an atomically allocated name; the actual
            # publication directory is created with the existing private ACL.
            scratch = Path(temporary)
            stage = self.root/('stage-'+scratch.name.removeprefix('fetch-'))
            self.files.create_directory(stage)
            stage_identity = self.files.directory_identity(stage)
            try:
                if local is not None:
                    self._copy_installed(package,local,stage)
                elif package.format=='raw':
                    require(len(package.images)==1,_ERROR)
                    item, = package.images
                    require(item.signer is not None,_ERROR)
                    with self.files.create_stream(stage/item.path,executable=True) as out:
                        _copy(self.fetch(package),out,item.bytes,item.sha256)
                else:
                    self._extract(package,scratch,stage)
                for image in package.images:
                    self._verified_image(stage/image.path,image)
                self.files.create(stage/'ready.json',canonical_bytes({'package':digest(package_record(package))}))
                self.entry.lease.check()
                self.files.publish_directory(stage,self._folder(package),stage_identity)
            finally:
                # Only this invocation's unpublished private staging is removed.
                if os.path.lexists(stage):
                    if self.files.directory_identity(stage)==stage_identity:
                        shutil.rmtree(stage)

    def _copy_installed(self, package, local, stage):
        from .platforms.windows_protected_tool_sources import open_image

        for image in package.images:
            destination = stage/image.path
            if destination.parent != stage and not destination.parent.is_dir():
                self.files.create_directory(destination.parent)
            with open_image(self.files,local/image.path,image,self.key[1],self._verify_signature) as source:
                with self.files.create_stream(destination,executable=image.signer is not None) as out:
                    _copy(_blocks(source),out,image.bytes,image.sha256)

    def _extract(self, package, scratch, stage):
        require(package.format in ('tar.gz','zip','msix'),_ERROR)
        if package.format == 'msix':
            require(self.key[0]=='windows' and package.archive_signer is not None,_ERROR)
            # Only use the package as an archive. Windows validates it and its
            # exact signer before Colvia extracts the separately signed Node PE.
            path = stage/'download.msix'
            with self.files.create_stream(path) as stream:
                _copy(self.fetch(package),stream,package.bytes,package.sha256)
            with self.files.read_stream(path,package.bytes) as stream:
                self._verify_signature(path,package.archive_signer)
                self._extract_members(package,stream,stage)
            path.unlink()
        else:
            require(package.archive_signer is None,_ERROR)
            path = scratch/'download'
            with path.open('xb') as stream:
                _copy(self.fetch(package),stream,package.bytes,package.sha256)
            with path.open('rb') as stream:
                self._extract_members(package,stream,stage)

    def _extract_members(self, package, stream, stage):
        container = tarfile.open(fileobj=stream,mode='r:gz') if package.format=='tar.gz' else ZipFile(stream)
        with container as archive:
            members = archive.getmembers() if package.format=='tar.gz' else archive.infolist()
            require(len(members)<=8192,_ERROR)
            for image in package.images:
                if package.format=='tar.gz':
                    rows = [row for row in members if row.name==image.member]
                    require(len(rows)==1 and rows[0].isfile() and rows[0].size==image.bytes,_ERROR)
                    source = archive.extractfile(rows[0])
                else:
                    rows = [row for row in members if row.filename==image.member]
                    require(len(rows)==1 and not rows[0].is_dir() and rows[0].file_size==image.bytes,_ERROR)
                    source = archive.open(rows[0])
                output = stage/image.path
                if output.parent != stage and not output.parent.is_dir():
                    self.files.create_directory(output.parent)
                with closing(source),self.files.create_stream(output,executable=image.signer is not None) as stream:
                    _copy(_blocks(source),stream,image.bytes,image.sha256)

    def _login_home(self):
        leaf = 'claude-home' if self.key[2]=='claude-code' else 'codex-home'
        return self.entry.home.root/leaf

    def prepare(self, receipt):
        with self.files.exclusion(self.entry.home.root/'management.lock'):
            with self.entry.lease.hold():
                shown, missing, packages = self._preparation()
                require('receipt' in shown,shown.get('error',_SOURCE))
                _, _, local = receipt.partition('.')
                reused = local.split('.') if local else []
                names = {package.name for package in packages}
                require(set(reused) <= names and len(set(reused)) == len(reused) and
                        self._receipt(packages,reused,installed_codex=shown.get('installed_codex')) == receipt,
                        'protected-tool-preflight-changed')
                require(all(package.name not in reused or source is not None for package,source in missing),
                        'protected-tool-local-source-changed')
                require_space(self.entry.home.root,shown['required_bytes'],'protected-tool-download',
                              code='protected-tool-space-required')
                if missing:
                    if not self.root.exists():
                        self.files.create_directory(self.root)
                    self.files.private_directory(self.root)
                    with write_space(self.root,'protected-tool-download'):
                        for package,source in missing:
                            self._install(package,local=None if source is None else source[1])
                if expected := shown.get('installed_codex'):
                    selected = self.current_verified_codex(prepare_search=True)
                    require(selected is not None and all(selected[key] == value for key,value in expected.items()),
                            'protected-tool-preflight-changed')
                login_home = self._login_home()
                if not login_home.exists():
                    self.files.create_directory(login_home)
                self.files.private_directory(login_home)
                if self.key[2]=='codex' and not self.files.exists(login_home/'config.toml'):
                    self.files.create(login_home/'config.toml',b'')
                return self.preview()

    def _paths(self, packages, installed_agent):
        require(self._home_ready(),'protected-tool-setup-required')
        packages = {package.name:package for package in packages}
        paths, observed = {}, {}
        for role, package, name in self.supply.roles:
            pack = packages[package]
            if direct := self._direct_source(pack,installed_agent):
                folder = direct[1]
            else:
                require(self._ready(pack),'protected-tool-setup-required')
                folder = self._folder(pack)
            item = next(row for row in pack.images if row.path==name)
            paths[role],observed[role] = str(folder/item.path),item.sha256
        if self.supply.system_mxc is not None:
            paths['mxc'],observed['mxc'] = str(_APPLE_SANDBOX),self.supply.system_mxc
        return paths,observed

    def select(self, pins, *, codex_engines=()):
        """Automatic paths for a qualified profile. Existing plan pins are unchanged."""
        require(self.supply is not None,_SOURCE)
        self._release_catalog()
        self.system(self.supply.system_mxc)
        if sys.platform == 'win32' and self._codex_package() is not None:
            selected = self.current_verified_codex()
            require(selected is not None,'protected-tool-agent-choice-required')
            root = Path(selected['path']).parent.parent
            paths, observed = self._paths(self.supply.packages,root)
            require(paths['agent'] == selected['path'] and
                    all(observed[role] == pins[role] for role in ('checker','mxc')),
                    'protected-tool-release-pins-changed')
            return paths
        packages, installed_agent = self._choices(codex_engines=codex_engines)
        require(not self._existing_agent_required() or installed_agent is not None,
                'protected-tool-agent-choice-required')
        paths, observed = self._paths(packages,installed_agent)
        allowed = dict(pins)
        if installed_agent is not None and (self.key[2]=='claude-code' or observed['agent'] in codex_engines):
            allowed['agent'] = observed['agent']
        require(observed==allowed,'protected-tool-release-pins-changed')
        return paths

    def _verify_roles(self, tools, roles):
        require(self.supply is not None,_SOURCE)
        self._release_catalog()
        self.system(self.supply.system_mxc)
        require(self._home_ready(),'protected-tool-setup-required')
        packages = {package.name:package for package in self.supply.packages}
        for role, name, relative in self.supply.roles:
            if role not in roles:
                continue
            pack = packages[name]
            tool = tools[role]
            path = Path(tool['path'])
            if role == 'agent' and name == 'claude':
                if retained := self._retained_claude(path):
                    pack = retained
                elif self.key[0] == 'windows' and not path.is_relative_to(self.root):
                    self.live_claude_version(tool)
                    continue
            if name == 'codex' and not path.is_relative_to(self.root):
                from .platforms.windows_codex_versions import build_for_engine
                fixed = any(item.images[0].sha256 == tool['sha256']
                            for item in installed_codex_packages(self.key[1]))
                if not fixed or (sys.platform == 'win32' and self.uses_installed_codex(tools)):
                    with self.hold_verified_codex(tool):
                        continue
                runtime = build_for_engine(self.key[1],tool['sha256'])
                pack = next(item for item in installed_codex_packages(self.key[1]) if item.version==runtime.version)
                from .platforms.windows_protected_tool_sources import _candidate_roots, hold_package

                root = path.parent.parent
                require(path==root/relative and root in _candidate_roots(pack,self.key[1]),
                        'scoped-git-codex-runtime-changed')
                try:
                    with hold_package(self.files,root,pack,self.key[1],self._verify_signature):
                        pass
                except (OSError,RecordError) as error:
                    raise RecordError('scoped-git-codex-runtime-changed') from error
                self._check_codex_search_path(root,tool['sha256'])
                continue
            image = next(row for row in pack.images if row.path==relative)
            require(tool['sha256']==image.sha256,'protected-tool-release-pins-changed')
            layout = self._bundle_layout(pack)
            if layout and path == self._slot()/layout[0]:
                self._bundled_source(pack,layout)
            else:
                folder = self._folder(pack)
                require(path==folder/image.path and self._ready(pack),'protected-tool-release-pins-changed')
                for row in pack.images:
                    self._verified_image(folder/row.path,row)
        if self.supply.system_mxc is not None and 'mxc' in roles:
            require(tools['mxc']['path']==str(_APPLE_SANDBOX) and
                    tools['mxc']['sha256']==self.supply.system_mxc,'protected-tool-release-pins-changed')

    def verify_foundation(self, tools):
        roles = {'checker','mxc'}
        require(self.key[0] == 'windows' and self.key[2] in ('claude-code','codex') and
                self.supply is not None and roles <= tools.keys() and
                roles <= {role for role,_,_ in self.supply.roles},_SOURCE)
        self._verify_roles(tools,roles)

    def verify_selected(self, tools):
        paths = [Path(tool['path']) for tool in tools.values()]
        if not any(path.is_relative_to(self.root) for path in paths):
            slots = getattr(self.entry.home,'slots',None)
            if self.key[0] != 'windows' or slots is None or not any(
                    path.is_relative_to(slots.root/'slots') for path in paths):
                return
        require(self.supply is not None,_SOURCE)
        roles = {role for role,_,_ in self.supply.roles}
        if self.supply.system_mxc is not None:
            roles.add('mxc')
        require(tools.keys()==roles,'protected-tool-release-pins-changed')
        self._verify_roles(tools,roles)

    def claude_config(self, agent, *, live=False):
        if self.supply is None:
            return None
        _, package, relative = next(role for role in self.supply.roles if role[0]=='agent')
        if package!='claude':
            return None
        pin = next(row for row in self.supply.packages if row.name==package)
        if live:
            require(self.is_live_claude(agent),_SOURCE)
        elif Path(agent) == self._folder(pin)/relative:
            require(self._ready(pin),'protected-tool-setup-required')
        elif not self._retained_claude(agent):
            return None
        return self.claude_login_root()

    def claude_login_root(self):
        # A sealed check needs the excluded login directory, never a live CLI.
        require(self._live_claude_catalog() is not None,_SOURCE)
        location = self._login_home()
        self.files.private_directory(location)
        return location

    def login(self):
        require(self.supply is not None,_SOURCE)
        import sys

        require(sys.stdin.isatty() and sys.stdout.isatty(),'protected-tool-login-terminal-required')
        with self.entry.lease.hold(), ExitStack() as held:
            self._release_catalog()
            self.system(self.supply.system_mxc)
            require(self._home_ready(),'protected-tool-setup-required')
            _, package, relative = next(row for row in self.supply.roles if row[0]=='agent')
            selected = self.current_verified_codex() if self._codex_package() is not None else None
            if selected is not None:
                held.enter_context(self.hold_verified_codex(selected))
                agent = Path(selected['path'])
            else:
                packages, installed_agent = self._choices()
                require(not self._existing_agent_required() or installed_agent is not None,
                        'protected-tool-agent-choice-required')
                pack = next(p for p in packages if p.name==package)
                image = next(i for i in pack.images if i.path==relative)
                agent = self._folder(pack)/image.path if installed_agent is None else installed_agent/image.path
            if selected is None and installed_agent is not None:
                from .platforms.windows_protected_tool_sources import open_image

                for member in pack.images:
                    held.enter_context(open_image(self.files,installed_agent/member.path,member,self.key[1],
                                                  self._verify_signature))
            elif selected is None:
                require(self._ready(pack),'protected-tool-setup-required')
                self._verified_image(agent,image)
            config = self._login_home()
            if self.key[2]=='claude-code':
                if self.key[0]=='windows':
                    from .platforms.windows_scoped_git import _agent_env

                    env = dict(_agent_env(),CLAUDE_CONFIG_DIR=str(config))
                else:
                    from .platforms.darwin_claude_pptx import environment

                    env = dict(environment(config),CLAUDE_CONFIG_DIR=str(config))
                argv = [str(agent),'auth','login']
                if self.key[0] == 'windows' and self.key[3] is True:
                    argv.append('--claudeai')
            else:
                from .platforms.windows_scoped_git import _host_env

                env = dict(_host_env(),CODEX_HOME=str(config))
                argv = [str(agent),'login']
            try:
                result = run(argv,cwd=config,env=env,timeout=300)
            except TimeoutExpired:
                raise RecordError('protected-tool-login-unconfirmed') from None
            require(result.returncode==0,'protected-tool-login-unconfirmed')
        return dict(kind='protected-tools',state='login-command-completed')
