#!/usr/bin/env python3
"""Build the branded Windows console entry and notification receiver from source."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    output = args.output.resolve()
    output.mkdir()
    windows = source / "distribution/windows"
    assets = json.loads((windows / "icon-resources.json").read_text())
    resources = assets["objects"]
    go = shutil.which("go")
    if not go:
        parser.error("Go is required")
    env = dict(os.environ, CGO_ENABLED="0", GOOS="windows", GOWORK="off", GOENV="off",
               GOFLAGS="", GOTOOLCHAIN="local", GOPROXY="off", GOSUMDB="off",
               GOTELEMETRY="off")
    for architecture in ("amd64", "arm64"):
        name = f"rsrc_windows_{architecture}.syso"
        resource = (windows / name).read_bytes()
        if hashlib.sha256(resource).hexdigest() != resources[name]:
            parser.error(f"resource digest mismatch: {name}")
        root = output / architecture
        shutil.copytree(source / "distribution/foundation-launcher", root,
                        ignore=shutil.ignore_patterns("*.syso", "*.exe"))
        (root / name).write_bytes(resource)
        for executable, flags in (("colvia.exe", "-s -w"), ("colvia-notice.exe", "-s -w -H=windowsgui")):
            subprocess.run([go, "build", "-buildvcs=false", "-trimpath", "-ldflags", flags,
                            "-o", executable, "."],
                           cwd=root, env=dict(env, GOARCH=architecture), check=True)


if __name__ == "__main__":
    main()
