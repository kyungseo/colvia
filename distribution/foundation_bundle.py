"""Prepare an unsigned normalized release bundle, without installation/signing.

Inputs are explicit normalized runtime and verifier trees, native entry, trust
anchor and public-guide mapping. Upstream archive interpretation, entitlement and
release trust are separate steps. The output is not a publicly qualified asset.
"""
from pathlib import Path
import hashlib,os,stat,zipfile
from colvia.guide_topics import GUIDE_FILES, LOCAL_REMOVAL_SCRIPTS
from colvia.codec import RecordError,canonical_bytes,require
from colvia.tree import canonical_entries
from colvia.worker_state import path_namespace
from colvia.updates.bootstrap import inspect_bundle
from colvia.updates.package import _portable
from colvia.updates.slots import supported_python_version
from colvia.storage.sqlite import runtime_capabilities,_token


GUIDE_PAGES=('overview','install','tutorial','work','git','records','maintenance','architecture','reference',
             'pseudonym-copy','knowledge-portal','support')


_PPTX_COMMON = ('platforms/pptx_pseudonym_driver.py',)
_PPTX_WINDOWS = (
    'platforms/windows_pptx_pseudonym_provider.py',
    'platforms/windows_pseudonym_owner_review.py',
)
_PPTX_MAC = (
    'platforms/darwin_claude_pptx.py',
    'platforms/darwin_claude_pptx_backend.py',
    'platforms/darwin_pptx_in_place.py',
    'platforms/darwin_pseudonym_review.py',
    'platforms/darwin_pseudonym_recorded_review.py',
    'platforms/darwin_pptx_sealed.py',
)
_PPTX_PLATFORM_MODULES = {
    ('windows', 'arm64'): _PPTX_WINDOWS,
    ('windows', 'x64'): _PPTX_WINDOWS,
    ('macos', 'arm64'): _PPTX_MAC,
}
_PPTX_VENDOR = '_copydesk'
_PPTX_SOURCE = frozenset((
    'answer_names.py', 'quote_candidates.py', 'review_masks.py', 'text_render.py',
    'engine/__init__.py', 'engine/copy_docx.py', 'engine/copy_docx_structure.py', 'engine/copy_names.py',
    'engine/copy_office.py', 'engine/copy_ooxml.py', 'engine/copy_pptx.py',
    'engine/copy_xlsx.py', 'engine/omissions.py',
))
_PDF_SOURCE = frozenset(('pdf_regions.py', 'pdf_scan_text.py'))
_PDF_ATTRIBUTION = (
    b'\nPDF text extraction includes third-party Python packages. Their notices are in '
    b'lib/pdf_deps/*.dist-info, alongside the installed dependencies.\n'
)
_PPTX_NOTICES = {
    'LICENSE': '84b3dd1e952fc560fa38e0a39447d191b599ffdd64ed5f24434c53330638de17',
    'THIRD-PARTY.md': 'd9924813e7215cfd21aaddf575c1d5ceb54eccb007a104183bdee94d6463ddbc',
    'licenses/Colvia-Apache-2.0.txt': 'cc473bcfccb9e982e3d0d0856d6ecd750f5d8c1637ab11830efb0e052782e7b1',
}
_PPTX_NOTICE_PREFIX = 'licenses/copydesk/'
_PPTX_ATTRIBUTION = (
    b'\nProtected PPTX conversion uses Copydesk Apache-2.0 components. '
    b'See licenses/copydesk/LICENSE and licenses/copydesk/THIRD-PARTY.md.\n'
)


def pptx_release_members(source, os_name, architecture):
    """Package the protected PPTX implementation and its original notices together."""
    providers = _PPTX_PLATFORM_MODULES.get((os_name, architecture))
    if providers is None:
        return {}, {}
    code = source/'src/colvia'
    vendor = code/_PPTX_VENDOR
    notice_root = source/'distribution/third-party/copydesk'
    provider = {name: code/name for name in (*_PPTX_COMMON, *providers)}
    if not any(path.exists() or path.is_symlink() for path in (*provider.values(), vendor, notice_root)):
        return {}, {}

    files = {path.relative_to(vendor).as_posix(): path for path in vendor.rglob('*.py')
             if '__pycache__' not in path.parts}
    core_files = files.keys() - _PDF_SOURCE
    require(core_files in (_PPTX_SOURCE, _PPTX_SOURCE | {'__init__.py'})
            and (not files.keys() & _PDF_SOURCE or _PDF_SOURCE <= files.keys())
            and all(path.is_file() for path in provider.values()),
            'bundle-pptx-source-incomplete')
    modules = {f'lib/colvia/{_PPTX_VENDOR}/{name}': path for name, path in files.items()}
    modules.update({f'lib/colvia/{name}': path for name,path in provider.items()})

    notices = {}
    for name, expected in _PPTX_NOTICES.items():
        path = notice_root/name
        require(path.is_file(), 'bundle-pptx-notice-missing')
        notices[_PPTX_NOTICE_PREFIX + name] = path, expected
    return modules, notices


def guide_sources(source):
    """Map foundation guides to installed destinations; never reuse the legacy index."""
    source=Path(source)
    return {'README.md':source/'distribution/foundation-guides/README.md',
            'manual/en/README.md':source/'distribution/foundation-guides/en.md',
            'manual/ko/README.md':source/'distribution/foundation-guides/ko.md',
            **{f'manual/{language}/{page}.md':source/'manual'/language/f'{page}.md'
               for language in ('en','ko') for page in GUIDE_PAGES},
            **{f'manual/assets/gallery/{name}':source/'manual/assets/gallery'/name
               for name in ('guide-copy-ko.png','guide-copy-en.png',
                            'guide-portal-ko.png','guide-portal-en.png')}}


def wrapper(module):
    require(module in ('managed_entry','manager_entry'),'bundle-wrapper-module')
    return ("# Colvia dedicated-runtime entry; invoked with -I -B.\n"
            "from pathlib import Path\nimport sys\n"
            "# Keep redirected output independent of the host ANSI code page.\n"
            "sys.stdout.reconfigure(encoding='utf-8', errors=sys.stdout.errors)\n"
            "sys.stderr.reconfigure(encoding='utf-8', errors=sys.stderr.errors)\n"
            "sys.path.insert(0,str(Path(__file__).absolute().parent/'lib'))\n"
            f"from colvia.{module} import main\n"
            "if __name__=='__main__':raise SystemExit(main())\n").encode()


def _windows_pe_subsystem(stream, architecture, *, invalid, wrong_architecture):
    def read_at(offset, size):
        stream.seek(offset)
        data = stream.read(size)
        require(len(data) == size, invalid)
        return data

    require(read_at(0, 2) == b'MZ', invalid)
    pe = int.from_bytes(read_at(60, 4), 'little')
    require(read_at(pe, 4) == b'PE\x00\x00', invalid)
    machine = int.from_bytes(read_at(pe + 4, 2), 'little')
    require(machine == {'arm64': 0xaa64, 'x64': 0x8664}[architecture], wrong_architecture)
    optional_size = int.from_bytes(read_at(pe + 20, 2), 'little')
    require(optional_size >= 70 and read_at(pe + 24, 2) == b'\x0b\x02', invalid)
    subsystem = int.from_bytes(read_at(pe + 24 + 68, 2), 'little')
    stream.seek(0)
    return subsystem


def check_windows_launcher(stream, architecture):
    subsystem = _windows_pe_subsystem(stream, architecture,
        invalid='bundle-launcher-executable-invalid', wrong_architecture='bundle-launcher-architecture')
    require(subsystem == 3, 'bundle-launcher-console-required')
    stream.seek(60)
    pe = int.from_bytes(stream.read(4), 'little')
    stream.seek(pe + 6)
    count = int.from_bytes(stream.read(2), 'little')
    stream.seek(pe + 20)
    offset = int.from_bytes(stream.read(2), 'little')
    require(0 < count <= 96, 'bundle-launcher-executable-invalid')
    stream.seek(pe + 24 + offset)
    sections = [stream.read(40) for _ in range(count)]
    require(any(section[:8].rstrip(bytes(1)) == b'.rsrc' and len(section) == 40
                and int.from_bytes(section[16:20], 'little') > 0 for section in sections),
            'bundle-launcher-icons-required')
    stream.seek(0)


def check_windows_receiver(stream, architecture):
    """Read the PE header before hashing this same input for the inventory."""
    subsystem = _windows_pe_subsystem(stream, architecture,
        invalid='bundle-notice-executable-invalid', wrong_architecture='bundle-notice-architecture')
    require(subsystem == 2, 'bundle-notice-gui-required')


def _identity(path):
    info=path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink==1,'bundle-input-not-regular')
    return info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns,info.st_mode


def windows_removal_guide(architecture):
    from colvia.updates.bootstrap import _windows_parent_check
    from colvia.updates.windows_local_removal import render_windows_local_removal

    machine = {'arm64': '0xAA64', 'x64': '0x8664'}[architecture]
    options = r"""param(
    [Parameter(Mandatory=$true)][ValidateSet('uninstall','purge','uninstall-resume','purge-resume')][string]$Action,
    [Parameter(Mandatory=$true)][string]$Operation,
    [Parameter(Mandatory=$true)][string]$Receipt,
    [Alias('Proof')][string]$LocalRemovalProof = '',
    [Alias('ProofSha256')][string]$LocalRemovalProofSha256 = '',
    [switch]$ExcludeUnavailable
)
$OnlineRemovalRecovery = $false
$managerArgs = @(('bootstrap-' + $Action), '--operation', $Operation)
"""
    return (options + _windows_parent_check(machine) + render_windows_local_removal(architecture)).encode('utf-8')


def _check_uninstall_helper(path, record, architecture, manifest):
    # Recheck the built PE and its actual embedded archive, including the
    # removal-only entry. An installer for this same ZIP would be circular.
    import importlib.util
    from colvia.updates.removal_seed import inside_seed

    checker = Path(__file__).resolve().parents[1] / 'scripts/winget/package_checks.py'
    spec = importlib.util.spec_from_file_location('winget_package_checks', checker)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    projected = dict(manifest, features=[f for f in manifest['features'] if f != 'winget-uninstall-v2'],
                     inventory=[e for e in manifest['inventory'] if inside_seed(e['path'])])
    try:
        module.inspect_removal(path, record, architecture, canonical_bytes(projected))
    except (TypeError, ValueError, KeyError, zipfile.BadZipFile) as error:
        raise RecordError('bundle-uninstaller-mismatch') from error


def assemble(*,source,runtime,verifier,native_entry,anchor,configuration,guides,licenses,output,
             release,sequence,os_name,architecture,python_entry,python_version,sqlite_version,notice_app=None,
             document_assets=False,windows_notice_entry=None,windows_group_runner=None,windows_group_runner_license=None,
             windows_protected_mxc=None,windows_protected_node=None,windows_codex_archive=None,
             windows_codex_verification_archive=None,pdf_wheels=None,windows_arm64_group=False,
             macos_protected_node=None,macos_protected_node_license=None,
             windows_uninstall_entry=None,windows_uninstall_record=None):
    source,runtime,verifier,native_entry,anchor,output=map(Path,(source,runtime,verifier,native_entry,anchor,output))
    _token(release);require(type(sequence) is int and sequence>0,'bundle-sequence-invalid')
    require((os_name,architecture) in (('macos','arm64'),('windows','arm64'),('windows','x64')),'bundle-platform-unavailable')
    require(supported_python_version(os_name,architecture,python_version),'bundle-python-version')
    require(output.is_absolute() and output.parent.is_dir() and not os.path.lexists(output),'bundle-new-output-required')
    require(type(guides) is dict and {'manual/en/README.md','manual/ko/README.md'}<=set(guides),'bundle-guides-required')
    require(type(licenses) is dict and {'LICENSE','THIRD_PARTY_NOTICES.md'}<=set(licenses),'bundle-notices-required')
    require(type(configuration) is dict and set(configuration)=={'channel','metadata_url','target_url','target'},'bundle-update-configuration')
    from colvia.updates.trust import _url,_target
    _token(configuration['channel']);_target(configuration['target'])
    require(all(_url(configuration[k])==configuration[k] for k in ('metadata_url','target_url')),'bundle-update-origin')
    require(type(windows_arm64_group) is bool and (
        not windows_arm64_group or (os_name,architecture)==('windows','arm64')
        and windows_protected_mxc is not None), 'bundle-group-runner-platform')
    require(type(document_assets) is bool,'bundle-document-option')
    require(not document_assets or (os_name,architecture)==('macos','arm64'),'bundle-document-platform')
    if os_name == 'windows':
        require(windows_notice_entry is not None, 'bundle-windows-notice-entry-required')
    inputs={};generated={};identities={};captured={}
    def add(name,path,*,execution_asset=False):
        name=_portable(name);path=Path(path)
        require(execution_asset or not (name.casefold()=='execution' or name.casefold().startswith('execution/')),'bundle-execution-namespace')
        require(name not in inputs and name not in generated,'bundle-path-collision')
        require(path.is_absolute(),'bundle-input-absolute-required')
        for parent in (path,*path.parents):require(not parent.is_symlink(),'bundle-input-symlink')
        identities[name]=_identity(path);inputs[name]=path
    def tree(root,prefix,*,python_only=False,exclude=()):
        require(root.is_absolute() and root.is_dir() and not root.is_symlink(),'bundle-tree-required')
        require(output!=root and root not in output.parents,'bundle-output-inside-input')
        for path in sorted(root.rglob('*')):
            relative=path.relative_to(root)
            # Interpreter-created cache is not a release input.
            if '__pycache__' in relative.parts:continue
            if relative.parts[0] in exclude or relative.as_posix() in exclude:continue
            require(not path.is_symlink(),'bundle-input-symlink')
            if path.is_dir():continue
            if python_only and path.suffix!='.py':continue
            add(prefix+'/'+relative.as_posix(),path)
    # Keep the source attribution in the same verified inventory as the product.
    require(os.path.lexists(source/'NOTICE'), 'bundle-notices-required')
    add('NOTICE', source/'NOTICE')
    require(identities['NOTICE'][2] > 0 and not identities['NOTICE'][-1] & 0o111, 'bundle-notice-invalid')
    if os_name == 'macos':
        from colvia.release_protected_tools import MAC_PPTX_NODE_PATH, MAC_PPTX_NODE_LICENSE

        require(macos_protected_node is not None, 'bundle-macos-node-required')
        require(macos_protected_node_license is not None, 'bundle-macos-node-license-required')
        add(MAC_PPTX_NODE_PATH,macos_protected_node)
        add(MAC_PPTX_NODE_LICENSE,macos_protected_node_license)
    else:
        require(macos_protected_node is None and macos_protected_node_license is None,
                'bundle-macos-node-platform')
    tree(source/'src/colvia','lib/colvia',python_only=True,
         exclude=(_PPTX_VENDOR, *_PPTX_COMMON, *_PPTX_WINDOWS, *_PPTX_MAC))
    if (source/'src/colvia/release_protected_tools.py').is_file():
        from colvia.release_protected_tools import INVENTORY_PATH, release_inventory

        generated[INVENTORY_PATH] = canonical_bytes(release_inventory(os_name,architecture))
    if windows_codex_archive is not None:
        from colvia.platforms.windows_codex_search import PROOF_PATH, package_proof
        from colvia.release_protected_tools import installed_codex_packages

        require((os_name,architecture) == ('windows','x64'),'bundle-codex-search-platform')
        original = Path(windows_codex_archive)
        identity = _identity(original)
        matches = [row for row in installed_codex_packages(architecture)
                   if row.bytes == identity[2]]
        require(len(matches) == 1,'bundle-codex-search-archive')
        generated[PROOF_PATH] = package_proof(original,matches[0])
        require(_identity(original) == identity,'bundle-input-changed')
    if windows_codex_verification_archive is not None:
        from colvia.platforms.windows_codex_search import VERIFICATION_PROOF_PATH, package_proof
        from colvia.release_protected_tools import x64_codex_verification_package

        require((os_name, architecture) == ('windows', 'x64'), 'bundle-codex-search-platform')
        original = Path(windows_codex_verification_archive)
        identity = _identity(original)
        generated[VERIFICATION_PROOF_PATH] = package_proof(original, x64_codex_verification_package())
        require(_identity(original) == identity, 'bundle-input-changed')
    if (source/'src/colvia/recorded_review.py').is_file():
        # A new release needs a reader for the records it writes itself.
        from colvia.recorded_review import _policy

        from colvia.updates.completion import VERSION

        # Local fixture bundles also use opaque labels without a version.
        if VERSION.fullmatch(release):
            for provider in (('claude-code', 'codex') if os_name == 'windows' else ('claude-code',)):
                _policy(release, (os_name, architecture, provider))
            # A later Windows release must qualify both writing and reading
            # copies. Ordinary Claude Work alone does not cover this route.
            if os_name == 'windows' and release != '0.7.0':
                from colvia.release_protected_tools import qualified_windows_copy_release, windows_claude_copy_supported

                key = (os_name, architecture, 'claude-code')
                require(qualified_windows_copy_release(release) and windows_claude_copy_supported(key),
                        'scoped-git-release-unqualified')
                _policy(release, key, pseudonym=True)
    if (source/'src/colvia/updates/completion.py').is_file():
        from colvia.updates.completion import HIGHLIGHTS_PATH, package_highlights

        highlights = package_highlights(release, os_name, architecture)
        if highlights is not None:
            generated[HIGHLIGHTS_PATH] = canonical_bytes(highlights)
    pptx_modules,pptx_notices=pptx_release_members(source,os_name,architecture)
    for name,path in pptx_modules.items():add(name,path)
    for name,(path,_) in pptx_notices.items():add(name,path)
    require(not os.path.lexists(verifier/'pdf_deps'),'bundle-pdf-verified-wheels-required')
    if pdf_wheels is not None:
        from distribution.foundation_pdf import pdf_dependency_members

        required = {f'lib/colvia/{_PPTX_VENDOR}/{name}' for name in _PDF_SOURCE}
        require(required <= pptx_modules.keys(),'bundle-pdf-source-incomplete')
        pdf_members = pdf_dependency_members(pdf_wheels,os_name,architecture)
        require(not generated.keys() & pdf_members.keys(),'bundle-path-collision')
        generated.update(pdf_members)
    tree(runtime,'runtime');tree(verifier,'lib')
    if (source/'src/colvia/agent_skills.py').is_file():
        from colvia.agent_skills import ASSET, LIMIT

        skill = source/'distribution'/ASSET
        add(ASSET, skill)
        require(not skill.stat().st_mode & 0o111 and len(skill.read_bytes()) <= LIMIT,
                'bundle-agent-skill-invalid')
    for filename in GUIDE_FILES.values():
        add('adapters/colvia-work/'+filename, source/'adapters/foundation-work'/filename)
    if (source/'src/colvia/updates/local_removal.py').is_file():
        filename = LOCAL_REMOVAL_SCRIPTS[os_name]
        member = 'adapters/colvia-work/'+filename
        if os_name == 'macos':
            add(member, source/'distribution/macos-local-removal.pl')
        else:
            generated[member] = windows_removal_guide(architecture)
    executable='native/colvia.exe' if os_name=='windows' else 'native/colvia'
    add(executable,native_entry);add('trust/root.json',anchor)
    branded_windows = os_name == 'windows' and (source/'src/colvia/platforms/windows_brand.py').is_file()
    if branded_windows:
        from colvia.platforms.windows_brand import (NOTICE_ICON_MEMBER, NOTICE_ICON_SHA256,
                                                    WINDOW_ICON_MEMBER, WINDOW_ICON_SHA256)

        for member, name, digest in (
            (NOTICE_ICON_MEMBER, 'png/icon-256.png', NOTICE_ICON_SHA256),
            (WINDOW_ICON_MEMBER, 'colvia.ico', WINDOW_ICON_SHA256),
        ):
            asset = source/'assets/brand'/name
            add(member, asset)
            require(hashlib.sha256(asset.read_bytes()).hexdigest() == digest, 'bundle-brand-asset-changed')
    if windows_notice_entry is not None:
        require(os_name=='windows','bundle-notice-platform')
        add('native/colvia-notice.exe',windows_notice_entry)
    helper = 'native/colvia-uninstall.exe'
    require((windows_uninstall_entry is None) == (windows_uninstall_record is None),
            'bundle-uninstaller-record-required')
    if windows_uninstall_entry is not None:
        require(os_name == 'windows', 'bundle-uninstaller-platform')
        require(isinstance(windows_uninstall_record, dict), 'bundle-uninstaller-record-required')
        add(helper, windows_uninstall_entry)
        require(0 < identities[helper][2] <= 48 * 1024**2, 'bundle-uninstaller-size')
    if notice_app is not None:
        from colvia.updates.notice_app import PARTS,PREFIX
        require(os_name=='macos','bundle-notice-platform')
        notice_app=Path(notice_app);found={p.relative_to(notice_app).as_posix() for p in notice_app.rglob('*') if not p.is_dir()}
        require(found==set(PARTS),'bundle-notice-inventory')
        for part in PARTS:add(PREFIX+part,notice_app/part)
    for name,path in {**guides,**licenses}.items():add(name,path)
    require(not set(guides)&set(licenses),'bundle-path-collision')
    generated.update({'manager.py':wrapper('manager_entry'),'product.py':wrapper('managed_entry'),
        'installation.json':canonical_bytes(dict(version=1,**configuration,anchor='trust/root.json',native_entry=executable))})
    require((windows_group_runner is None)==(windows_group_runner_license is None),'bundle-group-runner-license-required')
    if windows_group_runner is not None:
        from colvia.group_windows_runner import MXC_RUNNER, MXC_SHA256
        require((os_name,architecture)==('windows','x64'),'bundle-group-runner-platform')
        runner_license='licenses/microsoft-mxc-sdk-LICENSE.md'
        add(MXC_RUNNER,windows_group_runner)
        add(runner_license,windows_group_runner_license)
    if windows_protected_mxc is not None:
        from colvia.release_protected_tools import (
            BUNDLED_MXC_PATH, BUNDLED_MXC_LICENSE, BUNDLED_MXC_LICENSE_SHA256, windows_mxc_image,
        )

        require(os_name=='windows','bundle-protected-mxc-platform')
        require(BUNDLED_MXC_LICENSE in inputs,'bundle-protected-mxc-license-required')
        add(BUNDLED_MXC_PATH,windows_protected_mxc)
    bundled_node_path = None
    if windows_protected_node is not None:
        from colvia.release_protected_tools import (
            BUNDLED_NODE_PATH, BUNDLED_NODE_LICENSE, windows_node_image, windows_node_license_sha256,
        )

        require(os_name=='windows','bundle-protected-node-platform')
        require(BUNDLED_NODE_LICENSE in licenses,'bundle-protected-node-license-required')
        bundled_node_path = BUNDLED_NODE_PATH
        add(bundled_node_path,windows_protected_node)
    worker_members={}
    if document_assets:
        from distribution.document_worker import MEMBERS,archive_bytes
        from colvia.execution.assets import ASSETS,DESCRIPTOR
        def capture(name,limit):
            path=inputs[name];require(identities[name][2]<=limit,'bundle-capture-limit')
            with path.open('rb') as stream:raw=stream.read(limit+1)
            require(_identity(path)==identities[name] and len(raw)==identities[name][2] and len(raw)<=limit,'bundle-input-changed')
            captured[name]=(path,hashlib.sha256(raw).hexdigest());return raw
        worker_members={name:capture('lib/'+name,1048576) for name in MEMBERS}
        generated[ASSETS['worker'][0]]=archive_bytes(worker_members)
        for role,source_name in (('parser','marked.umd.js'),('parser_license','marked-LICENSE.md'),('profile','worker.sb.in'),('runtime_profile','official-codex-macos.sb')):
            name,limit=ASSETS[role];add(name,source/'runtime/official'/source_name,execution_asset=True)
            raw=capture(name,limit)
            require(identities[name][-1]&0o111==0,'bundle-document-mode')
        # Preserve the exact reviewed template, including necessary OS paths.
        # Installation-specific substitutions belong to the future supervisor.
        profile=capture(ASSETS['profile'][0],ASSETS['profile'][1]).decode('utf-8')
        for raw_profile in (profile,capture(ASSETS['runtime_profile'][0],ASSETS['runtime_profile'][1]).decode('utf-8')):
            require('/Users/' not in raw_profile and '/home/' not in raw_profile and str(source) not in raw_profile,'bundle-profile-private-path')
        for marker in ('@@ANCESTOR_METADATA_LITERALS@@','@@APPROVED_INPUT_READ_LITERALS@@','@@EXACT_WRITE_TARGET_AND_SWAP@@'):
            require(profile.count(marker)==1,'bundle-profile-template')
        notice=capture('THIRD_PARTY_NOTICES.md',1048576)
        generated['THIRD_PARTY_NOTICES.md']=notice+b'\nDocument Markdown parser attribution: execution/marked-LICENSE.md (bundled marked JavaScript library).\n'
        del inputs['THIRD_PARTY_NOTICES.md']
        resources={}
        for role,(name,limit) in ASSETS.items():
            raw=generated[name] if name in generated else capture(name,limit)
            require(0<len(raw)<=limit,'bundle-document-size')
            resources[role]=dict(path=name,size=len(raw),sha256=hashlib.sha256(raw).hexdigest(),mode='100644')
        generated[DESCRIPTOR]=canonical_bytes(dict(version=1,os=os_name,architecture=architecture,resources=resources))
    attributions = []
    if pptx_notices:
        attributions.append(_PPTX_ATTRIBUTION)
    if pdf_wheels is not None:
        attributions.append(_PDF_ATTRIBUTION)
    if bundled_node_path is not None:
        attributions.append(f'\nProtected Windows execution includes Node.js. See {BUNDLED_NODE_LICENSE}.\n'.encode('ascii'))
    if macos_protected_node is not None:
        attributions.append(f'\nMac pseudonym copy checks include Node.js. See {MAC_PPTX_NODE_LICENSE}.\n'.encode('ascii'))
    if attributions:
        name='THIRD_PARTY_NOTICES.md'
        if name in generated:
            notice = generated[name]
        else:
            path=inputs.pop(name)
            with path.open('rb') as stream:
                notice=stream.read(1048577)
            require(_identity(path)==identities[name] and len(notice)==identities[name][2] and
                    len(notice)<=1048576,'bundle-input-changed')
        generated[name]=notice.rstrip(b'\n')+b'\n'+b''.join(attributions)
    require(not set(generated)&set(inputs),'bundle-path-collision')
    names=sorted(set(inputs)|set(generated));path_namespace(names)
    if os_name == 'windows':
        from colvia.updates.windows_payload import PINNED_INVENTORY_LIMIT, pinned_inventory_size

        # The full-hash fallback remains available to already installed slots.
        # Release bundles must fit the pinned inventory used for Windows notices.
        require(pinned_inventory_size([*names, 'manifest.json']) <= PINNED_INVENTORY_LIMIT,
                'bundle-windows-pinned-inventory-limit')
    require(len(names)<=100000 and 'runtime/'+_portable(python_entry) in inputs,'bundle-python-entry-missing')
    inventory=[];total=0
    for name in names:
        h=hashlib.sha256();size=0
        if name in generated:raw=generated[name];h.update(raw);size=len(raw);mode='100644'
        else:
            path=inputs[name]
            with path.open('rb') as stream:
                if name=='native/colvia-notice.exe':
                    check_windows_receiver(stream,architecture)
                if name == helper:
                    require(_windows_pe_subsystem(stream, architecture, invalid='bundle-uninstaller-invalid',
                            wrong_architecture='bundle-uninstaller-architecture') == 3, 'bundle-uninstaller-subsystem')
                if branded_windows and name == executable:
                    check_windows_launcher(stream, architecture)
                if name == bundled_node_path:
                    subsystem = _windows_pe_subsystem(stream, architecture,
                        invalid='bundle-protected-node-executable-invalid',
                        wrong_architecture='bundle-protected-node-architecture')
                    require(subsystem == 3,'bundle-protected-node-console-required')
                while raw:=stream.read(1024*1024):h.update(raw);size+=len(raw);require(size<=1024**3,'bundle-file-limit')
            require(_identity(path)==identities[name] and size==identities[name][2],'bundle-input-changed')
            mode='100755' if name == bundled_node_path or identities[name][-1]&0o111 else '100644'
        if name in (executable,'runtime/'+python_entry,'native/colvia-notice.exe',helper):require(mode=='100755','bundle-executable-required')
        total+=size;require(total<=4*1024**3,'bundle-size-limit')
        inventory.append(dict(path=name,kind='regular',size=size,sha256=h.hexdigest(),mode=mode))
    indexed_inputs={row['path']:row for row in inventory}
    for name,(_,expected) in pptx_notices.items():
        require(indexed_inputs[name]['sha256']==expected,'bundle-pptx-notice-identity')
    if windows_group_runner is not None:
        require(indexed_inputs[MXC_RUNNER]['sha256']==MXC_SHA256,'bundle-group-runner-identity')
        require(indexed_inputs[runner_license]['sha256']=='d9a1b1e30d633d5732ea18e3cba9538d293ebc53e1a9e4e96ab739e0c5c4f1cb',
                'bundle-group-runner-license-identity')
    if windows_protected_mxc is not None:
        stored = indexed_inputs[BUNDLED_MXC_PATH]
        expected = windows_mxc_image(architecture)
        require((stored['sha256'],stored['size'],stored['mode']) == (expected.sha256,expected.bytes,'100755'),
                'bundle-protected-mxc-identity')
        require(indexed_inputs[BUNDLED_MXC_LICENSE]['sha256'] == BUNDLED_MXC_LICENSE_SHA256,
                'bundle-protected-mxc-license-identity')
    if windows_arm64_group:
        from colvia.platforms.windows_architecture import pe_architecture

        for name in sorted(set(inputs)):
            if (name == BUNDLED_MXC_PATH or name.startswith('runtime/') and
                    Path(name).suffix.casefold() in ('.exe', '.dll', '.pyd')):
                with inputs[name].open('rb') as stream:
                    require(pe_architecture(stream) == 'arm64', 'bundle-group-runtime-machine-mismatch')
    if macos_protected_node is not None:
        from colvia.release_protected_tools import (
            MAC_PPTX_INSTALLED_NODE, MAC_PPTX_NODE_BYTES, MAC_PPTX_NODE_PATH,
            MAC_PPTX_NODE_LICENSE, MAC_PPTX_NODE_LICENSE_SHA256,
        )

        row = indexed_inputs[MAC_PPTX_NODE_PATH]
        require((row['sha256'],row['size'],row['mode']) ==
                (MAC_PPTX_INSTALLED_NODE,MAC_PPTX_NODE_BYTES,'100755'),'bundle-macos-node-identity')
        license_row = indexed_inputs[MAC_PPTX_NODE_LICENSE]
        require((license_row['sha256'], license_row['mode']) == (MAC_PPTX_NODE_LICENSE_SHA256, '100644'),
                'bundle-macos-node-license-identity')
    if bundled_node_path is not None:
        stored = indexed_inputs[bundled_node_path]
        expected = windows_node_image(architecture)
        require((stored['sha256'],stored['size']) == (expected.sha256,expected.bytes),
                'bundle-protected-node-identity')
        require(indexed_inputs[BUNDLED_NODE_LICENSE]['sha256'] == windows_node_license_sha256(architecture),
                'bundle-protected-node-license-identity')
    for name,raw in worker_members.items():require(indexed_inputs['lib/'+name]['sha256']==hashlib.sha256(raw).hexdigest(),'bundle-worker-source-drift')
    for name,(path,digest) in captured.items():require(_identity(path)==identities[name] and hashlib.sha256(path.read_bytes()).hexdigest()==digest,'bundle-input-changed')
    features = ['official-execution', 'managed-uninstall']
    if notice_app is not None or os_name == 'windows':
        features.append('native-notices')
    if os_name == 'windows':
        features.append('winget-uninstall-v1')
    if windows_uninstall_entry is not None:
        features.append('winget-uninstall-v2')
    if windows_arm64_group:
        features.append('windows-arm64-group-v1')
    caps=sorted(runtime_capabilities());description=dict(version=1,release=release,sequence=sequence,os=os_name,architecture=architecture,
        python='runtime/'+python_entry,python_version=python_version,sqlite_version=sqlite_version,
        manager='manager.py',product='product.py',read_capabilities=caps,write_capabilities=caps,features=sorted(features),inventory=canonical_entries(inventory))
    if windows_uninstall_entry is not None:
        require(indexed_inputs[helper]['sha256'] == windows_uninstall_record.get('exe_sha256'),
                'bundle-uninstaller-identity')
        _check_uninstall_helper(inputs[helper], windows_uninstall_record, architecture, description)
    manifest=canonical_bytes(description)
    require(len(manifest)<=4*1024**2,'bundle-manifest-limit')
    generated['manifest.json']=manifest;indexed={e['path']:e for e in inventory}
    # Preserve incomplete output on any failure for diagnosis; never publish an
    # asset URL or signing metadata from a partially prepared ZIP.
    with output.open('xb') as destination:
        with zipfile.ZipFile(destination,'w',compression=zipfile.ZIP_DEFLATED) as archive:
            for name in sorted(set(inputs)|set(generated)):
                item=zipfile.ZipInfo(name,(1980,1,1,0,0,0));item.compress_type=zipfile.ZIP_DEFLATED
                mode=0o755 if name in indexed and indexed[name]['mode']=='100755' else 0o644
                item.external_attr=(stat.S_IFREG|mode)<<16;item.file_size=len(generated[name]) if name in generated else indexed[name]['size']
                h=hashlib.sha256();size=0
                with archive.open(item,'w') as target:
                    if name in generated:raw=generated[name];target.write(raw);h.update(raw);size=len(raw)
                    else:
                        with inputs[name].open('rb') as stream:
                            while raw:=stream.read(1024*1024):target.write(raw);h.update(raw);size+=len(raw)
                if name in indexed:require(size==indexed[name]['size'] and h.hexdigest()==indexed[name]['sha256'],'bundle-input-changed')
                if name in inputs:require(_identity(inputs[name])==identities[name],'bundle-input-changed')
        destination.flush();os.fsync(destination.fileno())
    for name,(path,digest) in captured.items():require(_identity(path)==identities[name] and hashlib.sha256(path.read_bytes()).hexdigest()==digest,'bundle-input-changed')
    bundle=inspect_bundle(output)
    return dict(state='prepared-unsigned',length=bundle.length,sha256=bundle.sha256,manifest_sha256=bundle.manifest_sha256,
                os=os_name,architecture=architecture,entries=len(inventory),runtime_execution_verified=False)
