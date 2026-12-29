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
| macOS ARM64 | Build the notification app with [macOS packaging](../../distribution/macos.py) and the matching [Work window](../../distribution/notification/WorkWindow.m). Match its icon, ownership, execution mode and registration to the candidate. Pass the official Node.js 24.23.0 Darwin ARM64 archive as the `macos_protected_node_archive` input. The build command checks the archive and vendor signature, stages only the checker and license, and verifies their inventory. |
| Windows ARM64 and x64 | Build the [launcher and notification receiver](../../distribution/foundation-launcher/) for the intended architecture. Supply the notification entry, protected MXC and Node binaries and their license files. Check PE architecture, subsystem, inventory hashes and notices. Verify group execution inputs separately if enabled. |
| Windows x64 search helper | Supply the verified provider archive for the selected package proof where required. Check the resulting evidence for the search helper. Do not substitute the user's PATH search executable. |
| Document support | Include the selected platform modules, conversion sources and [license notices](../../distribution/third-party/copydesk/). Supply the matching [PDF dependency wheels](../../distribution/foundation_pdf.py). Check the exact archive for the reader and its dependencies, then open a synthetic document through the installed entry. |

Pass the explicit inputs to `assemble`. Use its returned archive digest, manifest digest, inventory length and target in the release record. Compare capability and feature changes with the previous supported installation and exercise the affected migration path. When refreshing an image or guide, compare the full archive member list, file modes and digests before reusing earlier execution evidence.

## Assemble and compare

Use the [source build command](../../scripts/build-preview-bundle.py) from the intended checkout. Prepare a separate input JSON for each target using the fields listed by `--help`. Resolve file paths relative to that JSON. Supply the verified runtime, verifier, native entry, trust anchor, configuration, licenses and the platform inputs above. Keep inputs and the new output outside the checkout.

~~~sh
python3 -B scripts/build-preview-bundle.py --help
python3 -B scripts/build-preview-bundle.py --source . --inputs "$INPUT_JSON" --output "$NEW_ZIP"
~~~

Repeat from a clean checkout with independent pinned inputs before claiming reproducibility. Compare guide sources, manifest members, modes, target identities and digests. Record the reason for legitimate differences. Check which product archive each bootstrap actually fetches. Count a shared target once per published site path and measure actual downloads separately.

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

## Distribution and recovery

Use the [distribution runbook](https://github.com/colvia/downloads#publishing-a-preview) for operational inputs and approvals. Distinguish a local assembly, a hosted check and an installed device result. Include the version, platform, date and immutable target identity in each result.

1. On release day, replace provisional effective dates in both languages of the [privacy notice](../../PRIVACY.md) with the actual release date. Before publishing, check that the Korean and English dates match the release date and that the version matches the release notes.
2. Match the intended source, approved archives, release sequences, trust metadata and installer references. Check the direct installation and previous supported update paths before changing hosts. A fixed-origin client that refuses redirects cannot fetch a redirected release asset. Verify a migration through the old client and the next update before retiring any path.
3. Measure both the complete generated site and publication input archive against the distribution limits. Include retained targets, metadata and any separate bootstrap downloads. Never remove a previous target based on size alone. Verify its replacement, current client and recovery needs and obtain approval for exact retirements.
4. After approval, use the distribution repository's publication workflow. Check anonymous downloads, signed metadata, package identity, installation pages in both languages and release links. If a step stops, inspect the live state before retrying. Avoid duplicated publication or rollback of trusted metadata. Follow [maintenance and recovery](../MAINTAINING.md#distribution-health-and-recovery) for renewal and incidents.

## Additional installation routes

These are qualification steps for proposed channels. Check the published support list before recommending a route. Keep each helper asset at a versioned release URL with the reviewed digest. Never use a moving installer URL for a pinned helper. A matching checksum alone does not establish publisher identity.

- [WinGet preparation](../../scripts/winget/README.md). Rebuild the user-scope installer for each architecture and regenerate the version, installer and locale manifests. Check both silent modes, return codes, architecture selection and registration. Verify the published bytes against each manifest before submission. Exercise direct install followed by registration, an approved upgrade from each direction, a rejected downgrade, concurrent requests, removal and reinstall. Check one active installation and preserved project history.
- [Homebrew helper preparation](../../scripts/homebrew/README.md). The proposed Formula manages only the setup command. Refresh its version, fixed installer URL and digest with each release. Verify the helper uses the same official installer as the direct route. Check the message after `brew upgrade`, then run `colvia-setup` for an approved product update. Repeat after the product updates itself, including an older installed helper. Check the first launch and notifications on macOS. Removing the helper must leave the product intact.
- For both routes check the session update offer, an unavailable check, a declined update, an active Work, a retry on low disk space and cleanup. Test approval and the actual resulting product version independently of the package manager's displayed version.

## Automation boundaries

Inspect the [contributor workflow](../../.github/workflows/contributor-check.yml) for its actual trigger and selected synthetic tests. A green check covers only those assertions. Keep proposed Windows native checks separate until the exact workflow is reviewed, enabled and run. Report the runner OS, CPU, test identifiers, skips, failures and the remaining client-device tests. Hosted execution cannot establish a user's provider login, desktop notifications or retained project state.

Source CI has no publication role. Publication and signed timestamp renewal belong to the distribution repository. Record which workflow actually ran, its input revision and output evidence before closing the relevant item. Keep signing credentials out of source validation.

## Handoff and remaining work

Record the digest of each actual signed target and trust metadata. Verify the official install and update path, recovery after interruption and the [user journeys](preview-070-design-and-verification.md). Review changes to the public download page, installer links, release notes, support conditions and expiry schedule before publication.

The integration trial reused normalized inputs from a prior archive and an isolated assembly driver. The checks above do not establish a clean build from a new checkout. Before treating that path as reproducible, obtain the pinned inputs independently, prepare all three targets from the designated source revision and compare the resulting inventory. Explain any regenerated identities or signing differences. Keep reusable preparation steps with the source and private environment details in the operator's record.
