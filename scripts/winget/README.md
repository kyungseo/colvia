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
