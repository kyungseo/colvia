# WinGet release tooling

Use a Colvia release source snapshot, its package pin report and the two normalized Windows product ZIPs. The ZIPs must contain the matching native runtimes and the WinGet uninstall feature. The installer embeds a private preparation runtime. The installer is designed to download through Colvia's signed update channel and require the exact package used for the build. Qualify that behavior on Windows before offering the installer.

Build with the release Python (currently 3.14 with Unicode 16.0.0) and a local Go toolchain. Use the same Go and Python builds when comparing EXE bytes. The report records both versions and CPU targets. Go configuration overrides are cleared for the build. Use trusted sources and inputs only. Both build and validation execute module-level Python code. Run from the source root. Set `RELEASE` to the directory containing the pinned inputs and `OUTPUT` to a new, empty directory outside the source tree. Set `windows_x64_zip` and `windows_arm64_zip` to the full paths of the two archives in the input directory. Use a separate `SCHEMAS` directory and set `VERSION` to the release version. Stop if a command fails.

~~~sh
python -IBS scripts/winget/build.py --source . --pins "$RELEASE/PACKAGE-PINS.json" \
  --output "$OUTPUT/setup" "$windows_x64_zip" "$windows_arm64_zip" > "$OUTPUT/setup-build.json"
python -IBS scripts/winget/render_manifests.py --pins "$RELEASE/PACKAGE-PINS.json" \
  --build "$OUTPUT/setup-build.json" --binaries "$OUTPUT/setup" --output "$OUTPUT/manifest"
~~~

The four manifests use [the Colvia homepage](https://colvia.github.io/), version-specific Releases asset paths and each actual EXE's SHA-256. Use the exact bytes qualified for release. Re-render and validate if the final EXE bytes change. These commands prepare local manifests and do not make the release assets available.

For local schema validation use PyYAML 6.0.3 and jsonschema 4.25.1 in an isolated Python environment. Place the four official 1.28.0 schemas (installer, version, defaultLocale and locale) in a local directory under the names required by the validator. The schema URLs appear in the generated headers, and the validator checks the exact schema bytes.

~~~sh
python -IB scripts/winget/validate.py --pins "$RELEASE/PACKAGE-PINS.json" \
  --build "$OUTPUT/setup-build.json" --binaries "$OUTPUT/setup" --packages "$RELEASE" \
  --manifests "$OUTPUT/manifest/manifests/c/Colvia/Colvia/$VERSION" --schemas "$SCHEMAS"
~~~

Use your release version in the manifest path. The validator checks the native PE architecture, actual setup bytes, the embedded target and seed members, a build-host Python import and call-signature check, the four schemas, and the canonical manifest contents. Qualification URLs are rejected. Windows-side manifest validation uses [`winget validate --manifest`](https://learn.microsoft.com/windows/package-manager/winget/validate) against the same directory.

The field `host_python_import_only` covers the extracted entry and product modules on the build host. The probe checks the argument shapes for the entry points and the trust, update and uninstall methods they use. It does not start Windows, execute the bundled interpreter, or perform any operation against a live channel.

## Publishing while catalog review is pending

Publish a separate installer URL and digest for each Windows architecture and version. A catalog submission covers one version. If another release ships while the submission is pending, check for an existing submission and propose the latest qualified release when ready. There is no need to queue every intermediate build. Keep the standard PowerShell command available. Check the [submission checklist](https://github.com/microsoft/winget-pkgs/blob/master/doc/FirstContribution.md) and [installer URL policy](https://github.com/microsoft/winget-pkgs/blob/master/doc/Policies.md).

Starting with 0.7.1, test a fresh setup against a channel that already has a newer release.

1. Publish the ordinary signed target and the versioned name, for example `winget-0.7.1-colvia-windows-x64.zip`. Both describe the same ZIP at `<sha256>.colvia-windows-x64.zip`. Keep the previously approved names and bytes available. Reject a missing name, a changed descriptor, a second archive for a logical name or an unapproved addition.
2. Confirm the setup selects the exact version, architecture, sequence, length, ZIP digest and manifest digest it embeds. Interrupt the initial installation. Check its status, retry or resume through the official entry point and verify the original version again. A missing or changed target must stop installation.
3. Check that an ordinary update after installation uses the current signed target. Upgrading an existing installation through WinGet and reinstalling over preserved records still require the packaged build to match the current channel. Never replace a newer installation with an older one.
4. With a newer release on the channel, confirm the older setup stops an upgrade or a reinstall with exit code 1603, before downloading the wrong package. Check the English and Korean instructions on standard error. An upgrade points to the official PowerShell install command. If setup has already started a reinstall, run the official script with `-ResumeReinstall` in the same account. Verify that the reinstall completes, the app registration returns and the same project records open. For an interrupted first install, check `-InstallStatus` first.
5. On an installation with a version 2 `initial-install.json`, preview complete removal. Confirm the list includes the installation record and the verified WinGet helper and its digest. Leave the files in place.

The original 0.7.0 setup checks the current target against 0.7.0. Once the channel advances, that setup cannot start a new install. Check catalog availability and the standard-account installation before the first transition. Keep the old release assets intact. Track Pages and staging sizes independently. A new logical name adds metadata, but each retained release still needs its physical ZIP.

## Lifecycle qualification

Start the exact EXE in native Windows under a standard account. Check the package identity query against the [two-argument API](https://learn.microsoft.com/en-us/windows/win32/api/appmodel/nf-appmodel-getcurrentpackagefullname). Only a process with no package identity may proceed. Verify that the installer reaches the bundled interpreter. Before any install or update is applied, exercise a different valid signed target and confirm that it is refused and the selected installation is unchanged. Check the installed manifest again after success.

| Flow | Expected behavior |
| --- | --- |
| Fresh setup | Match the native Windows architecture. Run in a standard user's session. `--silent` suppresses ordinary progress output. `--silent-with-progress` leaves it available. Both use the same verification and install logic. |
| Official direct update | Uses the same account's installation and its existing trust. Start a 0.6.4 update through the official direct path. |
| Direct installation to WinGet | At the same display version, exact sequence and manifest identity are required before adding the Apps and Features registration. A different build with the same version stops. |
| Subsequent WinGet and direct updates | The newer WinGet setup delegates the update to the verified installed manager. A direct update from a WinGet-registered installation follows the same update and registration lifecycle. |
| Interruption and cleanup | Keep the active and recovery slots, records and any incomplete or unverified archive. Resume by the original operation. Reclaim a completed archive only with verified ownership and completion. |
| WinGet uninstall and reinstall | Use record-preserving uninstall. Confirm the Apps and Features registration is removed and that a reinstall restores access to the existing project records. Full removal uses Colvia's separate explicit recovery and removal workflow. |

Check direct and WinGet transitions independently on Windows x64 and ARM64. Compare project links, Work history, accepted results and settings before and after. Record signer, update trust and actual Windows results separately from the offline checks. [Microsoft's submission and validation rules](https://learn.microsoft.com/windows/package-manager/package/winget-validation)
