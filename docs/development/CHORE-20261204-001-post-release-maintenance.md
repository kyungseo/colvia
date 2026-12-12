# CHORE-20261204-001 — Post-release maintenance guidance

Status: Reviewed draft for Owner adoption
Start date: 2026-12-04 (KST)
Driver: Codex
Basis: source `main` at `4db4f4194159c2235cfb60d5f8693ff4059abf78`

## Purpose And Scope

Add a proposed operating calendar and checklists to [Maintaining](../MAINTAINING.md#post-release-maintenance). Cover update-channel continuity, provider and runtime dependencies, documentation, access to existing Work, incidents, and handoff. Preserve the existing guidance, historical anchors, approval boundaries and release verification rules.

The Owner selected preparation of the reviewed draft on 2026-12-04. The scope is source documentation. Production monitoring, signing, publication, runtime changes, and changes to the active release candidate have separate scope and authorization.

## Plan And Review Input

Use one documentation change and a focused validation pass. Reuse the operating procedures and the Owner-relayed review of the proposed scope. The review recommended an isolated source checkout, retaining evidence-reuse guidance, monitoring failed and missed timestamp refreshes, and addressing provider replacement, existing Work, and dedicated sign-in. The Driver added the dedicated Python, SQLite and TLS, launcher admission, registered tools, and publication verification inventory. The proposed four-to-six-week interval triggers review of the CLI pins. It does not select a replacement asset.

Prepare the draft against current source `main` in the isolated topic checkout. Check the patch for disclosure, inspect changed links and headings, and verify the original Maintaining text is preserved. The stop point is the prepared documentation diff and these focused checks. Use the independent review of the English draft to resolve findings before the authorized topic-branch commit.

## Result Review And Disposition

The independent review examined the three-file documentation diff on the source basis above (reviewed diff SHA-256 `c01636b76088f20c8796656fcc1884b8b94fa7e09263225fa98cd6f73bf0de64`). It found that the earlier-profile introduction appeared under Incident Response And Handoff. The Driver reproduced the heading association in the Markdown parser and accepted the finding. The earlier profile now has its own heading. The current Preview draft uses a stable section anchor and links to the distribution runbook for its existing warnings and six-week check.

## Result And Next Decision

Focused documentation checks passed for diff whitespace, 16 added local links and their anchors, public-path disclosure, and GitHub-flavored Markdown rendering. The original Maintaining content was verified byte for byte outside the added section.

The new draft is at [Post-Release Maintenance](../MAINTAINING.md#post-release-maintenance). The existing [evidence reuse rules](../MAINTAINING.md#evidence-reuse-and-selection) remain in place. The development index links to this record.

The proposed operating defaults await Owner adoption. Decide at adoption whether to add a direct link from the main documentation index. The Owner authorized a topic-branch commit and push after review and verification. Operational actions and checks require the scope and authorization applicable to their own work.

## Integrated Maintenance Guidance — 2026-12-12

The 0.7 source integrates the operating and recovery procedures into [Maintaining](../MAINTAINING.md#post-release-maintenance). The four-to-six-week pin review above preserves the original draft. The maintained checklist reviews provider compatibility and the available fixed fallback only where offered. An existing official CLI is checked against its platform's admission and protection conditions. A changed provider key or unverified supply still requires a separate qualification decision.

[Building and verifying Preview packages](preview-build-and-release.md) describes assembly and verification from repository-owned tools with explicit external supply inputs. Starting a monitoring schedule, changing support, and signing or publishing remain separate operational decisions.
