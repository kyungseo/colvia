# Build and verify Preview packages

Use this procedure for a candidate built from the current Colvia source. The output of [assemble](../../distribution/foundation_bundle.py) is an unsigned archive. Signing, installing, running a Work and publishing each require their own evidence and authority. For tool updates and recovery, see [Maintaining](../MAINTAINING.md#protected-tool-replacement).

## Before assembly

1. Identify the source commit and inspect tracked modifications, deletions and untracked files. Include the launcher, adapters, notices, platform modules, tests, guides and referenced assets in the source review. A successful build from a working directory can include files absent from its commit. Reconcile the inputs against the intended revision before release.
2. Choose one target and a new output location outside the checkout. Record the intended version, platform, architecture, release sequence, update channel, metadata and target origins, target name and trust root. Keep signing material out of the checkout and build output.
3. Supply a normalized runtime tree, Python entry and version, SQLite version, verifier tree, platform launcher and license mapping. Match the [verifier lock](../../distribution/update-verifier-lock.json) and the release's runtime inventory. Verify original distribution identity before using a previously extracted input. A previous test ZIP is insufficient provenance by itself.
4. Generate guide inputs with `guide_sources(source)`. The installed entry pages come from [foundation guides](../../distribution/foundation-guides/en.md). The repository home page, development records and full public gallery have a different audience. Check installed relative links in their final locations and separately check both repository READMEs.

## Platform inputs

| Target | Inputs and checks |
| --- | --- |
| macOS ARM64 | Build the notification app with [macOS packaging](../../distribution/macos.py) and the matching [Work window](../../distribution/notification/WorkWindow.m). Match its icon, ownership, execution mode and registration to the candidate. |
| Windows ARM64 and x64 | Build the [launcher and notification receiver](../../distribution/foundation-launcher/) for the intended architecture. Supply the notification entry, protected MXC and Node binaries and their license files. Check PE architecture, subsystem, inventory hashes and notices. Verify group execution inputs separately if enabled. |
| Windows x64 search helper | Supply the verified provider archive for the selected package proof where required. Check the resulting evidence for the search helper. Do not substitute the user's PATH search executable. |
| Document support | Include the selected platform modules, conversion sources and [license notices](../../distribution/third-party/copydesk/). Supply the matching [PDF dependency wheels](../../distribution/foundation_pdf.py). Check the exact archive for the reader and its dependencies, then open a synthetic document through the installed entry. |

Pass the explicit inputs to `assemble`. Use its returned archive digest, manifest digest, inventory length and target in the release record. Compare capability and feature changes with the previous supported installation and exercise the affected migration path. When refreshing an image or guide, compare the full archive member list, file modes and digests before reusing earlier execution evidence.

## Read-only package check

Run from the repository root in the build environment with the candidate's verifier dependencies available. On macOS, pass one or more prepared local archive paths. This checks the internal inventory and the current installed guide sources. Compare the printed archive digests with the independently approved record. It does not authenticate a distribution, prove native behavior or perform an installation.

```sh
PYTHONPATH=src python3 -B - /absolute/path/to/candidate.zip <<'PY'
from pathlib import Path
from zipfile import ZipFile
import hashlib, json, sys
from distribution.foundation_bundle import guide_sources
from colvia.updates.bootstrap import inspect_bundle

source = Path.cwd()
for archive in map(Path, sys.argv[1:]):
    observed = inspect_bundle(archive.resolve(strict=True))
    with ZipFile(archive) as z:
        manifest = json.loads(z.read("manifest.json"))
        members = {row["path"]: row for row in manifest["inventory"]}
        if set(z.namelist()) != set(members) | {"manifest.json"}:
            raise ValueError("Archive and inventory disagree")
        for key, row in members.items():
            digest = hashlib.sha256()
            with z.open(key) as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            if digest.hexdigest() != row["sha256"]:
                raise ValueError(key)
        for target, path in guide_sources(source).items():
            if z.read(target) != path.read_bytes():
                raise ValueError(target)
        print(archive.name, manifest["sequence"], len(members), observed.sha256)
PY
```

To check source completeness, match the platform-selected modules under `lib/colvia/` with `src/colvia/` in the intended Git revision. Also compare in the other direction using the platform selection in the assembler. A missing optional source tree can produce an internally consistent archive. Exercise positive and negative combinations from [bundle tests](../../tests/test_foundation_bundle.py) and [tool supply tests](../../tests/test_windows_protected_tool_supply.py).

## Handoff and remaining work

Record the digest of each actual signed target and trust metadata. Verify the official install and update path, recovery after interruption and the [user journeys](preview-070-design-and-verification.md). Review changes to the public download page, installer links, release notes, support conditions and expiry schedule before publication.

The integration trial reused normalized inputs from a prior archive and an isolated assembly driver. The checks above do not establish a clean build from a new checkout. Before treating that path as reproducible, obtain the pinned inputs independently, prepare all three targets from the designated source revision and compare the resulting inventory. Explain any regenerated identities or signing differences. Keep reusable preparation steps with the source and private environment details in the operator's record.
