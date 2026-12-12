"""Release-owned Windows Codex inventories. A version requires native qualification."""
from dataclasses import dataclass
import re

from ..codec import require
from ..execution import schema


FIXED_VERSION = '0.172.0'
MINIMUM_INSTALLED_VERSION = (0, 172, 0)
WINDOWS_TARGETS = {'x64': 'x86_64-pc-windows-msvc', 'arm64': 'aarch64-pc-windows-msvc'}
_RELEASE_VERSION = re.compile(r'(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})')
_ERROR = 'scoped-git-codex-version-unqualified'


def installed_version_tuple(value):
    match = _RELEASE_VERSION.fullmatch(value) if type(value) is str else None
    if match is None:
        return None
    version = tuple(int(part) for part in match.groups())
    return version if version >= MINIMUM_INSTALLED_VERSION else None


def installed_release_version(leaf, architecture):
    suffix = '-' + WINDOWS_TARGETS[architecture]
    if not leaf.endswith(suffix):
        return None
    version = leaf.removesuffix(suffix)
    return version if installed_version_tuple(version) is not None else None


@dataclass(frozen=True)
class CodexBuild:
    architecture: str
    version: str
    target: str
    core: tuple

    @property
    def engine_sha256(self):
        return self.core[0][2]

    def inventory_sha256(self):
        return schema.digest([list(row) for row in self.core])


_PORTABLE = (
    ('bin/codex.exe',416707888,'3f42b12274b353ecb3ec555e6c8d0a43f6c6cb29c3a546179bc12dee4855deb6'),
    ('bin/codex-code-mode-host.exe',79594800,'183d5bb378b5d230d044265882e697fec199d0eb6bfebb585fb8c95718b78055'),
    ('bin/codex-exec-server.exe',86473520,'d38c0050e669c90579925b8645c8869ebad8283a7f29a681d1ea53620ee2eae6'),
    ('codex-resources/codex-command-runner.exe',8867120,'3005dcd52dd1474c655880a89376456b2237c36e288f62743ef6e26634308f5c'),
    ('codex-resources/codex-windows-sandbox-setup.exe',19801392,'967a0e192d987998dc444e2635168a893d62abaa98cdd8350f7b4c8d33c0f375'),
    ('codex-package.json',261,'c65ab977fc15060f8ff53c8a2c76148a62b4aada1830e04283fe64f0e5e97855'),
)
_ARM64_PORTABLE = (
    ('bin/codex.exe',350394672,'e84e514bc87bd84292d835bc03d037d4b97c40677e368e4c9cadf88113be9015'),
    ('bin/codex-code-mode-host.exe',74046768,'4cf17c05a0cda5d23843d8e58f54d5b5ce6b992e3074419259d0c044f3229120'),
    ('bin/codex-exec-server.exe',73269040,'49e55dae8fa5e3bd0e77890ee5f5b4e0246d4bc282f36f15ef103dd15dfdf31c'),
    ('codex-resources/codex-command-runner.exe',7940400,'fc62ae18a2f4bce23910e2cef125c9425d161a03c6004ec5c47913ea46a2dfc8'),
    ('codex-resources/codex-windows-sandbox-setup.exe',17692464,'e2105fd1a24bd7acebaf93692c4733bdf87c9c67fe9eb4aaf8d9e28490207687'),
    ('codex-package.json',262,'f5530b793939dc18d79421688afccd89b48c71121169e5916f036fd72fa45531'),
)

# Each row preserves the qualified fixed release. An installed package
# is also subject to the independent executable search-path checks.
QUALIFIED_BUILDS = {
    ('x64','0.172.0'): CodexBuild('x64','0.172.0','x86_64-pc-windows-msvc',_PORTABLE),
    ('arm64','0.172.0'): CodexBuild('arm64','0.172.0','aarch64-pc-windows-msvc',_ARM64_PORTABLE),
}

def builds(architecture):
    return tuple(sorted((row for key,row in QUALIFIED_BUILDS.items() if key[0]==architecture),
                        key=lambda row:tuple(map(int,row.version.split('.'))),reverse=True))


def build(architecture, version=FIXED_VERSION):
    row = QUALIFIED_BUILDS.get((architecture,version))
    require(row is not None,_ERROR)
    return row


def build_for_engine(architecture, digest):
    matched = [row for row in builds(architecture) if row.engine_sha256==digest]
    require(len(matched)==1,_ERROR)
    return matched[0]
