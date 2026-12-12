# Official CLI API-key authentication for protected Work

Status: **Not started**. The work is a post-0.7.0 candidate.

## Owner planning authorization — 2026-12-03

Qualify 0.7.0 using official CLI subscription sign-in. Register usage-based API-key authentication as a separate follow-up after the release. This decision authorizes registration and a future test proposal. The follow-up remains unselected for execution.

The 0.7.0 qualification scope excludes user-supplied API-key authentication, usage-based billing, and qualification of protected Work in that credential mode. The release evidence uses official subscription sessions; it does not establish the identity charged or the behavior of protected Work under a user key. A separate test keeps authentication and charges attributable and preserves the release's confirmed protection checks.

## First verification and resumption

After 0.7.0 is released and the Owner approves the specific provider, official CLI version, credential mode, device, and charge scope, start with the official CLI's user-supplied API-key path. Before a model request, confirm which account or project authenticates the request and which one will be charged. Then run one controlled protected Work and verify its permitted edit and check, denied out-of-scope operations, and closure. Stop if the CLI's reported authentication and the authorized billing path disagree or are unclear. Keep only the evidence needed to identify the credential mode, billing attribution, and Work result. Key values do not belong in the source, fixtures, logs, package, or Work records.

The first check is complete when the authentication and billing attribution are clear and the protected Work's permitted and denied effects and closure are evidenced. Scope or support can then be decided separately.

## Existing evidence

- The [native CLI qualification plan](prepared-tool-plan-live-qualification-plan.md#scope-and-source-ownership) distinguishes subscription sign-in from API-key billing and records the protected verification boundary.
- The [protected Windows Codex startup](../../src/colvia/platforms/windows_codex_scoped_startup.py) requires ChatGPT authentication in the validated configuration. The [Mac protected launcher](../../src/colvia/platforms/darwin_scoped_git.py) defines the fixed official CLI invocation and tool settings. The validity of either route with a paid key remains unverified.
- The [native CLI trust-boundary assessment](u2-native-cli-trust-boundary-amendment.md) describes how official authentication and model traffic relate to Colvia's own approval and effect controls.

## Registration revision

Registration v1 adds this planning note and one entry under [New Source Candidates](README.md#new-source-candidates). The entry follows the 2026-12-03 Owner decision above. The development index was changed from SHA-256 b4807d9fcfc28b61b425855a3f72f187d6fef0a2bcd1e53a2308ce69ea862f45 to c7be01ef7ac04ed9d9358e113c879e825d2f45c6c5801c118cbd7ec1d113ba22. This revision records an unselected candidate without a development record ID.
