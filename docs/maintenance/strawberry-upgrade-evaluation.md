# Issue #2244: Strawberry GraphQL upgrade evaluation

Reviewed 2026-12-23. Decision: hold the dependency edit until the target pair and schema compatibility are verified.
This is a draft issue comment; it has not been posted. Requirements, schema, and generated files are unchanged.
Only files and upstream documentation were read. No installation, backend test, schema export, or codegen was run.

## Versions and target clarification

`django-backend/requirements.txt` pins `strawberry-graphql==0.289.0`,
`strawberry-graphql-django==0.74.1`, and `graphql-core==3.2.7`.
Strawberry uses **0.x releases**; the issue's phrase "major upgrade" does not identify a target version.
The [upstream 0.345.0 release][release] is a confirmed available newer release.
An authoritative latest version was not established: the retrieved GitHub latest-release page was stale.
Confirm the exact Dependabot proposal against [PyPI metadata][pypi] before selecting a final target.

## Exact blockers and compatibility risks

1. The proposal's exact target is missing. Select and record a Strawberry version and confirm whether the
   existing Django integration 0.74.1 and graphql-core 3.2.7 support it, including their dependency constraints.
   A compatible integration release has not been verified; do not invent a version or widen pins speculatively.
1. Read all intervening [breaking changes][breaking] and release notes for the selected target.
   Version [0.320.0][transport] makes multipart subscription transports opt-in.
   This repository uses a Channels `GraphQLWSConsumer` and a custom Django GraphQL view;
   verify the actual transport contract before deciding whether that change needs a workaround.
   Do not enable an unused transport simply because an upstream example includes it.
1. `schema.py` registers `MaxQueryDepthExtension(max_depth=7)`, `GraphQLRateLimitExtension`,
   `GraphQLResolverLoggingExtension`, and `N1QueryDetectorExtension`.
   The depth extension subclasses `QueryDepthLimiter`; rate limiting reads `execution_context` in
   `on_operation`; logging and N+1 detection wrap resolver calls. These lifecycle and sync/async contracts
   need behavioral verification against the selected version.
1. Query complexity is enforced in `graphql_views.py` using `graphql_complexity.py`.
   Verify both view-level complexity handling and extension-level depth/rate limiting; schema construction
   alone cannot show that the endpoint's protections remain effective.
1. The frontend codegen defaults to the checked-in `soroscan-frontend/src/schema.graphql`.
   Running codegen against that unchanged file alone would not prove backend schema compatibility.
   Export the baseline and upgraded backend schemas, compare their public contracts, then regenerate
   frontend output against the upgraded schema and review the resulting diff.
1. The full backend suite, targeted GraphQL checks, schema comparison, and frontend generation are unexecuted.
   Under the current file-only constraint, a green upgrade cannot be claimed.

## Security priority

[CVE-2026-150207][advisory] lists Strawberry versions from 0.78.0 up to, but excluding, **0.343.3** as affected
by excessive fragment-validation work in query limiters. This repository pins an affected version and
uses `QueryDepthLimiter` through its subclass. Prioritize a compatible version **at least 0.343.3**;
this note does not remediate the current pin or establish exploitability of the complete deployed endpoint.
Do not assume the issue's general claim about security fixes applies to all older release lines without evidence.

## Validation required before a dedicated upgrade PR

- Run the full backend suite plus GraphQL schema, contract query, registration, public field,
  field authorization, complexity, rate limit, introspection, and logging tests.
- Check accepted/rejected query depth, rate limits, resolver error handling, N+1 reporting,
  and WebSocket subscription behavior, including sync/async paths.
- Compare exported SDL before and after the upgrade, then run frontend codegen against the upgraded SDL.
- Require affected CI jobs to pass. List any necessary extension/transport changes in the PR description.
- Keep this dependency change separate from TypeScript, Vitest, and image-scan changes.

## Revisit

Revisit **2026-12-24** because the query-limiter fix is already available in **0.343.3**.
That release unblocks the cited upstream security fix, but does not prove compatibility with this repository.
No future Strawberry release is known to resolve the missing target selection or unexecuted validation.
Breaking-change workarounds applied in this review: none.

[release]: https://strawberry.rocks/release/0.345.0
[pypi]: https://pypi.org/pypi/strawberry-graphql/json
[breaking]: https://strawberry.rocks/docs/breaking-changes
[transport]: https://strawberry.rocks/docs/breaking-changes/0.320.0
[advisory]: https://osv.dev/vulnerability/CVE-2026-150207
