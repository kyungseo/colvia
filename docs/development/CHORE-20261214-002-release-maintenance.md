# Release maintenance and regression selection

On 2026-12-14 the Owner selected source-only release preparation in parallel with product qualification. The maintenance driver owns this record. The starting revision is ad122361f2068523db150d4d6aca89d6b3e1fd90 plus the integration edits to Maintaining and the development index. The frozen source baseline can be checked with `git hash-object --no-filters` on the frozen copies before applying these edits.

| Source before this work | Git blob ID |
|---|---|
| `docs/MAINTAINING.md` | `15dc99f32a6e36050e498ee8ec3c1254c0929148` |
| `docs/development/README.md` | `e0e85c4928a091d69b7d5bf439366c9e989caf60` |
| `docs/development/preview-build-and-release.md` | `08b17d140d358816f9275f2303125d4a1dd3d9a5` |

## Plan and limits

Make recurring checks discoverable from Maintaining and the development index. Extend the existing packaging guide and add [regression selection](regression-testing.md). Exercise a read-only Python inventory on synthetic cases and two source snapshots. Check that previous operator changes survive, links and named tests resolve and these materials stay outside the three runtime packages. Check guidance for publication, support, handoff, verification and recovery. No change to installed guides or to runtime, approval, trust or acceptance rules.

Review package-manager build inputs independently from this documentation and keep hosted validation separate. The packaging and CI proposals remain distinct until their exact source inputs, checks and integration are reviewed. No remote runs, signing, repository creation or publication. Use one focused local pass with corrections and reruns of affected checks during this maintenance session. Stop the affected step on a source conflict, unexpected product impact or need for operational credentials.

## Review and disposition

Plan review identified ambiguous scope and comparison keys, possible disclosure of source values, and the risk of confusing local checks with live qualification. Adopt a single parse per runtime file, a fixed mapping heuristic, value-free reports and explicit evidence boundaries. A real policy extension changed a condition only. Added compound checks and a regression for that case. Checked the full snapshot, two baseline comparisons, five scanner tests in both Python modes, 32 module references, rendered documentation and package exclusions. These are local checks.

Result review found an extra process handle in a two-argument Windows API call, an ambiguous baseline and overbroad import evidence. Corrected the proposed WinGet launcher and baseline, limited the import verdict to the build host, and checked required method signatures. Recorded compiler targets, controlled Go overrides, removed fixed-version guidance and handled malformed input. Rebuilt both Windows installers twice with matching bytes and regenerated four manifests. Checked five invalid manifests and simulated lifecycle paths, including refusal of missing methods and malformed metadata. Earlier setup bytes are excluded. The product archives and direct installers are unchanged. Checked five Homebrew generator cases and Formula syntax.

Native install, upgrade, recovery and uninstall, live Tap and catalog tests, hosted Windows execution and publication remain unverified. Recheck each changed delivery artifact on its actual path before offering that channel. Static re-review found no remaining material issue in the three corrections. Owner acceptance pending.

## Installation space guidance and follow-up

On 2026-12-14 the Owner included recommended free space and measurement in release preparation. Keep the two root installation introductions aligned with the bilingual download and release text. Advise 1 GB of free space, explain temporary extraction and allow for larger backups or extra tools. Do not enforce a new minimum or promise a peak or steady size. The manual change for installation and the first update from 0.6.4 travels separately until assembly so the frozen package remains identifiable. Verify links, text, unchanged commands and staged application in one focused pass. Recheck any changed input before integration.

Immediately after 0.7, combine the proposed Windows x64 and ARM64 checks with the previous-release upgrade exercise and a scheduled, signed-out check of current provider CLI versions, output and options. Test migration in an isolated test chain, then confirm the actual public upgrade path separately. Never replace an installed public trust root with a test key. Separate provider drift from transport failure. Enable hosted jobs only after review and authorization. Use measured package growth and same-runner performance comparisons to guide further checks.

Focused verification of the installation advice covered ten English and Korean placements, Markdown rendering, links, unchanged install commands, the staged manual patch and the download preview at two viewport widths. The plan and result reviews clarified the upgrade direction, temporary extraction costs and retained recovery data. No new documentation findings appeared against the previous baseline. Native checks on the final packages and assembly of the manual changes remain open.
