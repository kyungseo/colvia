"""Exercise Formula preparation with local bytes and no installation."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


PREPARE = Path(__file__).with_name("prepare.py")
ARCHIVE_SHA = "a" * 64
TARGET_ORIGIN = "https://colvia.github.io/downloads/preview/macos-arm64/targets/"
TARGET = f"{TARGET_ORIGIN}{ARCHIVE_SHA}.colvia-macos-arm64.zip"
INSTALLER = "install-macos-arm64.sh"


class PrepareFormulaTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.formula = root / "colvia-setup.rb"
        self.installer = root / INSTALLER
        self.pin_file = root / "SUPPLY-PINS.json"
        self.checksums = root / "SHA256SUMS.txt"
        self.pin = {
            "release": "0.7.1",
            "channel": "preview",
            "target_url": TARGET_ORIGIN,
            "target": "colvia-macos-arm64.zip",
            "installer": INSTALLER,
            "sha256": ARCHIVE_SHA,
        }
        self.write_installer()

    def write_installer(self, target=TARGET, tail=""):
        raw = (
            "#!/bin/sh\n"
            "/usr/bin/curl \\\n"
            f"""  --write-out '%{{http_code}}' --output "$bundle_path" '{target}'\n"""
            + tail
        ).encode()
        self.installer.write_bytes(raw)
        self.pin["installer_sha256"] = sha256(raw).hexdigest()

    def prepare(self, *args):
        self.pin_file.write_text(json.dumps({"platforms": {"macos-arm64": self.pin}}))
        return subprocess.run(
            [sys.executable, "-B", PREPARE, "--pins", self.pin_file, "--installer", self.installer, *args],
            capture_output=True,
        )

    def test_build_is_reproducible_and_exact_check_is_read_only(self):
        self.checksums.write_bytes(self.checksums_for_release())
        first = self.prepare()
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn(b'https://github.com/colvia/downloads/releases/download/v0.7.1/install-macos-arm64.sh', first.stdout)
        self.assertIn(b'homepage "https://colvia.github.io/"', first.stdout)
        self.assertIn(self.pin["installer_sha256"].encode(), first.stdout)
        self.assertEqual(first.stdout, self.prepare().stdout)
        self.formula.write_bytes(first.stdout)
        self.assertEqual(self.prepare("--check", self.formula).returncode, 0)

        self.formula.write_bytes(first.stdout.replace(b"https://colvia.github.io/", b"https://example.invalid/"))
        self.assertNotEqual(self.prepare("--check", self.formula).returncode, 0)
        self.assertIn(b"example.invalid", self.formula.read_bytes())

    def checksums_for_release(self):
        return (f"{ARCHIVE_SHA}  colvia-v0.7.1-macos-arm64.zip\n"
                f"{self.pin['installer_sha256']}  {INSTALLER}\n").encode()

    def test_new_release_requires_exact_installer_and_zip_in_checksums(self):
        sums = self.checksums_for_release()
        self.assertNotEqual(self.prepare().returncode, 0)
        self.checksums.write_bytes(sums)
        result = self.prepare()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"https://github.com/colvia/downloads/releases/download/v0.7.1/install-macos-arm64.sh",
                      result.stdout)
        self.assertIn(f'sha256 "{self.pin["installer_sha256"]}"'.encode(), result.stdout)
        self.formula.write_bytes(result.stdout)
        self.assertEqual(self.prepare("--checksums", self.checksums, "--check", self.formula).returncode, 0)
        for changed in (sums.splitlines(keepends=True)[0], sums.replace(b"v0.7.1", b"v0.7.0"),
                        sums.replace(ARCHIVE_SHA.encode(), b"b" * 64),
                        sums.replace(self.pin["installer_sha256"].encode(), b"c" * 64),
                        sums + sums, sums.replace(b"install-macos-arm64.sh", b"install.sh")):
            with self.subTest(sums=changed):
                self.checksums.write_bytes(changed)
                refused = self.prepare("--check", self.formula)
                self.assertNotEqual(refused.returncode, 0)
                self.assertEqual(refused.stdout, b"")
                self.assertEqual(result.stdout, self.formula.read_bytes())

    def test_historical_formula_can_be_checked_but_missing_release_script_prevents_generation(self):
        self.pin["release"] = "0.7.0"
        historical = (PREPARE.parent / "colvia-setup.rb.in").read_bytes()
        historical = historical.replace(b"@SETUP_VERSION@", b"0.7.0").replace(
            b"@SETUP_SH_URL@", b"https://github.com/colvia/downloads/releases/download/v0.7.0/install-macos-arm64.sh"
        ).replace(b"@SETUP_SH_SHA256@", self.pin["installer_sha256"].encode())
        self.formula.write_bytes(historical)
        self.assertEqual(self.prepare("--check", self.formula).returncode, 0)
        self.checksums.write_text(f"{ARCHIVE_SHA}  colvia-v0.7.0-macos-arm64.zip\n")
        refused = self.prepare()
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"SHA256SUMS.txt", refused.stderr)
        self.assertEqual(refused.stdout, b"")
        self.assertEqual(self.formula.read_bytes(), historical)

    def test_rejects_alternate_channel_and_additional_download(self):
        self.pin["channel"] = "other"
        self.pin["target_url"] = TARGET_ORIGIN.replace("preview", "other")
        self.write_installer(TARGET.replace("preview", "other"))
        self.checksums.write_bytes(self.checksums_for_release())
        self.assertNotEqual(self.prepare().returncode, 0)
        self.pin.update(channel="preview", target_url=TARGET_ORIGIN)
        self.write_installer(tail="/usr/bin/curl https://example.invalid/other\n")
        self.checksums.write_bytes(self.checksums_for_release())
        self.assertNotEqual(self.prepare().returncode, 0)

    def test_rejects_wrong_installer_sha(self):
        self.installer.write_bytes(self.installer.read_bytes() + b"# changed\n")
        result = self.prepare()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"SHA-256", result.stderr)
        self.assertEqual(result.stdout, b"")

    def test_rejects_example_url_and_wrong_archive_even_if_installer_sha_matches(self):
        for url in (TARGET.replace("colvia.github.io", "example.invalid"), TARGET.replace(ARCHIVE_SHA, "b" * 64)):
            with self.subTest(url=url):
                self.write_installer(url)
                result = self.prepare()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"bootstrap ZIP", result.stderr)

    def test_rejects_example_scope_and_malformed_version_in_pins(self):
        self.pin["target_url"] = "https://example.invalid/"
        self.assertNotEqual(self.prepare().returncode, 0)
        self.pin["target_url"] = TARGET_ORIGIN
        self.pin["release"] = "latest"
        self.assertNotEqual(self.prepare().returncode, 0)

    def test_rejects_bad_shell_without_running_it(self):
        self.write_installer(tail="if :; then\n")
        self.checksums.write_bytes(self.checksums_for_release())
        result = self.prepare()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, b"")


if __name__ == "__main__":
    unittest.main()
