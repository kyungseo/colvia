#!/usr/bin/env python3
"""Validate official schemas, release URLs, PE files and their exact embedded seeds."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jsonschema import Draft7Validator
import yaml

from package_checks import (
    MACHINE, SCHEMA, check_entry_import, digest, inspect_setup, read_pins, require, setup_name,
)
from render_manifests import manifest_files

SCHEMA_HASHES = {
    'version': '5c9fa37ebe70dd410114157d31e4d9e84451b2bb8890e1c4345b4c690406ee1a',
    'installer': '2caa4cd3a630c284b5ef750522e2e5861f751f376180b89cd29873eb30504ef4',
    'defaultLocale': '734c069c82470e3436d274fb381bfbe03e22f8fbfae2d2dd50df7dc055a3e061',
    'locale': '7d55396c4b88ce2165692d71685eab93189ba24cb20368b3903965d6f91c267a',
}


def validate_manifests(directory, schemas, version, report):
    rendered = manifest_files(version, report)
    require({p.name for p in directory.iterdir()} == set(rendered), 'Expected exactly four manifest files.')
    result = {}
    for name, expected in rendered.items():
        body = (directory/name).read_text(encoding='utf-8')
        require('example.invalid' not in body.casefold(), 'Qualification URL in release manifest.')
        # A release manifest is generated metadata. This also rejects duplicate
        # YAML keys and arbitrary URL edits before loading the semantic schema.
        require(body == expected, 'Release manifest differs from the validated inputs: ' + name)
        value = yaml.safe_load(body)
        kind = value['ManifestType']
        path = schemas/f'manifest.{kind}.{SCHEMA}.json'
        raw = path.read_bytes()
        require(sha256(raw).hexdigest() == SCHEMA_HASHES[kind], 'WinGet schema bytes differ: ' + kind)
        schema = json.loads(raw)
        # WinGet's manifest-type parser requires the documented defaultLocale spelling.
        # The two Microsoft aka.ms aliases resolve to the same pinned defaultLocale schema.
        schema_url = f'https://aka.ms/winget-manifest.{kind}.{SCHEMA}.schema.json'
        schema_id = f'https://aka.ms/winget-manifest.{kind.lower()}.{SCHEMA}.schema.json'
        require(schema['$id'] == schema_id and body.splitlines()[0] == '# yaml-language-server: $schema=' + schema_url,
                'Official schema reference differs.')
        Draft7Validator(schema, format_checker=Draft7Validator.FORMAT_CHECKER).validate(value)
        result[kind] = SCHEMA_HASHES[kind]
    return result


def validate(build_file, binaries, packages, pins_file, manifests, schemas):
    version, pins = read_pins(pins_file)
    report = json.loads(build_file.read_bytes())
    require(report.keys() == pins.keys(), 'Both setup build reports are required.')
    executables = {}
    for arch, pin in pins.items():
        row = report[arch]
        path = binaries/setup_name(version, arch)
        seed = inspect_setup(path, row, arch, pin)
        package = packages/pin['zip']
        require(package.stat().st_size == pin['bytes'] and digest(package) == pin['sha256'],
                'Product ZIP bytes differ from the pin.')
        with ZipFile(package) as archive:
            require(sha256(archive.read('manifest.json')).hexdigest() == pin['manifest_sha256'],
                    'Product manifest differs from the pin.')
            require(all(raw == archive.read(name.removeprefix('payload/'))
                        for name, raw in seed.items()
                        if name.startswith('payload/') and name != 'payload/manifest.json'),
                    'Seed contains a modified product member.')
        check_entry_import(seed, binaries.resolve())
        executables[arch] = dict(sha256=row['exe_sha256'], bytes=row['exe_bytes'],
                                 pe_machine=f'0x{MACHINE[arch]:04x}', host_python_import_only=True)
    checked = validate_manifests(manifests, schemas, version, report)
    return dict(version=version, installers=executables, manifest_schemas=checked)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('build', 'binaries', 'packages', 'pins', 'manifests', 'schemas'):
        parser.add_argument('--' + option, type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(validate(args.build, args.binaries, args.packages, args.pins, args.manifests, args.schemas),
                     indent=2, sort_keys=True))
