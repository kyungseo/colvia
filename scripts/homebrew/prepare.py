#!/usr/bin/env python3
"""Render or verify the Homebrew setup helper from pinned release inputs."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys


ASSET = "install-macos-arm64.sh"
TARGET = "colvia-macos-arm64.zip"
DOWNLOADS = "https://colvia.github.io/downloads/"
RELEASES = "https://github.com/colvia/downloads/releases/download/"
VERSION = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")
DIGEST = re.compile(r"[0-9a-f]{64}")
CHECKSUMS = "SHA256SUMS.txt"
BOOTSTRAP_URL = re.compile(rb"""(?m)^\s*--write-out '%\{http_code\}' --output "\$bundle_path" '([^'\n]+)'\s*$""")
TEMPLATE = Path(__file__).with_name("colvia-setup.rb.in")


def pinned_value(pins, key, pattern):
    value = pins[key]
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"invalid macos-arm64 pin: {key}")
    return value


def verify_checksums(path, version, installer_sha, archive_sha):
    """Check the two Mac entries against independent release preparation pins."""
    if path.name != CHECKSUMS:
        raise ValueError(f"expected {CHECKSUMS}")
    archive = f"colvia-v{version}-macos-arm64.zip"
    expected = {ASSET: installer_sha, archive: archive_sha}
    found = {}
    for line in path.read_bytes().decode("ascii").splitlines():
        digest, separator, name = line.partition("  ")
        if not DIGEST.fullmatch(digest) or not separator or not name or name in found:
            raise ValueError(f"invalid or duplicate {CHECKSUMS} entry")
        found[name] = digest
    if any(found.get(name) != digest for name, digest in expected.items()):
        raise ValueError(f"macOS assets differ from {CHECKSUMS}")


def render(pins_path, installer_path, checksums=None, *, check_existing=False):
    pins = json.loads(pins_path.read_bytes())["platforms"]["macos-arm64"]
    version = pinned_value(pins, "release", VERSION)
    archive_sha = pinned_value(pins, "sha256", DIGEST)
    installer_sha = pinned_value(pins, "installer_sha256", DIGEST)
    target_origin = f"{DOWNLOADS}preview/macos-arm64/targets/"
    if pins["installer"] != ASSET or installer_path.name != ASSET:
        raise ValueError(f"expected the pinned {ASSET} file")
    if pins["channel"] != "preview" or pins["target_url"] != target_origin or pins["target"] != TARGET:
        raise ValueError("expected the official macOS ARM64 target")

    installer = installer_path.read_bytes()
    if sha256(installer).hexdigest() != installer_sha:
        raise ValueError("installer SHA-256 differs from the release pin")
    url = f"{target_origin}{archive_sha}.{TARGET}".encode("ascii")
    if (not installer.startswith(b"#!/bin/sh\n") or BOOTSTRAP_URL.findall(installer) != [url]
            or re.findall(rb"https?://[^'\s]+", installer) != [url]):
        raise ValueError("installer must name the one pinned official macOS ARM64 bootstrap ZIP")
    # A historical Formula can be compared with its original inputs. Never
    # emit a new Formula without the matching release attachment entries.
    if not check_existing or checksums is not None or tuple(map(int, version.split("."))) >= (0, 7, 1):
        verify_checksums(checksums or pins_path.with_name(CHECKSUMS), version, installer_sha, archive_sha)
    subprocess.run(["/bin/sh", "-n"], input=installer, check=True)

    return (
        TEMPLATE.read_bytes()
        .replace(b"@SETUP_SH_URL@", f"{RELEASES}v{version}/{ASSET}".encode("ascii"))
        .replace(b"@SETUP_VERSION@", version.encode("ascii"))
        .replace(b"@SETUP_SH_SHA256@", installer_sha.encode("ascii"))
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pins", type=Path, required=True, help="release SUPPLY-PINS.json")
    parser.add_argument("--installer", type=Path, required=True, help=f"official {ASSET}")
    parser.add_argument("--checksums", type=Path,
                        help=f"release {CHECKSUMS} (defaults to the file beside --pins)")
    parser.add_argument("--check", type=Path, metavar="FORMULA", help="verify exact Formula bytes")
    args = parser.parse_args()
    try:
        formula = render(args.pins, args.installer, args.checksums, check_existing=args.check is not None)
        if args.check is None:
            sys.stdout.buffer.write(formula)
        elif args.check.read_bytes() != formula:
            raise ValueError("Formula differs from the pinned release input")
    except (OSError, ValueError, TypeError, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
