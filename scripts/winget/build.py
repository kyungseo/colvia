#!/usr/bin/env python3
"""Build unsigned native WinGet installers from exact Colvia Windows packages."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unicodedata
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from package_checks import (
    ENTRY, GOARCH, MACHINE, SETUP_MANIFEST, check_entry_import, check_target, digest, inspect_setup,
    inspect_removal, official_config, read_pins, removal_entry, require, setup_name,
)

def inside_seed(name):
    from colvia.updates.removal_seed import inside_seed as selected

    return selected(name)


def _payload(package, verified, *, removal):
    """Bind every source byte before the build-host import probe."""
    arch = verified.architecture
    with ZipFile(package) as archive:
        raw = archive.read('manifest.json')
        require(sha256(raw).hexdigest() == verified.manifest_sha256, 'Windows bundle changed.')
        manifest = json.loads(raw)
        require(verified.os_name == 'windows' and arch in GOARCH and
                manifest['python'] == 'runtime/python.exe' and
                'winget-uninstall-v1' in manifest['features'],
                'Use a compatible Windows bundle.')
        helper = next((i for i in manifest['inventory'] if i['path'] == 'native/colvia-uninstall.exe'), None)
        if removal:
            require('winget-uninstall-v2' not in manifest['features'] and helper is None,
                    'Start from the Windows build without the helper.')
        elif tuple(map(int, manifest['release'].split('.'))) >= (0, 7, 2):
            require('winget-uninstall-v2' in manifest['features'] and helper is not None and
                    helper['mode'] == '100755' and 0 < helper['size'] <= 48 * 1024**2,
                    'Use the final Windows package with the removal helper.')
        manifest['inventory'] = [item for item in manifest['inventory'] if inside_seed(item['path'])]
        data = {}
        for item in manifest['inventory']:
            content = archive.read(item['path'])
            require(len(content) == item['size'] and sha256(content).hexdigest() == item['sha256'],
                    'Windows seed input changed.')
            data[item['path']] = content
    require('lib/colvia/updates/windows_package.py' in data and 'lib/colvia/updates/winget_target.py' in data,
            'Use an integrated Windows package with the WinGet uninstall contract.')
    config = json.loads(data['installation.json'])
    official_config(config, arch)
    return manifest, data, config


def make_seed(package, verified, pin, destination, canonical_bytes):
    arch = verified.architecture
    require((package.name, verified.length, verified.sha256, verified.manifest_sha256) ==
            (pin['zip'], pin['bytes'], pin['sha256'], pin['manifest_sha256']), 'Windows ZIP differs from its pin.')
    manifest, data, config = _payload(package, verified, removal=False)
    seed_manifest = canonical_bytes(manifest)
    data['manifest.json'] = seed_manifest
    seed_hash = sha256(seed_manifest).hexdigest()
    target = {
        'architecture': arch, 'channel': config['channel'], 'name': config['target'],
        'length': verified.length, 'sha256': verified.sha256,
        'descriptor': {'version': 1, 'os': 'windows', 'architecture': arch, 'channel': config['channel'],
                       'release': manifest['release'], 'sequence': manifest['sequence'],
                       'manifest_sha256': verified.manifest_sha256},
    }
    check_target(target, arch, pin)
    from colvia.updates.winget_target import install_name
    install_name(target)
    parts = {**{'payload/' + name: raw for name, raw in data.items()},
             'winget_entry.py': ENTRY.read_bytes().replace(b'@SEED_MANIFEST@', seed_hash.encode('ascii')),
             'winget_target.json': canonical_bytes(target)}
    check_entry_import(parts, destination.parent)
    _archive(parts, destination)
    return dict(target=target, seed_members=len(parts), seed_bytes=destination.stat().st_size,
                seed_expanded_bytes=sum(map(len, parts.values())), seed_manifest_sha256=seed_hash,
                target_expanded_bytes=verified.expanded_length)


def _archive(parts, destination):
    with ZipFile(destination, 'w') as archive:
        for name, raw in sorted(parts.items()):
            info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o100644 << 16
            archive.writestr(info, raw, compress_type=ZIP_DEFLATED, compresslevel=6)


def _toolchain(source, stage):
    (stage/'tmp').mkdir()
    variables = {key: value for key, value in os.environ.items() if not key.upper().startswith('GO')}
    variables.update(GOENV='off', GOTOOLCHAIN='local', GOPROXY='off', GOWORK='off',
                     GOCACHE=str(stage/'cache'), GOTMPDIR=str(stage/'tmp'))
    toolchain = subprocess.check_output(['go', 'env', 'GOVERSION'], env=variables, text=True).strip()
    for name in ('setup.go', 'system_windows.go'):
        shutil.copyfile(HERE/name, stage/name)
    shutil.copyfile(source/'distribution/foundation-launcher/root_windows.go', stage/'root_windows.go')
    # Build the package: Go omits .syso inputs when given a list of .go files.
    (stage/'go.mod').write_text('module colvia/setup\n\ngo 1.22\n', encoding='ascii')
    return variables, toolchain


def manifest_object(arch):
    """A one-section Windows COFF resource object for Go's internal linker."""
    # Each 16-byte directory has one numeric entry. The high bit points to a
    # child directory. The leaf points to the 16-byte resource data entry.
    def directory(ident, child):
        return struct.pack('<IIHHHHII', 0, 0, 0, 0, 0, 1, ident, child)

    tree = directory(24, 0x80000000 | 24) + directory(1, 0x80000000 | 48) + directory(0, 72)
    leaf = struct.pack('<IIII', 88, len(SETUP_MANIFEST), 65001, 0)
    contents = tree + leaf + SETUP_MANIFEST
    contents += bytes(-len(contents) % 4)
    # Relocate OffsetToData to the final RVA of the XML (IMAGE_REL_*_ADDR32NB).
    relocation = struct.pack('<IIH', len(tree), 0, {'x64': 3, 'arm64': 2}[arch])
    start = 20 + 40  # COFF header and one section header
    reloc = start + len(contents)
    header = struct.pack('<HHIIIHH', MACHINE[arch], 1, 0, reloc + len(relocation), 1, 0, 0)
    section = struct.pack('<8sIIIIIIHHI', b'.rsrc', 0, 0, len(contents), start, reloc, 0, 1, 0, 0x40300040)
    symbol = struct.pack('<8sIhHBB', b'.rsrc', 0, 1, 0, 3, 0)
    return header + section + contents + relocation + symbol + struct.pack('<I', 4)


def _compile(stage, arch, name, row, toolchain):
    variables, version = toolchain
    exe = stage / name
    (stage/'setup.syso').write_bytes(manifest_object(arch))
    tuning = {'GOAMD64': 'v1'} if GOARCH[arch] == 'amd64' else {'GOARM64': 'v8.0'}
    row['toolchain'] = dict(go=version, python=sys.version.split()[0], tuning=tuning)
    subprocess.run(
        ['go', 'build', '-trimpath', '-buildvcs=false', '-ldflags=-s -w',
         '-o', str(exe), '.'],
        cwd=stage, check=True,
        env={**variables, **tuning, 'GOOS': 'windows', 'GOARCH': GOARCH[arch], 'CGO_ENABLED': '0'},
    )
    row.update(exe=exe.name, exe_bytes=exe.stat().st_size, exe_sha256=digest(exe))
    return exe


def build_removal(source, package, output):
    """Build before the final ZIP. This seed has no installer target or ZIP pin."""
    source = source.resolve()
    sys.path.insert(0, str(source/'src'))
    from colvia.codec import canonical_bytes
    from colvia.tree import UNICODE_VERSION
    from colvia.updates.bootstrap import inspect_bundle

    require(unicodedata.unidata_version == UNICODE_VERSION,
            f'Use the release Python with Unicode {UNICODE_VERSION}.')
    verified = inspect_bundle(package)
    arch = verified.architecture
    manifest, data, _ = _payload(package, verified, removal=True)
    parts = {'payload/' + path: raw for path, raw in data.items()}
    projected = canonical_bytes(manifest)
    digest = sha256(projected).hexdigest()
    parts['payload/manifest.json'] = projected
    parts['winget_entry.py'] = removal_entry(arch, digest)
    output = output.resolve()
    output.mkdir()
    with TemporaryDirectory(dir=output, prefix='.removal-') as directory:
        stage = Path(directory)
        check_entry_import(parts, stage)
        seed = stage/'seed.zip'
        _archive(parts, seed)
        row = dict(architecture=arch, seed_members=len(parts), seed_bytes=seed.stat().st_size,
                   seed_manifest_sha256=digest)
        exe = _compile(stage, arch, 'colvia-uninstall.exe', row, _toolchain(source, stage))
        inspect_removal(exe, row, arch, projected)
        exe.rename(output/exe.name)
    return row


def build(source, packages, pins_file, output):
    source = source.resolve()
    output = output.resolve()
    sys.path.insert(0, str(source/'src'))
    from colvia.codec import canonical_bytes
    from colvia.tree import UNICODE_VERSION
    from colvia.updates.bootstrap import inspect_bundle

    require(unicodedata.unidata_version == UNICODE_VERSION,
            f'Use the release Python with Unicode {UNICODE_VERSION}.')
    version, pins = read_pins(pins_file)
    inputs = {}
    for path in packages:
        bundle = inspect_bundle(path)
        arch = bundle.architecture
        require(bundle.os_name == 'windows' and arch in pins and arch not in inputs,
                'Provide exactly one native x64 ZIP and one native ARM64 ZIP.')
        inputs[arch] = (path, bundle)
    require(inputs.keys() == pins.keys(), 'Both Windows ZIPs are required.')
    output.mkdir()
    result = {}
    with TemporaryDirectory(dir=output, prefix='.build-') as directory:
        stage = Path(directory)
        toolchain = _toolchain(source, stage)
        for arch, (package, bundle) in inputs.items():
            row = make_seed(package, bundle, pins[arch], stage/'seed.zip', canonical_bytes)
            exe = _compile(stage, arch, setup_name(version, arch), row, toolchain)
            inspect_setup(exe, row, arch, pins[arch])
            result[arch] = row
        for row in result.values():
            (stage/row['exe']).rename(output/row['exe'])
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('source', 'output'):
        parser.add_argument('--' + option, type=Path, required=True)
    parser.add_argument('--pins', type=Path)
    parser.add_argument('--removal-only', action='store_true')
    parser.add_argument('packages', nargs='+', type=Path)
    args = parser.parse_args()
    if args.removal_only:
        if args.pins is not None or len(args.packages) != 1:
            parser.error('--removal-only requires one prebuilt package and no final pins')
        result = build_removal(args.source, args.packages[0], args.output)
    else:
        if args.pins is None or len(args.packages) != 2:
            parser.error('setup requires --pins and two final packages')
        result = build(args.source, args.packages, args.pins, args.output)
    print(json.dumps(result, indent=2, sort_keys=True))
