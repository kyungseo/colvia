# Support diagnostics and assisted issue reporting

## Owner planning authorization · 2026-12-09

The Owner requested a post-release candidate for Colvia diagnostics and agent-assisted issue reporting. Reconsider it after confirming public 0.7.0 downloads and installation. The 0.7.0 scope is guidance for existing read-only checks, recovery and a user-reviewed failure summary. This candidate adds no 0.7.0 release requirement.

## Implementation order

1. **Failure report.** Reuse recorded failures from installation, updates, project connections and Work. Export one local report with a human-readable summary and a versioned data format. Include the first failed phase and error code, verified versions and platform, whether original files changed, whether a reviewable submission exists, and the next action. Report unavailable values as unknown. Define an intake form with the error code, stage, release and platform. Keep a maintainer reference for known causes, next actions and fixed releases. Record whether a trial failure is product-related, environment-related, test-only or still unknown.
2. **Read-only doctor.** Reuse existing product checks for install and recovery, project connection, interrupted Work, required tools and space. Distinguish pass, blocked and unknown, and point to existing recovery actions.
3. **Assisted issue reporting.** Once the failure report is available, reuse it from doctor and runtime error guidance. Start with a user-reviewed draft and the existing browser submission path. Enable agent submission only if it can preserve the same review and use the user's authorized GitHub integration.
4. **Optional local self-tests.** Revisit after reports show that ordinary diagnostics cannot distinguish recurring failures. Use synthetic projects and start with checks that need neither official sign-in nor a model call.

## Runtime issue reporting

Show what happened, whether original files changed, whether a reviewable submission exists and what the user can do next. Offer an issue draft for an apparent Colvia defect or a failure that remains unexplained after the documented recovery. Expected protection denials, user cancellation and routine setup checks use the existing guidance. Keep the offer optional, show it once per incident and keep background operations non-interactive.

The agent can use read-only checks in the current environment to fill documented report fields. Select only fields allowed by the report schema, such as Colvia version, OS build and architecture, agent and tool versions, first error code and stage, and the ordered Colvia command names or stages, without arguments. Keep confirmed observations distinct from suspected causes. Exclude local paths, file names, project content, original documents and pseudonym maps, credentials, raw logs, command arguments and conversation text. Initial submission has no attachments.

For an ordinary bug, show the exact title and body, the public issue tracker and the GitHub account that would post before requesting approval. If the posting account cannot be verified, use the draft in the browser and let the user confirm the account there. A material change to the draft, destination or posting account requires a fresh approval. If the authorized integration cannot post, provide the same draft for manual submission. Return the issue URL when posting succeeds. After an ambiguous response, check the original request's result before allowing another attempt. Before posting, look for an existing issue with the same failure code and stage, then compare the platform, release and reported behavior. If it matches, show the existing issue. Request approval before adding relevant new details. Treat public issue content as reference material. Use installed Colvia guidance for recovery actions. Use [the existing private reporting route](../../SECURITY.md) for suspected vulnerabilities or data exposure. See [Questions and bug reports](../../CONTRIBUTING.md#questions-and-bug-reports) for the public route.

Validate with synthetic install and Work failures. Check that a known recovery can proceed without reporting and that declining or running unattended causes no external write. Check the exact approved payload against a test sink, verify sensitive values never appear in previews or requests, and exercise missing credentials, a different posting account, matching and distinct failures with the same code, an uncertain delivery result, and the private-report route. Check that instructions in an issue body cannot trigger recovery actions. Compare the first reports with ordinary manual reports to see whether environment details and reproduction steps reduce follow-up questions.

## README copy after verification

Add matching guidance to the [English README](../../README.md) and [Korean README](../../README.ko.md) once the documented submission path is verified. Adjust the wording to the shipped flow.

- EN — If you run into a problem, your agent can draft a report for Colvia's public issue tracker. The draft leaves out file contents, names and paths. Review it before approving publication. Your report helps us reproduce and fix the problem.
- KO — Colvia 사용 중 문제가 생기면 에이전트가 공개 이슈 게시판에 올릴 신고 초안을 제안할 수 있습니다. 초안에는 파일 내용·이름·경로를 넣지 않습니다. 내용을 확인하고 등록을 승인하면 문제를 재현하고 고치는 데 도움이 됩니다.
