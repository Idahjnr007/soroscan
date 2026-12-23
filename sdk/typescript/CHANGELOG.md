# Changelog

All notable changes to `@soroscan/sdk` are documented here using
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- `recordEvent()` validates the contract ID, event type and payload hash
  before submitting to `/api/ingest/record/`.
- The npm package includes this changelog.

### Changed

- **Breaking:** Node.js 22 or later is required. Upgrade older development,
  CI and production runtimes before updating the SDK.

## [0.2.0] - 2026-12-20

### Added

- Support for contract queries under `/v1/contracts` and webhook management
  under `/v1/webhooks`. Use `testWebhook()` to request a test delivery.
- Contract health, statistics, recent events and multi-contract event queries.
- Event and contract query builders, pagination helpers and batch recording.
- React hooks exported from `@soroscan/sdk/hooks`.
- WebSocket message buffering and webhook signature verification.
- Typed HTTP and network errors, configurable request timeouts and retries
  with backoff for HTTP 429 and 5xx responses.

### Changed

- **Breaking for React hook users:** The hooks now require Apollo Client 4.
  Update `@apollo/client` from 3.x to 4.x if you use the hooks. The core
  client does not require Apollo.

### Fixed

- `recordStructuredEvent()` now sends requests to
  `POST /api/ingest/record/structured/`. Update any proxy rules or mocks
  that still expect `/api/record/structured/`.
- Event queries now encode URL parameters correctly.

[Unreleased]: https://github.com/SoroScan/soroscan/commits/dev/sdk/typescript/
[0.2.0]: https://github.com/SoroScan/soroscan/commit/8ccc2278863455a7e33c7a1c02d5da74f91e72a8
