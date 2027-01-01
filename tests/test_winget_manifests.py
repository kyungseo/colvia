from hashlib import sha256
import io
import json
from pathlib import Path
import runpy
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts/winget'))
from package_checks import MACHINE, check_setup_manifest, inspect_removal, removal_entry
from render_manifests import manifest_files


PE_HEADER = 128
RESOURCE_OFFSET = 512
RESOURCE_RVA = 8192


def linked_pe(obj, arch):
    # Model the linker's single resource relocation in a minimal PE32+ fixture.
    length, start = struct.unpack_from('<II', obj, 36)
    image = bytearray(RESOURCE_OFFSET) + obj[start:start+length]
    image[:2] = b'MZ'
    struct.pack_into('<I', image, 60, PE_HEADER)
    struct.pack_into('<4sHH', image, PE_HEADER, b'PE\0\0', MACHINE[arch], 1)
    struct.pack_into('<HH', image, PE_HEADER+20, 240, 0)
    struct.pack_into('<H', image, PE_HEADER+24, 0x20B)
    struct.pack_into('<I', image, PE_HEADER+24+108, 16)
    struct.pack_into('<II', image, PE_HEADER+24+128, RESOURCE_RVA, length)
    struct.pack_into('<8sIIII', image, PE_HEADER+264, obj[20:28], length, RESOURCE_RVA, length, RESOURCE_OFFSET)
    offset, = struct.unpack_from('<I', image, RESOURCE_OFFSET+72)
    struct.pack_into('<I', image, RESOURCE_OFFSET+72, RESOURCE_RVA+offset)
    return image


class ManifestTests(unittest.TestCase):
    def test_linked_setup_manifest_for_both_windows_architectures(self):
        builder = runpy.run_path(str(Path(__file__).resolve().parents[1]/'scripts/winget/build.py'))
        for arch, relocation in (('x64', 3), ('arm64', 2)):
            with self.subTest(arch=arch):
                obj = builder['manifest_object'](arch)
                self.assertEqual((MACHINE[arch], 1), struct.unpack_from('<HH', obj))
                reloc, = struct.unpack_from('<I', obj, 44)
                self.assertEqual((72, 0, relocation), struct.unpack_from('<IIH', obj, reloc))
                image = linked_pe(obj, arch)
                check_setup_manifest(image, PE_HEADER)
                rva, size = struct.unpack_from('<II', image, RESOURCE_OFFSET+72)
                start = RESOURCE_OFFSET + rva - RESOURCE_RVA
                xml = ElementTree.fromstring(image[start:start+size])
                node = xml.find('v:trustInfo/v:security/v:requestedPrivileges/v:requestedExecutionLevel',
                                {'v': 'urn:schemas-microsoft-com:asm.v3'})
                self.assertEqual({'level': 'asInvoker', 'uiAccess': 'false'}, node.attrib)
                for at in (PE_HEADER+24+128, PE_HEADER+264, RESOURCE_OFFSET+16,
                           RESOURCE_OFFSET+40, RESOURCE_OFFSET+72,
                           image.index(b'asInvoker'), image.index(b'false')):
                    damaged = image.copy()
                    damaged[at] ^= 1
                    with self.assertRaises(ValueError, msg=str(at)):
                        check_setup_manifest(damaged, PE_HEADER)

    def test_removal_rejects_missing_or_altered_execution_manifest(self):
        builder = runpy.run_path(str(Path(__file__).resolve().parents[1]/'scripts/winget/build.py'))
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'colvia-uninstall.exe'
            for arch in MACHINE:
                config = json.dumps({
                    'metadata_url': 'https://colvia.github.io/downloads/metadata/',
                    'target_url': 'https://colvia.github.io/downloads/targets/',
                    'target': f'colvia-windows-{arch}.zip',
                }).encode('ascii')
                payload = {'installation.json': config, 'lib/colvia/updates/windows_package.py': b'# fixture'}
                inventory = [{'path': name, 'size': len(content), 'sha256': sha256(content).hexdigest()}
                             for name, content in payload.items()]
                projected = json.dumps(dict(os='windows', architecture=arch, python='runtime/python.exe',
                                            features=['winget-uninstall-v1'], inventory=inventory)).encode('ascii')
                seed_hash = sha256(projected).hexdigest()
                seed = io.BytesIO()
                with ZipFile(seed, 'w') as archive:
                    archive.writestr('winget_entry.py', removal_entry(arch, seed_hash))
                    archive.writestr('payload/manifest.json', projected)
                    for name, content in payload.items():
                        archive.writestr('payload/' + name, content)

                base = linked_pe(builder['manifest_object'](arch), arch)
                absent = base.copy()
                struct.pack_into('<II', absent, PE_HEADER+24+128, 0, 0)
                altered = base.replace(b'uiAccess="false"/>', b'uiAccess="true" />', 1)
                self.assertNotEqual(altered, base)
                for case, image in (('valid', base), ('absent', absent), ('altered', altered)):
                    with self.subTest(arch=arch, case=case):
                        raw = image + seed.getvalue()
                        path.write_bytes(raw)
                        # Pin every case to its own bytes so the PE check rejects the bad declarations.
                        row = dict(exe=path.name, architecture=arch, exe_bytes=len(raw),
                                   exe_sha256=sha256(raw).hexdigest(), seed_bytes=len(seed.getvalue()),
                                   seed_manifest_sha256=seed_hash, seed_members=len(payload) + 2)
                        if case == 'valid':
                            inspect_removal(path, row, arch, projected)
                        else:
                            with self.assertRaisesRegex(ValueError, 'execution manifest'):
                                inspect_removal(path, row, arch, projected)

    def test_each_locale_links_its_privacy_notice(self):
        files = manifest_files('0.7.0', {a: {'exe_sha256': '0'*64} for a in ('x64', 'arm64')})
        self.assertEqual(4, len(files))
        for name, content in files.items():
            kind = next(line.split(": ", 1)[1] for line in content.splitlines() if line.startswith("ManifestType: "))
            self.assertIn(f"winget-manifest.{kind}.", content.splitlines()[0], name)

        links = {name: [row for row in text.splitlines() if row.startswith('PrivacyUrl: ')]
                 for name, text in files.items()}
        base = 'PrivacyUrl: https://colvia.github.io/downloads/privacy/#'
        self.assertEqual({'Colvia.Colvia.yaml': [], 'Colvia.Colvia.installer.yaml': [],
                          'Colvia.Colvia.locale.en-US.yaml': [base+'en'],
                          'Colvia.Colvia.locale.ko-KR.yaml': [base+'ko']}, links)


if __name__ == '__main__':
    unittest.main()
