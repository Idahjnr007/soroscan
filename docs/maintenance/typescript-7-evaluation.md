# Issue #2245: TypeScript 7 evaluation

Reviewed 2026-12-23. Decision: blocked pending compiler-tooling compatibility and configuration migration.
This is a draft issue comment; it has not been posted. No manifests, tsconfigs, or lockfiles were changed.
Only files and upstream documentation were read. No installation, type check, lint, build, or test was run.

## Versions and upstream guidance

| Project | Manifest TypeScript range |
| --- | --- |
| Frontend | `^5` |
| SDK | `^5.4.5` |
| Admin | `^5.0.0` |

The SDK npm lockfile resolves TypeScript 5.9.3.
[npm latest metadata](https://registry.npmjs.org/typescript/latest) reports **7.1.2**.
Review both the [TypeScript 6 migration notes][ts6] and the [TypeScript 7.1 announcement][ts71];
7.1's new API does not by itself establish compatibility with tools written for the old compiler API.

## Exact blockers

1. `admin/tsconfig.json` and `sdk/typescript/tsconfig.cjs.json` use `moduleResolution: node`.
   This legacy Node 10 strategy was deprecated in TypeScript 6 and is a migration concern for 7.
   The admin app needs a bundler-compatible configuration. The SDK needs a deliberate CJS emit strategy:
   changing to NodeNext alone would follow the SDK's `type: module` and could produce ESM instead of CJS.
1. The frontend npm lockfile contains `@typescript-eslint/parser` 8.56.1 with a TypeScript peer range
   `>=4.8.4 <6.0.0`, and `ts-jest` 29.4.6 with `>=4.3 <6`.
   Its manifest requests newer `ts-jest: ^29.4.15`, so the local npm lockfile is also not evidence of the
   manifest's resolved dependency graph. Inspect the lockfile used by each CI job before planning changes.
   Check [typescript-eslint support][eslint-support] and [ts-jest's compiler compatibility][ts-jest-support].
   Do not assume a widened peer range guarantees support for the new API.
1. Frontend Jest uses `next/jest.js`, not a configured ts-jest transform, but the ts-jest dependency remains
   part of resolution. Its [upstream TypeScript 7 discussion][ts-jest-7] documents a side-by-side compiler
   approach and remaining API differences. Decide whether to use that supported approach, remove an unused
   dependency in a separately justified change, or wait for direct support; do not force peer resolution.
1. The frontend Jest configuration is TypeScript and `ts-node` is declared. Verify config loading as well
   as test transforms, Next.js build integration, and the ESLint Next/TypeScript presets.
1. SDK CJS output is renamed from `.js` to `.cjs` by `scripts/rename-cjs.mjs`.
   Both the main entry point and `./hooks` export separate ESM/CJS declarations. Declaration paths and
   relative imports must resolve for downstream consumers after a compiler migration.
1. Admin's lint script is `next lint`; no direct ESLint dependency is declared in its manifest.
   Establish whether that baseline step works independently before attributing any failure to TypeScript 7.
1. No dependency graph was regenerated and no required executable checks were performed.
   A manifest-only bump would leave reproducible CI installation and output compatibility unproven.

## Required validation when execution is authorized

- Type-check, lint, and production-build each project using its CI package manager and lockfile.
- Exercise frontend Jest configuration loading and tests, and verify the selected compiler integration
  for typescript-eslint, ts-node, and ts-jest where used.
- Build SDK ESM and CJS outputs with declarations. Check both public entry points from ESM and CJS consumers,
  including declaration resolution. Review declaration differences caused by changed type ordering.
- Recheck SDK and admin ambient types: upstream TypeScript 6 changed automatic `@types` inclusion defaults.
  The frontend already lists `jest` and `node` explicitly.
- Keep the TypeScript upgrade separate from Vitest and Strawberry changes.

## Revisit

Revisit on **2027-01-06**, or earlier after compiler integration support and a CJS migration are agreed.
**TypeScript 7.1.2 is available**, but no verified ts-jest/typescript-eslint release combination has been
established here that unblocks a direct replacement. Record exact compatible versions and regenerated
lockfiles in the eventual PR. No future release number is promised as an automatic fix.
Breaking-change workarounds applied in this review: none; all migration work remains explicit above.

[ts6]: https://www.typescriptlang.org/docs/handbook/release-notes/typescript-6-0.html
[ts71]: https://devblogs.microsoft.com/typescript/announcing-typescript-7-1/
[eslint-support]: https://typescript-eslint.io/users/dependency-versions/
[ts-jest-support]: https://kulshekhar.github.io/ts-jest/docs/next/getting-started/options/compiler
[ts-jest-7]: https://github.com/kulshekhar/ts-jest/issues/5366
