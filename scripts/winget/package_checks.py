"""Check the exact release inputs and the reduced seed in a setup EXE."""
from collections import Counter
from hashlib import file_digest, sha256
import io
import json
from pathlib import Path, PurePosixPath
import re
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

MACHINE = {'x64': 0x8664, 'arm64': 0xAA64}
GOARCH = {'x64': 'amd64', 'arm64': 'arm64'}
PACKAGE = 'Colvia.Colvia'
HOMEPAGE = 'https://colvia.github.io/'
PRIVACY = 'https://colvia.github.io/downloads/privacy/'
RELEASES = 'https://github.com/colvia/downloads/releases/download'
ENTRY = Path(__file__).with_name('entry.py')
SCHEMA = '1.28.0'
SWITCHES = {'Silent': '--silent', 'SilentWithProgress': '--silent-with-progress'}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def is_sha(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) is not None


def read_pins(path):
    all_pins = json.loads(path.read_bytes())
    pins = {arch: all_pins['windows-' + arch] for arch in MACHINE}
    releases = {pin['release'] for pin in pins.values()}
    require(len(releases) == 1, 'Both Windows pins must name the same release.')
    version, = releases
    require(re.fullmatch(r'(0|[1-9][0-9]*)(\.(0|[1-9][0-9]*)){2}', version) is not None,
            'Use a numeric three-part public release.')
    for pin in pins.values():
        name = pin['zip']
        require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*\.zip', name) is not None and
                is_sha(pin['sha256']) and is_sha(pin['manifest_sha256']) and
                type(pin['bytes']) is int and pin['bytes'] > 0 and
                type(pin['sequence']) is int and pin['sequence'] > 0, 'Invalid Windows package pin.')
    return version, pins


def setup_name(version, arch):
    return f'colvia-{version}-windows-{arch}-setup.exe'


def installer_url(version, arch):
    return f'{RELEASES}/v{version}/{setup_name(version, arch)}'


def official_config(config, arch):
    for key in ('metadata_url', 'target_url'):
        url = urlsplit(config[key])
        require(url.scheme == 'https' and url.netloc == 'colvia.github.io' and not url.query
                and not url.fragment and url.path.startswith('/downloads/'),
                'Product bootstrap must use the official Colvia HTTPS service.')
    require(config['target'] == f'colvia-windows-{arch}.zip', 'Product bootstrap has the wrong target name.')


def check_target(target, arch, pin):
    descriptor = target['descriptor']
    require(target['architecture'] == arch and target['name'] == f'colvia-windows-{arch}.zip'
            and target['length'] == pin['bytes'] and target['sha256'] == pin['sha256']
            and descriptor == {'version': 1, 'os': 'windows', 'architecture': arch,
                               'channel': target['channel'], 'release': pin['release'],
                               'sequence': pin['sequence'], 'manifest_sha256': pin['manifest_sha256']},
            'Embedded target differs from the pinned Windows package.')


def seed_inside(raw, length):
    require(type(length) is int and length > 22, 'Invalid embedded seed length.')
    end = raw.rfind(b'PK\x05\x06')
    while end >= 0:
        start = end + 22 - length
        if 0 <= start < end and raw[start:start + 4] == b'PK\x03\x04' and raw[end + 20:end + 22] == b'\0\0':
            with ZipFile(io.BytesIO(raw[start:end + 22])) as archive:
                names = archive.namelist()
                require(len(names) == len(set(names)), 'Duplicate seed member.')
                return {name: archive.read(name) for name in names}
        end = raw.rfind(b'PK\x05\x06', 0, end)
    raise ValueError('Cannot locate the exact embedded seed.')


# This installer and its registered uninstaller both require a standard user.
# Embed the privilege declaration as RT_MANIFEST, not as an adjacent file.
SETUP_MANIFEST = b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <assemblyIdentity type="win32" name="Colvia.Setup" version="1.0.0.0" processorArchitecture="*"/>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3">
    <security>
      <requestedPrivileges>
        <requestedExecutionLevel level="asInvoker" uiAccess="false"/>
      </requestedPrivileges>
    </security>
  </trustInfo>
</assembly>
'''


def check_setup_manifest(raw, pe):
    """Check the linked PE32+ resource directory and the exact privilege declaration."""
    error = 'Missing or invalid Colvia setup execution manifest.'
    optional = pe + 24
    count, = struct.unpack_from('<H', raw, pe + 6)
    size, = struct.unpack_from('<H', raw, pe + 20)
    table = optional + size
    require(size >= 136 and table + count * 40 <= len(raw), error)
    require(struct.unpack_from('<I', raw, optional + 108)[0] >= 3, error)
    rva, length = struct.unpack_from('<II', raw, optional + 128)
    sections = [i for i in range(table, table + 40 * count, 40) if raw[i:i+8] == b'.rsrc\0\0\0']
    require(len(sections) == 1 and rva != 0, error)
    virtual_size, base, stored, start = struct.unpack_from('<IIII', raw, sections[0] + 8)
    require(base == rva and 88 <= length == virtual_size <= stored and
            start >= table + count * 40 and start + stored <= len(raw), error)
    data = raw[start:start + length]
    # Single-entry directories: RT_MANIFEST, process manifest ID 1, neutral language.
    for pos, ident, child in ((0, 24, 0x80000018), (24, 1, 0x80000030), (48, 0, 72)):
        require(struct.unpack_from('<HHII', data, pos + 12) == (0, 1, ident, child), error)
    payload, n, _, reserved = struct.unpack_from('<IIII', data, 72)
    require(payload == base + 88 and reserved == 0 and n == len(SETUP_MANIFEST)
            and data[88:88+n] == SETUP_MANIFEST, error)


def _native_seed(path, row, arch):
    raw = path.read_bytes()
    require(len(raw) == row['exe_bytes'] and sha256(raw).hexdigest() == row['exe_sha256'],
            'Setup bytes differ from the build report.')
    require(len(raw) >= 64 and raw[:2] == b'MZ', 'Invalid PE image.')
    offset, = struct.unpack_from('<I', raw, 60)
    require(offset + 26 <= len(raw) and raw[offset:offset + 4] == b'PE\0\0'
            and struct.unpack_from('<H', raw, offset + 4)[0] == MACHINE[arch]
            and struct.unpack_from('<H', raw, offset + 24)[0] == 0x20B,
            'Wrong native PE architecture.')
    check_setup_manifest(raw, offset)
    return seed_inside(raw, row['seed_bytes'])


def removal_entry(arch, seed_hash):
    return (ENTRY.read_bytes().replace(b'@SEED_MANIFEST@', seed_hash.encode('ascii'))
            .replace(b'@REMOVAL_ARCH@', arch.encode('ascii')))


def inspect_removal(path, row, arch, projected):
    """Match the precise reduced payload of the final signed inventory."""
    require(path.name == row['exe'] == 'colvia-uninstall.exe' and
            arch == row['architecture'] and 0 < row['exe_bytes'] <= 48 * 1024**2,
            'Wrong removal helper.')
    seed = _native_seed(path, row, arch)
    digest = sha256(projected).hexdigest()
    require(row['seed_manifest_sha256'] == digest and seed['payload/manifest.json'] == projected and
            seed['winget_entry.py'] == removal_entry(arch, digest),
            'Removal entry or projected manifest differs.')
    manifest = json.loads(projected)
    require(manifest['os'] == 'windows' and manifest['architecture'] == arch and
            manifest['python'] == 'runtime/python.exe' and 'winget-uninstall-v1' in manifest['features'],
            'The helper needs a compatible Windows runtime.')
    official_config(json.loads(seed['payload/installation.json']), arch)
    expected = {'winget_entry.py', 'payload/manifest.json'}
    entries = manifest['inventory']
    expected.update('payload/' + item['path'] for item in entries)
    require(len(entries) + 2 == len(expected) == row['seed_members'] and set(seed) == expected and
            'payload/lib/colvia/updates/windows_package.py' in seed and
            not any(name.startswith(('payload/native/', 'payload/lib/pdf_deps/')) for name in seed),
            'Unexpected removal payload.')
    for item in entries:
        payload = seed['payload/' + item['path']]
        require(len(payload) == item['size'] and sha256(payload).hexdigest() == item['sha256'],
                'Removal seed member differs from its inventory.')
    return seed


def inspect_setup(path, row, arch, pin):
    require(path.name == row['exe'] == setup_name(pin['release'], arch), 'Wrong setup filename.')
    seed = _native_seed(path, row, arch)
    target = json.loads(seed['winget_target.json'])
    require(target == row['target'], 'Embedded target differs from the build report.')
    check_target(target, arch, pin)
    manifest = seed['payload/manifest.json']
    seed_hash = sha256(manifest).hexdigest()
    require(seed_hash == row['seed_manifest_sha256'] and seed['winget_entry.py'] ==
            ENTRY.read_bytes().replace(b'@SEED_MANIFEST@', seed_hash.encode('ascii')), 'Embedded entry or manifest differs.')
    config = json.loads(seed['payload/installation.json'])
    official_config(config, arch)
    require(config['channel'] == target['channel'], 'Embedded channel differs.')
    entries = json.loads(manifest)['inventory']
    expected = {'winget_entry.py', 'winget_target.json', 'payload/manifest.json'}
    expected.update('payload/' + item['path'] for item in entries)
    require(len(entries) + 3 == len(expected) == row['seed_members'] and expected == set(seed)
            and not any(name.startswith(('payload/native/', 'payload/lib/pdf_deps/')) for name in seed),
            'Unexpected or duplicated product payload in the seed.')
    for item in entries:
        payload = seed['payload/' + item['path']]
        require(len(payload) == item['size'] and sha256(payload).hexdigest() == item['sha256'],
                'Seed member differs from its inventory.')
    return seed


def check_entry_import(seed, scratch_parent):
    # Import extracted product modules on this host under a different entry
    # name. The installer entry point and every native action stay uncalled.
    with TemporaryDirectory(dir=scratch_parent, prefix='entry-import-') as directory:
        folder = Path(directory)
        for name, raw in seed.items():
            relative = PurePosixPath(name)
            if name != 'winget_entry.py' and not (name.startswith('payload/lib/colvia/') and name.endswith('.py')):
                continue
            require(not relative.is_absolute() and '..' not in relative.parts and '\\' not in name,
                    'Invalid import probe member.')
            path = folder.joinpath(*relative.parts)
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(raw)
        program = ('import runpy,sys; scope=runpy.run_path(sys.argv[1],run_name="winget_import_check"); '
                   'import inspect; '
                   'inspect.signature(scope["main"]).bind(None, None, False); '
                   'inspect.signature(scope["remove"]).bind(None, None); '
                   'inspect.signature(scope["Trust"]._target_info).bind(None, None, None, None); '
                   'inspect.signature(scope["ReleaseUpdate"]._expectation).bind(None, None, None); '
                   'inspect.signature(scope["Uninstall"]._record).bind(None)')
        subprocess.run([sys.executable, '-IBS', '-c', program, str(folder/'winget_entry.py')],
                       check=True, cwd=folder)
