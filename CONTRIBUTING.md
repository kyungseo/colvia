# Contributing to Colvia

[한국어](CONTRIBUTING.ko.md) · English · [Colvia README](README.md)

To propose a change, follow [the fork and PR steps](#from-a-fork-to-a-pull-request). Choose your own tools. You can submit one language and describe any tests you could not run. Maintainers handle internal records, independent reviews, translation gaps and release checks. You do not need approval from the upstream Owner to commit or push to your own fork or to propose a PR. Discuss the changes listed in step 2 before implementation.

## Questions and bug reports

Use [Colvia Issues](https://github.com/kyungseo/colvia/issues) for questions and bug reports. If you found a bug, describe what you expected, what happened, the operating system and the Colvia version or download filename. A short example in a clean project helps. Leave out account details, private paths and project files.

For a typo, a clearer example or a reproducible bug, open a focused pull request against `main`. Explain what changed and how you checked it. Discuss larger features, changes to what agents can do, or changes to stored Work records with a maintainer before implementing them.

## Report a security issue privately

Use [private vulnerability reporting](SECURITY.md#english) for security issues.

## Contribution license

Colvia’s own code and documentation in this revision use Apache-2.0. Contributions intentionally submitted for inclusion are handled under section 5 of the license unless explicitly stated otherwise. Third-party components keep their own licenses. [License](LICENSE)

## Make your first change

See the [Colvia Preview guide](manual/en/README.md) for the user workflow.

For the first local exercise, start with GIL-enabled CPython 3.14 in a POSIX shell. We checked 3.14.7 locally and pinned it for CI. Report your patch version if results differ. The installed product uses its own dedicated Python.

If you change the ordinary Work flow, try this check from the repository root on a supported system. If you cannot run it, explain the gap in your PR.

```sh
PYTHONPATH=src:tests python3.14 -B -m unittest test_foundation_work.WorkTests.test_one_approval_submission_prepares_review_and_one_acceptance
```

The test should report `OK`. It uses a synthetic project to check scope approval, submission for review, and acceptance of a specific result. For Windows, try the [portable record check](docs/development/first-contribution.md#windows-powershell). Native and installed behavior need separate verification.

For a documentation change, check links and applicable instructions. For storage, packaging, or platform changes, choose the relevant checks from [Maintaining](docs/MAINTAINING.md#evidence-reuse-and-selection) and the [verification map](docs/development/product-evidence-and-followups.md#record-foundation-verification). Run applicable checks locally where you can. Include the command, environment, result and any untested cases in your PR to `main`.

## From a fork to a pull request

You can ask questions, reproduce a problem or improve a single sentence in English or Korean. We can help with the other language. No agent subscription, signing key or release machine is needed for these checks. Please follow the [code of conduct](CODE_OF_CONDUCT.md).

1. For a small fix, fork this repository on GitHub. Clone your fork, then create a branch from its up-to-date `main` with `git switch -c fix/clearer-example`.
2. For a larger proposal, [open an issue first](https://github.com/kyungseo/colvia/issues/new/choose). Agree on the intended behavior before changing approvals, network or file access, credentials, original or restored documents, portal search scope, stored records, updates or signing. [Report vulnerabilities privately](SECURITY.md#english).
3. Make one focused change. Follow the [source map and test examples](docs/development/first-contribution.md). For bugs, show a small failing example and the result after the fix. Use invented data throughout.
4. Commit the files you intended, push your branch to your fork and open a PR against `kyungseo/colvia:main`. Link any issue. Include commands, results and what you could not check. A draft is fine if you need feedback.
5. Respond to review on the same branch. Maintainers arrange any missing platform, protection and release checks. Merge, distribution and access to the repository are separate decisions.

### Rights, credit and AI assistance

Submit only work you have permission to contribute, including any employer-owned work. Identify reused material, its source, license and required notices. If unsure, ask the rights holder privately before submission. Section 5 of the [Apache License](LICENSE) covers intentional contributions unless stated otherwise, subject to any separate agreement. The PR checklist does not transfer ownership or require a separate agreement or `Signed-off-by` trailer.

AI tools are optional. The person submitting an AI-assisted change remains responsible for the content and the right to contribute it. Describe material assistance, review the changes yourself, verify their provenance and explain how you tested them. Keep chat transcripts, original documents, replacement maps and credentials private.

Keep the original Git author. Agree on the name and email before adding a real collaborator with `Co-authored-by`. Use a GitHub no-reply address if preferred. Tell us if you would like credit for testing, translation or review in release notes and which public handle to use. If wording differs, consult the [license](LICENSE) for license terms and the [source workflow](docs/development/WORKFLOW.md) for maintainer decisions.

---

## For maintainers

The remaining sections cover official project work, decisions and release preparation. Independent contributors can stop here.

## Maintainer Git policy (proposal)

Use a topic branch and a PR to main. Keep related changes reviewable and prefer a merge commit when individual accepted commits carry distinct evidence. Protect shared branches against deletion and force pushes. Require checks once the project actually runs them. Merging and publishing are separate owner decisions. Leave a distributed release tag in place; issue a new version for a correction. These are proposed practices, not a statement that branch or tag rules are enabled.

## Source development workflow

For assigned maintenance and upstream integration, use the following references. Start with [Source Project Rules And Development Workflow](docs/development/WORKFLOW.md) and the [Development Index](docs/development/README.md). Choose the language for a new page using [Document language](docs/development/document-ownership.md#document-language). Use [Document and artifact placement](docs/development/document-ownership.md) to keep product specifications and reusable material in source while preserving private evidence separately. Decision-document rules are in the [Decision Guide](docs/DECISION-GUIDE.md); technical verification remains in [Maintaining](docs/MAINTAINING.md).

Reorganization and effective-state record: [DR-0006](docs/decisions/DR-0006-source-contributor-document-structure.md). Until the Owner accepts and activates its exact amendment, the [retained source procedures](docs/DECISION-GUIDE.md#retained-source-procedures) remain effective. After that recorded activation, the identified guides own the relocated rules. This entry does not activate them.

Developing Colvia in its trusted source checkout does not require installing the product or creating an installed-project Work. For ordinary work in a connected Colvia project, follow its installed launcher (`./colvia guide` on macOS, `.\colvia.cmd guide` in Windows PowerShell) and project rules. These source rules do not replace the contribution and licensing terms above.

The headings below retain historical links. Their destinations follow the effective-state boundary above.

## Decisions

Decision identities, states, amendments and exact acceptance belong to the [Decision Guide](docs/DECISION-GUIDE.md). Its [decision catalog](docs/DECISION-GUIDE.md#decision-catalog) distinguishes current accepted records from Draft proposals.

## Roles And Authorization

Historical anchor retained. Read the workflow's [Roles And Authorization](docs/development/WORKFLOW.md#roles-and-authorization); use [Acceptance Records](docs/DECISION-GUIDE.md#acceptance-records) for exact decision identity and activation.

## Document Identity And State

Historical anchor retained. The [Decision Guide](docs/DECISION-GUIDE.md#document-identity-and-state) owns the relocated document rules.

## Review, Evidence And Disclosure

Historical anchor retained. Read [Review And Evidence](docs/development/WORKFLOW.md#review-and-evidence), [Disclosure](docs/development/WORKFLOW.md#disclosure), and the technical rules in [Maintaining](docs/MAINTAINING.md).

## Procedure Acceptance

Historical locator only. The original acceptance paragraph and its exact Git scope are preserved in [Decision Guide: History](docs/DECISION-GUIDE.md#history). It does not accept the reorganized files in this checkout.

## Additional Source Decisions

Historical locator only. Use the [decision catalog](docs/DECISION-GUIDE.md#decision-catalog) and the original [additional-source-decisions text](docs/DECISION-GUIDE.md#additional-source-decisions-history). Existing accepted records retain their meaning.

## Proposed Source Development Procedure

Historical anchor retained for links to the original appendix. [DR-0003](docs/decisions/DR-0003-source-development-procedure-and-bounded-intake.md) records its acceptance and activation. The relocation destination is [Source Project Rules And Development Workflow](docs/development/WORKFLOW.md); [DR-0006](docs/decisions/DR-0006-source-contributor-document-structure.md) controls whether that new location becomes effective.

### Start And Select

Read [Start And Select](docs/development/WORKFLOW.md#start-and-select) under the effective-state boundary above.

### Review And Execute

Read [Review And Evidence](docs/development/WORKFLOW.md#review-and-evidence) and [Execute Within The Approved Boundary](docs/development/WORKFLOW.md#execute-within-the-approved-boundary).

### Resume, Handoff And Close

Read [Resume And Handoff](docs/development/WORKFLOW.md#resume-and-handoff) and [Close And Assess Adopter Impact](docs/development/WORKFLOW.md#close-and-assess-adopter-impact).

[Writing and navigating the user guides](docs/development/user-documentation.md)


## Preparing source for lifecycle checks

Use a prepared Colvia Preview bundle when checking the installation lifecycle. Keep the build inputs and resulting archive available for byte and link checks.

### Record-foundation candidate preparation

[`foundation_bundle.assemble`](distribution/foundation_bundle.py) builds an unsigned Colvia Preview archive from pinned inputs for the platform runtime, verification dependencies, native launcher, channel, trust root and notices. [`guide_sources`](distribution/foundation_bundle.py) maps the welcome page and language guides to their installed paths, and the archive includes the Work adapter. Before distributing a bundle, verify that its links resolve and that the Git registration and folder move examples work with its manager. See the [assembly inputs and procedure](docs/development/record-foundation/runtime-and-extension.md#supply-candidate-and-vm-reuse) and [verification results](docs/development/product-evidence-and-followups.md#record-foundation-verification). Reproducing the exact release archive from a clone alone remains unverified.
