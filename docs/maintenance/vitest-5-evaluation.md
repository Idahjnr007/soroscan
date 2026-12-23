# Issue #2246: Vitest 5 evaluation

Reviewed 2026-12-23. Decision: blocked pending runtime and configuration migration.
This is a draft issue comment; it has not been posted. No dependencies or lockfiles were changed.
Only files and upstream documentation were read. No installation, build, test, or coverage command was run.

## Versions and evidence

- `sdk/typescript/package.json` requests `vitest: ^2.1.9`; its local npm lockfile resolves 2.1.9.
- The [npm latest metadata](https://registry.npmjs.org/vitest/latest) reports 5.1.2.
- The [Vitest 5 migration guide](https://vitest.dev/guide/migration/) requires a newer Node runtime and Vite.
- The [Vitest 4 migration guide](https://v4.vitest.dev/guide/migration) covers intermediate breaking changes.

## Exact blockers and required changes

1. Vitest 5.1.2 requires Node `^22.12.0 || ^24.0.0 || >=26.0.0`.
   SDK test, integration, release, and TypeScript Pact workflows currently select Node 20.
   Move all SDK development/test jobs to a supported runtime before changing Vitest.
   The SDK's published `engines.node >=18` describes consumer support; changing a test runner alone
   does not establish that a higher consumer minimum is necessary.
1. `sdk/typescript/vitest.config.ts` uses `environmentMatchGlobs`, removed in Vitest 4.
   Replace it with separate Node and jsdom test projects. Include `test/hooks.test.tsx` only in the
   jsdom project and exclude it from the Node project. Preserve the `.js` to `.ts` import alias in both.
1. Vite is now a required peer, with supported ranges `^6.4.0 || ^7.0.0 || ^8.0.0` in 5.1.2.
   Resolve it deliberately with the SDK's lockfile, without changing the frontend's Vite dependency.
1. The SDK declares no coverage provider or coverage script. Add a matching
   `@vitest/coverage-v8` version when the upgrade proceeds, specify `coverage.include` for `src/**`,
   and retain a report. Vitest 4 changed V8 remapping and coverage defaults, so report differences need review.
1. The SDK unit workflow excludes Pact and integration tests. A green unit job alone cannot satisfy this issue.
   Hooks, timeout/retry, Pact, and the service-backed integration job must all be checked.
1. Dependency resolution and all behavioral checks remain unverified under the file-only constraint.
   Do not hand-edit resolved packages or integrity values in the lockfiles.

## Behavioral checks required before an upgrade PR

- In `test/timeout.test.ts`, the fake-timer default timeout must still reject after 10,000 ms.
  Keep the rejection assertion attached before advancing timers; timeouts must not trigger retries.
- In `test/retry.test.ts`, the deterministic jitter case must issue one request at 49 ms and retry at 50 ms.
  Retain assertions for 429/5xx retries, ordinary 4xx rejection, and exhausted retry counts.
- Run the hooks suite in jsdom and the Pact suite with its native dependencies available.
- Review mock changes across versions 3, 4, and 5, including Vitest 5's default `clearMocks: true`.
  Do not change timer behavior or weaken assertions just to make the new runner pass.
- Compare coverage with the current runner and require all affected CI jobs to pass.

## Revisit

Revisit on **2027-01-06**, or sooner when SDK CI uses a supported Node release.
Vitest **5.1.2 is already available**; no future Vitest release is known to remove these blockers.
Repository migration, regenerated lockfiles, and executed checks are what unblock the upgrade.
Breaking-change workarounds applied in this review: none. List any eventual configuration and mock changes
in a dedicated Vitest PR, without TypeScript or backend dependency upgrades.
