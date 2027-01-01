"""Tool supply identities carried by the installed runtime's signed inventory."""
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Image:
    member: str
    path: str
    bytes: int
    sha256: str
    signer: str | None


@dataclass(frozen=True)
class Package:
    name: str
    version: str
    url: str
    bytes: int
    sha256: str
    format: str
    images: tuple[Image, ...]
    archive_signer: str | None = None


@dataclass(frozen=True)
class ToolSupply:
    packages: tuple[Package, ...]
    roles: tuple[tuple[str, str, str], ...]
    system_mxc: str | None = None


INVENTORY_PATH = 'lib/colvia/protected-tool-supply.json'
BUNDLED_MXC_PATH = 'native/protected-tools/wxc-exec.exe'
BUNDLED_MXC_LICENSE = 'licenses/microsoft-mxc-sdk-LICENSE.md'
BUNDLED_NODE_PATH = 'native/protected-tools/node.exe'
BUNDLED_NODE_LICENSE = 'licenses/nodejs-LICENSE.txt'
_NODE_LICENSE_PINS = {
    'arm64': 'd9c4eeda951d6d08f4aa1316b61aafcf67e6da5f79b18f8edeb56fa6abdc038c',
    'x64': 'ed34dd8e3f0a78dbaf00d0444ce8e285b015b765379c2e17880455f70370f8e9',
}
BUNDLED_MXC_LICENSE_SHA256 = 'd9a1b1e30d633d5732ea18e3cba9538d293ebc53e1a9e4e96ab739e0c5c4f1cb'
APPLE_SANDBOX_PATH = '/usr/bin/sandbox-exec'
APPLE_SANDBOX_REQUIREMENT = 'anchor apple and identifier "com.apple.sandbox-exec"'


_ANTHROPIC = 'anchor apple generic and identifier "com.anthropic.claude-code" and certificate leaf[subject.OU] = "Q6L2SF6YDW"'
_NODE = 'anchor apple generic and identifier "node" and certificate leaf[subject.OU] = "HX7739G8FX"'
MAC_PPTX_INSTALLED_NODE = '894ae01870116658d6b7e55b0af48100b27f2929cd42a9da3b75be23efa7197e'
MAC_PPTX_NODE_ARCHIVE_SHA256 = 'fceeebf57c1f4f18aa6aa92114e60e3a55fa8a31210fffac52a2886b24a957c6'
MAC_PPTX_NODE_BYTES = 122786048
MAC_PPTX_NODE_PATH = 'native/protected-tools/node'
MAC_PPTX_NODE_LICENSE = 'licenses/nodejs-LICENSE.txt'
MAC_PPTX_NODE_LICENSE_SHA256 = '0d3371e921ea91519c5fb046f169eb2fb3ac3a9cee53d06a7e87604425dc491b'
CLAUDE_STREAM_IMAGE_SHA256 = '20acc3551e32efebaca0a3baba9902a3215545fe0b50fa692de593b3fb31b91f'
MAC_PPTX_CLAUDE_MINIMUM = (2, 1, 340)


def mac_pptx_in_place(tools):
    return tools.get('checker',{}).get('sha256') == MAC_PPTX_INSTALLED_NODE


_MAC_CLAUDE = Image('','claude',309636336,CLAUDE_STREAM_IMAGE_SHA256,_ANTHROPIC)
_MAC_NODE = Image('node-v18.20.5-darwin-arm64/bin/node','node',88074480,'28a0affbf239e6bdb31d5cc441461db96185879e8e557820f8ed29073bd052fb',_NODE)

_WINDOWS_CODEX_SIGNER = '940daa150a65c9ba5fc0faf1ecaa3c4b7cd639001dd64d78fa8e796c0a62e02e'
_WINDOWS_MXC_SIGNERS = {
    'arm64': 'c30b441672c82883d92eddac6d24cb57e9960bda4486c7fb5865e74157f35850',
    'x64': 'd33927e4dda9b91def9f8ed282549a49217ed8cacf54577a690963cbc5eff3ed',
}
_WINDOWS_ARM64_NODE_SIGNER = 'c5fcd42a6c30187ec384b99ee8b9a86c9c934782341ca91c2564e0c0e4ae5bb5'
WINDOWS_X64_NODE_SHA256 = '86fc4785327db5f5c7558dc6156c543b433c313e813a222e088086222ab4afa6'
_WINDOWS_X64_NODE_SIGNER = '0291c110bfd8fd8a2d048ca5cb39490fd718714b9cbfa3e1ff8b9cfb2d8521bc'
WINDOWS_CLAUDE_MINIMUM = (2, 1, 333)
WINDOWS_CLAUDE_SIGNER = '2cdf778dedb1386ae824af40644a2e0a914c3c3c185079487072536771c843ef'
_WINDOWS_CLAUDE = {
    'arm64': (402147488, '5cf3682f8c44019dcd419ff0a46e997135b4bcbbb2363805529b4922f37a928d'),
    'x64': (416165024, '6d4de3f08b06ffd0170c6104500fb70d432dad62316f641cf1fb523c99ac9b17'),
}
_WINDOWS_CODEX_ARCHIVES = {
    'arm64': ('aarch64',201213323,'6aa686d9ac16cc171b8207273ac20eb9321bf3963f2801722045e906c00ea804'),
    'x64': ('x86_64',218274372,'b723674d7caf26a3f55121a02d6cad8f3ac8ddf5860747a6edde1c904cf593af'),
}
_WINDOWS_ROLES = (
    ('mxc','mxc','wxc-exec.exe'),
    ('checker','node','node.exe'),
)


def _windows_mxc(arch):
    from .platforms.windows_scoped_git import _ARM64_MXC, _MXC

    size, digest = (7278440, _ARM64_MXC) if arch == 'arm64' else (12700472, _MXC)
    return Package(
        'mxc','1.1.0','https://github.com/microsoft/mxc/releases/download/v1.1.0/mxc-release-binaries.zip',
        533829612,'31a44963e288e3af23bc2e7e350608ed28f7c76b922ee7a7f1758a486dda37b3','zip',
        (Image(f'{arch}/wxc-exec.exe','wxc-exec.exe',size,digest,_WINDOWS_MXC_SIGNERS[arch]),),
    )


def windows_mxc_image(architecture):
    image, = _windows_mxc(architecture).images
    return image


def _windows_checker(arch):
    if arch == 'arm64':
        node = Image('','node.exe',81067848,
                     'c7225670c3f477778e18c43a55867f7a0d76468221245e5981ab80eb953c8102',
                     _WINDOWS_ARM64_NODE_SIGNER)
        return Package('node','24.18.0','https://nodejs.org/dist/v24.18.0/win-arm64/node.exe',
                       node.bytes,node.sha256,'raw',(node,))
    node = Image('','node.exe',93944648,WINDOWS_X64_NODE_SHA256,_WINDOWS_X64_NODE_SIGNER)
    return Package('node','24.22.3','https://nodejs.org/dist/v24.22.3/win-x64/node.exe',
                   node.bytes,node.sha256,'raw',(node,))


def windows_node_image(architecture):
    image, = _windows_checker(architecture).images
    return image


def windows_node_license_sha256(architecture):
    return _NODE_LICENSE_PINS[architecture]


def _windows_codex_supply(arch):
    from .platforms.windows_codex_native_inputs import PORTABLE

    upstream, size, digest = _WINDOWS_CODEX_ARCHIVES[arch]
    codex = Package(
        'codex','0.172.0','https://github.com/openai/codex/releases/download/rust-v0.172.0/'
        f'codex-package-{upstream}-pc-windows-msvc.tar.gz',size,digest,'tar.gz',
        tuple(Image(member,member,member_size,member_digest,_WINDOWS_CODEX_SIGNER if member.endswith('.exe') else None)
              for member,member_size,member_digest in PORTABLE[arch]),
    )
    return ToolSupply((codex,_windows_mxc(arch),_windows_checker(arch)),
                      (('agent','codex','bin/codex.exe'),*_WINDOWS_ROLES))


def x64_codex_verification_package():
    # Supply for the protected qualification probe only. Ordinary Work
    # uses native installed-tool qualification.
    version = '0.175.0'
    signer = '87cd17ecd3016604e7d12360c4dc39240097aff9cdf2d623b8efb9d2e737864b'
    members = (
        ('bin/codex.exe', 378520880, '69d0b85808aac67e80670ac1ef90f608957f8fb0460ecbb3c88c16d100c39403'),
        ('bin/codex-code-mode-host.exe', 67964720, 'ce5210d322b749d8482311851d54a89972332b2635126f1e54ec88fb905f60aa'),
        ('bin/codex-exec-server.exe', 86025008, 'b0667b7635b8a5c5a590cc1b063e52e6509a6c43ea87ddc76f17b8e07b011456'),
        ('codex-resources/codex-command-runner.exe', 2265904,
         '91124616ff59639ab942db6b64e5f82ba3bd78fa78687161e981ed2efd669bc0'),
        ('codex-resources/codex-windows-sandbox-setup.exe', 8744240,
         '442b653dce5f74b769480089db5c28e3c40ab4f3a76d3ec696bd136e7dcb150f'),
        ('codex-package.json', 261, 'fb71ce1fd863dde13aa1c7f83c636cbd45e37548585d5d929ff483276d397040'),
    )
    return Package(
        'codex', version,
        'https://github.com/openai/codex/releases/download/rust-v0.175.0/'
        'codex-package-x86_64-pc-windows-msvc.tar.gz',
        198048919, 'd573b2f9ccf380d05a1628b2e17c991230e7efa7064c6899c98653c019a51886',
        'tar.gz',
        tuple(Image(name, name, size, digest, signer if name.endswith('.exe') else None)
              for name, size, digest in members),
    )


# Fixed package records keep historical plans and retained tools verifiable.
# New installed Work uses provider and native qualification.
_ADDITIONAL_INSTALLED_CODEX_PACKAGES = {}


def installed_codex_packages(architecture):
    from .platforms.windows_codex_versions import FIXED_VERSION, builds
    from .codec import require

    fixed = _windows_codex_supply(architecture).packages[0]
    known = dict(_ADDITIONAL_INSTALLED_CODEX_PACKAGES.get(architecture,{}),**{FIXED_VERSION:fixed})
    packages = []
    for row in builds(architecture):
        package = known.get(row.version)
        if package is None:
            continue
        require(tuple((image.path,image.bytes,image.sha256) for image in package.images)==row.core and
                all(image.signer is not None for image in package.images if image.path.endswith('.exe')),
                'protected-tool-release-pins-changed')
        packages.append(package)
    return tuple(packages)


def _windows_claude_supply(arch):
    size, digest = _WINDOWS_CLAUDE[arch]
    image = Image('','claude.exe',size,digest,WINDOWS_CLAUDE_SIGNER)
    claude = Package('claude','2.1.333',f'https://downloads.claude.ai/claude-code-releases/2.1.333/win32-{arch}/claude.exe',
                     size,digest,'raw',(image,))
    return ToolSupply((claude,_windows_mxc(arch),_windows_checker(arch)),
                      (('agent','claude','claude.exe'),*_WINDOWS_ROLES))


_ARM64_CODEX_SUPPLY = _windows_codex_supply('arm64')
_X64_CODEX_SUPPLY = _windows_codex_supply('x64')

MAC_CODEX_PROFILE = 'colvia-mac-codex-pseudonym-v1'
MAC_CODEX_VERSION = '0.179.0'
MAC_CODEX_IMAGES = {
    name:dict(sha256=digest,cdhash=cdhash,requirement='anchor apple generic and identifier "'
              +name+'" and certificate leaf[subject.OU] = "2DC432GLL2"')
    for name,digest,cdhash in (
        ('codex','dff4bebb18d09865a49a8175b4872cbeebeef752e60cdce0d061fa94ad5ab7bf',
         '71b26ff7757f04bdc045b552592d742da9d86aed'),
        ('codex-code-mode-host','688664cd7a94fd10e14f5620356fef2114141ddd419e0da50c7d6aacffd332cf',
         '1638c5eae216c1c7571e7fba9867480ffff09460'),
    )
}

# The trial profile remains a record identity. It has no shipping supply.
MAC_CODEX_COPY_KEY = ('macos','arm64','codex',True)

SUPPLIES = {
    ('windows','arm64','codex',False): _ARM64_CODEX_SUPPLY,
    ('windows','arm64','codex',True): _ARM64_CODEX_SUPPLY,
    ('windows','x64','codex',False): _X64_CODEX_SUPPLY,
    ('windows','x64','codex',True): _X64_CODEX_SUPPLY,
    ('windows','arm64','claude-code',False): _windows_claude_supply('arm64'),
    ('windows','x64','claude-code',False): _windows_claude_supply('x64'),
    ('macos','arm64','claude-code',True): ToolSupply(
        (Package('claude','2.1.340','https://downloads.claude.ai/claude-code-releases/2.1.340/darwin-arm64/claude',
                 _MAC_CLAUDE.bytes,_MAC_CLAUDE.sha256,'raw',(_MAC_CLAUDE,)),
         Package('node','18.20.5','https://nodejs.org/dist/v18.20.5/node-v18.20.5-darwin-arm64.tar.gz',
                 40415555,'bdfeaf59dbf29aec08c0c66130edf0a8a17014b4f2997727641dfd0b58b51f48',
                 'tar.gz',(_MAC_NODE,))),
        (('agent','claude','claude'),('checker','node','node')),
        system_mxc='10cf4a46a575e4747d2419cf343800db0d11ae6e6e9b8415998d3d8f336b2a92'),
}


# Capability evidence is independent of the byte-exact physical inventory.
# Never derive eligibility from a caller, environment variable, CLI path, or
# availability of the same executables for ordinary Work.
# Native controller receipts for this candidate (status, policy, SDK and Job
# closure). Each Work still needs its own login, tool checks and sealed review.
WINDOWS_CLAUDE_COPY_EVIDENCE = {
    ('windows','x64','claude-code'): 'edf3d2526c18b81fab8e32b868105628e8327fa9b2a3fe1d093da15c686ee17c',
    ('windows','arm64','claude-code'): 'e057bd50beb7cfa894d444cfeba41aaec12ccc837da2fc20da03f771e08a3742',
}


# Qualify a new runtime and its review reader together. Never infer trust
# from a higher version number or from ordinary Work's installed tools.
WINDOWS_COPY_RELEASES = ('0.7.1', '0.7.2')


def qualified_windows_copy_release(release):
    return type(release) is str and release in WINDOWS_COPY_RELEASES


def windows_claude_copy_supported(key):
    if key not in (('windows','x64','claude-code'), ('windows','arm64','claude-code')):
        return False
    proof = WINDOWS_CLAUDE_COPY_EVIDENCE.get(key)
    return (type(proof) is str and len(proof) == 64 and
            all(c in '0123456789abcdef' for c in proof))


def mac_codex_copy_registered():
    return MAC_CODEX_COPY_KEY in SUPPLIES


def supply_for(key, *, entry):
    if key == MAC_CODEX_COPY_KEY:
        verified = getattr(getattr(entry, 'lease', None), 'verified', None)
        if getattr(verified, 'release', None) != '0.7.1':
            return None
    if key[0] == 'windows' and key[2:] == ('claude-code', True):
        verified = getattr(getattr(entry, 'lease', None), 'verified', None)
        if not (qualified_windows_copy_release(getattr(verified, 'release', None))
                and windows_claude_copy_supported(key[:3])):
            return None
        return SUPPLIES[(*key[:3], False)]
    return SUPPLIES.get(key)


def package_record(package):
    result = asdict(package)
    result['images'] = list(result['images'])
    if package.archive_signer is None:
        del result['archive_signer']
    return result


def supply_record(supply):
    return dict(packages=[package_record(package) for package in supply.packages],
                roles=[list(role) for role in supply.roles],system_mxc=supply.system_mxc)


def release_inventory(os_name, architecture):
    rows = []
    for key, supply in sorted(SUPPLIES.items()):
        system, arch, agent, pseudonym = key
        if (system,arch)!=(os_name,architecture):
            continue
        row = dict(agent=agent,pseudonym=pseudonym,**supply_record(supply))
        if key == MAC_CODEX_COPY_KEY:
            row['explicit_in_place'] = dict(profile=MAC_CODEX_PROFILE,version=MAC_CODEX_VERSION,
                images={k:dict(v) for k,v in MAC_CODEX_IMAGES.items()},checker_sha256=MAC_PPTX_INSTALLED_NODE,
                sandbox=APPLE_SANDBOX_PATH,requirement=APPLE_SANDBOX_REQUIREMENT)
        if (system, arch, agent, pseudonym) == ('macos','arm64','claude-code',True):
            row['explicit_in_place'] = {
                'agent_minimum_version':'.'.join(map(str,MAC_PPTX_CLAUDE_MINIMUM)),
                'agent_signature_requirement':_ANTHROPIC,
                'checker_version':'24.23.0','checker_sha256':MAC_PPTX_INSTALLED_NODE}
        if system == 'windows':
            if agent == 'claude-code':
                row['existing_agent'] = {
                    'minimum_version': '.'.join(map(str, WINDOWS_CLAUDE_MINIMUM)),
                    'authenticode_signer_sha256': WINDOWS_CLAUDE_SIGNER,
                }
            else:
                from .platforms.windows_codex_versions import MINIMUM_INSTALLED_VERSION

                row['existing_agent'] = {
                    'minimum_version': '.'.join(map(str, MINIMUM_INSTALLED_VERSION)),
                    'layout': 'official-standalone',
                }
        if supply.system_mxc is not None:
            row['os_tool'] = {'path':APPLE_SANDBOX_PATH,'sha256':supply.system_mxc,
                              'signing_requirement':APPLE_SANDBOX_REQUIREMENT}
        rows.append(row)
    return dict(version=1,os=os_name,architecture=architecture,profiles=rows)
