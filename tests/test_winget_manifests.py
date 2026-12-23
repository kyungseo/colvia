from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts/winget'))
from render_manifests import manifest_files


class ManifestTests(unittest.TestCase):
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
