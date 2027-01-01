from pathlib import Path
import runpy
import struct
import sys
import unittest
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts/winget'))
from package_checks import MACHINE, check_setup_manifest
from render_manifests import manifest_files


class ManifestTests(unittest.TestCase):
    def test_linked_setup_manifest_for_both_windows_architectures(self):
        builder = runpy.run_path(str(Path(__file__).resolve().parents[1]/'scripts/winget/build.py'))
        for arch, relocation in (('x64', 3), ('arm64', 2)):
            with self.subTest(arch=arch):
                obj = builder['manifest_object'](arch)
                self.assertEqual((MACHINE[arch], 1), struct.unpack_from('<HH', obj))
                length, start, reloc = struct.unpack_from('<III', obj, 36)
                self.assertEqual((72, 0, relocation), struct.unpack_from('<IIH', obj, reloc))
                # Model the linker's single resource relocation in a minimal PE32+ fixture.
                pe, raw, rva = 128, 512, 8192
                image = bytearray(raw) + obj[start:start+length]
                struct.pack_into('<H', image, pe+6, 1)
                struct.pack_into('<H', image, pe+20, 240)
                struct.pack_into('<I', image, pe+24+108, 16)
                struct.pack_into('<II', image, pe+24+128, rva, length)
                struct.pack_into('<8sIIII', image, pe+264, obj[20:28], length, rva, length, raw)
                offset, size = struct.unpack_from('<II', image, raw+72)
                struct.pack_into('<I', image, raw+72, rva+offset)
                check_setup_manifest(image, pe)
                xml = ElementTree.fromstring(image[raw+offset:raw+offset+size])
                node = xml.find('v:trustInfo/v:security/v:requestedPrivileges/v:requestedExecutionLevel',
                                {'v': 'urn:schemas-microsoft-com:asm.v3'})
                self.assertEqual({'level': 'asInvoker', 'uiAccess': 'false'}, node.attrib)
                for at in (pe+24+128, pe+264, raw+16, raw+40, raw+72,
                           image.index(b'asInvoker'), image.index(b'false')):
                    damaged = image.copy()
                    damaged[at] ^= 1
                    with self.assertRaises(ValueError, msg=str(at)):
                        check_setup_manifest(damaged, pe)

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
