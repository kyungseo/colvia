---
id: DR-0011
status: Accepted
date: 2026-12-13
---

# DR-0011 · Entry reading budget

## Scope and decision

Amend only [Reading Budget And Claims](../MAINTAINING.md#reading-budget-and-claims) and its [entry-1 evidence reference](../MAINTAINING.md#entry-1-candidate-validation-boundary) in the maintainer verification contract carried forward from DR-0002. Retire the combined 4,000-token ceiling prospectively. Preserve the same three entry files, the 2,000-token limit for AGENTS.md, the tokenizer and exact evidence requirements. Keep measuring all three counts for trends. The sum has no pass or fail threshold after activation.

## Evidence and alternatives

DR-0002 recorded a historical total of 3,615 tokens on different bytes. Its verdict stands. The English README now includes product examples, installation options and reference material. Growth in those sections can exceed the old combined limit even with a short agent entry. Raising that total would keep the same mismatch. Removing every check would discard the guard on the agent entry itself.

The following counts use tiktoken 0.13.0 with o200k_base for the integration candidate on 2026-12-13. This candidate exceeded the old combined limit. The change cannot turn a previous failure into a pass.

| File | Tokens | SHA-256 |
| --- | ---: | --- |
| AGENTS.md | 440 | `34555be6b66460c097ac6dcba16c7b3b45155fa3e99a78552f7297e948af3677` |
| README.md | 7,729 | `a5d0c4ca43a35ba9ec176f8fb4a966cc3dd8c2d719bd786deee72c3f4bb4100f` |
| docs/GETTING-STARTED.md | 1,408 | `842934a0ffa41f3a36b1e7664915ab1c5bbbabc6ea54e1f117d9557146578d33` |

## Preservation and promotion

Retain the existing fresh-reader, first-use, recovery, release and protection checks and historical evidence. Counts alone cannot establish usability. No change to runtime limits, portal search, external contribution requirements, authority or permissions. Apply the companion text only with explicit Owner acceptance of the exact revision and effective scope. Reinstating a combined threshold requires a later named amendment with evidence.

## Acceptance and activation

On 2026-12-13 the Owner accepted the exact proposal (SHA-256 `2a18e2750ed544ffe117086d828a9aac6675e18cc90e1675b5898928fd1b738b`) and authorized its application upon successful comparison of all three documents in the shared source candidate. The scope is limited to the combined ceiling and its evidence reference. Plan and result reviews identified no remaining blocker. The current measurement binds to the file hashes above. Earlier verdicts remain attached to their original inputs. No publication or new runtime qualification is implied.
