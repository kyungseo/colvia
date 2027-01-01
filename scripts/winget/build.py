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
    official_config, read_pins, require, setup_name,
)

def inside_seed(name):
    from colvia.updates.removal_seed import inside_seed as selected

    return selected(name)


def make_seed(package, verified, pin, destination, canonical_bytes):
    arch = verified.architecture
    require((package.name, verified.length, verified.sha256, verified.manifest_sha256) ==
            (pin['zip'], pin['bytes'], pin['sha256'], pin['manifest_sha256']), 'Windows ZIP differs from its pin.')
    with ZipFile(package) as archive:
        manifest = json.loads(archive.read('manifest.json'))
        config = json.loads(archive.read('installation.json'))
        data = {item['path']: archive.read(item['path']) for item in manifest['inventory'] if inside_seed(item['path'])}

    official_config(config, arch)
    require(verified.os_name == 'windows' and manifest['python'] == 'runtime/python.exe' and
            'winget-uninstall-v1' in manifest['features'] and
            'lib/colvia/updates/windows_package.py' in data and
            'lib/colvia/updates/winget_target.py' in data,
            'Use an integrated Windows package with the WinGet uninstall contract.')
    manifest['inventory'] = [item for item in manifest['inventory'] if item['path'] in data]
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
    with ZipFile(destination, 'w') as archive:
        for name, raw in sorted(parts.items()):
            info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o100644 << 16
            archive.writestr(info, raw, compress_type=ZIP_DEFLATED, compresslevel=6)
    return dict(target=target, seed_members=len(parts), seed_bytes=destination.stat().st_size,
                seed_expanded_bytes=sum(map(len, parts.values())), seed_manifest_sha256=seed_hash,
                target_expanded_bytes=verified.expanded_length)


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
        for arch, (package, bundle) in inputs.items():
            row = make_seed(package, bundle, pins[arch], stage/'seed.zip', canonical_bytes)
            (stage/'setup.syso').write_bytes(manifest_object(arch))
            exe = stage/setup_name(version, arch)
            tuning = {'GOAMD64': 'v1'} if GOARCH[arch] == 'amd64' else {'GOARM64': 'v8.0'}
            row['toolchain'] = dict(go=toolchain, python=sys.version.split()[0], tuning=tuning)
            subprocess.run(
                ['go', 'build', '-trimpath', '-buildvcs=false', '-ldflags=-s -w',
                 '-o', str(exe), '.'],
                cwd=stage, check=True,
                env={**variables, **tuning, 'GOOS': 'windows', 'GOARCH': GOARCH[arch], 'CGO_ENABLED': '0'},
            )
            row.update(exe=exe.name, exe_bytes=exe.stat().st_size, exe_sha256=digest(exe))
            inspect_setup(exe, row, arch, pins[arch])
            result[arch] = row
        for row in result.values():
            (stage/row['exe']).rename(output/row['exe'])
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('source', 'pins', 'output'):
        parser.add_argument('--' + option, type=Path, required=True)
    parser.add_argument('packages', nargs=2, type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.packages, args.pins, args.output), indent=2, sort_keys=True))
