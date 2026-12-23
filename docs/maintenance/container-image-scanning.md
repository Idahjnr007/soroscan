# Issue #2220: Container image scanning

The workflow in `.github/workflows/image-scan.yml` builds and scans the backend and frontend images separately.
It runs on relevant pull requests, matching pushes to main/dev, every Monday at 04:00 UTC, and manual dispatch.
The Docker contexts match the existing Compose build workflow: `django-backend` for the backend and the
repository root for `soroscan-frontend/Dockerfile.frontend`.

## Reporting and permissions

The [Trivy action v0.36.0][action] is pinned to commit `ed142fd0673e97e23eac54620cfb913e5ce36c25`.
The scanner version is explicitly set to [v0.77.0][scanner]. It scans OS and language dependencies,
reports HIGH/CRITICAL vulnerabilities, and ignores vulnerabilities with no available fix.
`limit-severities-for-sarif` applies the severity filter to SARIF output too.

The initial mode is report-only (`exit-code: "0"`). Findings do not fail the scan; build, scanner,
artifact, and SARIF publication failures still fail their jobs. Each image produces a SARIF artifact
retained for 14 days. A separate upload job publishes per-image categories to GitHub code scanning;
only that job has `security-events: write`, and it does not build images or run repository scripts.
Code scanning must be enabled and available for the repository for publication to succeed.

Fork and Dependabot runs build and scan with read-only permissions and retain SARIF artifacts.
They skip Security-tab publication; a trusted branch push or scheduled run publishes those results.
The workflow does not use `pull_request_target` or pass repository secrets into image builds.

## Initial findings and follow-up

Status as of 2026-12-23: **no image builds or scans have been run in this review**.
No specific image findings, clean bill of health, or completed CI validation can be reported yet.
No ignore file was added because there are no reviewed findings to accept.

After the first authorized CI run:

1. Review both SARIF artifacts and Security-tab categories. Record the run URL and actual findings in the PR.
1. For each finding needing a base-image change, create a follow-up issue identifying image, CVE,
   affected package/version, fixed version, owner, and the source scan run.
1. Fix findings or record a justified acceptance in `.trivyignore`, with a reason, owner, issue link,
   and review/expiry date for each entry. Review unfixed findings separately when planning remediation,
   since this workflow deliberately filters them out.
1. Revisit report-only mode by **2027-01-06**. Change the scanner exit code to `"1"` once the baseline
   is fixed or explicitly accepted, and verify findings then fail the scan while reports remain available.
   When enabling enforcement, make report retention run after a failed scan and review publication dependencies.
1. Run actionlint and require the workflow's Checks results to pass before merging.

These follow-ups remain pending. No issue comments, follow-up issues, or PRs were published by this review.
No local installs, builds, scans, tests, package commands, or actionlint checks were executed.

[action]: https://github.com/aquasecurity/trivy-action/releases/tag/v0.36.0
[scanner]: https://github.com/aquasecurity/trivy/releases/tag/v0.77.0
