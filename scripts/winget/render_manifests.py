#!/usr/bin/env python3
"""Render release manifest files using the exact x64 and ARM64 setup bytes."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from package_checks import (
    HOMEPAGE, MACHINE, PACKAGE, PRIVACY, SCHEMA, SWITCHES, inspect_setup, installer_url, read_pins, require,
)


def manifest_files(version, report):
    def common(kind):
        return (f'# yaml-language-server: $schema=https://aka.ms/winget-manifest.{kind}.{SCHEMA}.schema.json\n'
                f'PackageIdentifier: {PACKAGE}\nPackageVersion: \'{version}\'\n')

    def tail(kind):
        return f'ManifestType: {kind}\nManifestVersion: {SCHEMA}\n'

    installer = common('installer') + f"""InstallerType: exe
Scope: user
ElevationRequirement: elevationProhibited
MinimumOSVersion: 10.0.22000.0
UpgradeBehavior: install
RequireExplicitUpgrade: true
ProductCode: {PACKAGE}
AppsAndFeaturesEntries:
  - DisplayName: Colvia
    Publisher: Colvia
    DisplayVersion: '{version}'
    ProductCode: {PACKAGE}
    InstallerType: exe
InstallerSwitches:
  Silent: {SWITCHES['Silent']}
  SilentWithProgress: {SWITCHES['SilentWithProgress']}
ExpectedReturnCodes:
  - InstallerReturnCode: 87
    ReturnResponse: invalidParameter
  - InstallerReturnCode: 112
    ReturnResponse: diskFull
  - InstallerReturnCode: 1638
    ReturnResponse: downgrade
Installers:
"""
    for arch in MACHINE:
        installer += (f"  - Architecture: {arch}\n    InstallerUrl: '{installer_url(version, arch)}'\n"
                      f"    InstallerSha256: '{report[arch]['exe_sha256'].upper()}'\n")
        if arch == 'x64':
            installer += '    UnsupportedOSArchitectures:\n      - arm64\n'
    files = {f'{PACKAGE}.yaml': common('version') + 'DefaultLocale: en-US\n' + tail('version'),
             f'{PACKAGE}.installer.yaml': installer + tail('installer')}
    for locale, kind, description in (
        ('en-US', 'defaultLocale', 'Plan, review and resume local project work with AI agents.'),
        ('ko-KR', 'locale', 'AI 에이전트와 프로젝트를 계획하고, 결과를 검토하고, 이전 작업을 이어갑니다.'),
    ):
        files[f'{PACKAGE}.locale.{locale}.yaml'] = common(kind) + f"""PackageLocale: {locale}
Publisher: Colvia
PackageName: Colvia
PackageUrl: {HOMEPAGE}
PrivacyUrl: {PRIVACY}#{locale[:2]}
License: Apache-2.0
ShortDescription: {description}
""" + tail(kind)
    return files


def render(build_file, binaries, pins_file, output):
    version, pins = read_pins(pins_file)
    report = json.loads(build_file.read_bytes())
    require(report.keys() == pins.keys(), 'Both setup build reports are required.')
    for arch, row in report.items():
        inspect_setup(binaries/row['exe'], row, arch, pins[arch])
    target = output/'manifests/c/Colvia/Colvia'/version
    target.mkdir(parents=True)
    for name, text in manifest_files(version, report).items():
        (target/name).write_bytes(text.encode('utf-8'))
    return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('build', 'binaries', 'pins', 'output'):
        parser.add_argument('--' + option, type=Path, required=True)
    args = parser.parse_args()
    print(render(args.build, args.binaries, args.pins, args.output))
