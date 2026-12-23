# soroscan_core

The core Soroban smart contract for SoroScan. It accepts event submissions from
authorized indexers, emits standardized events for off-chain consumption, and
maintains per-contract event counters and recent-event buffers.

---

## Prerequisites

| Tool | Version | Install |
| ---- | ------- | -------- |
| Rust | 1.85.0 (pinned) | Pinned to 1.85.0 by [`../rust-toolchain.toml`](../rust-toolchain.toml); rustup installs it automatically |
| `wasm32v1-none` target | — | Installed automatically by [`../rust-toolchain.toml`](../rust-toolchain.toml) |
| Stellar CLI (`stellar`) | 21+ | See [Stellar CLI docs](https://developers.stellar.org/docs/tools/stellar-cli) |

> **Note:** The Stellar CLI was previously distributed as `soroban`. If you have
> an older installation, replace `stellar` with `soroban` in the commands below.
>
> **Wasm target:** build with `--target wasm32v1-none`. On Rust 1.82 and later,
> targeting `wasm32-unknown-unknown` produces a contract that fails at runtime
> with `WasmVm InvalidAction`. The pinned toolchain file installs the correct
> target for you. See the
> [Troubleshooting Guide](../../docs/troubleshooting/guide.md#25-soroban-contract-wasmvm-invalidaction-error)
> for details and how to verify your active target.

---

## Building

### 1. Compile to WASM

Run from the `soroscan_core/` directory:

```bash
cargo build --target wasm32v1-none --release
```

The compiled binary is placed at:

```
target/wasm32v1-none/release/soroscan_core.wasm
```

### 2. Optimize the WASM binary (recommended)

The `Cargo.toml` release profile already applies size optimizations
(`opt-level = "z"`, `lto = true`, `strip = "symbols"`). For an additional
size reduction you can run the Stellar CLI optimizer:

```bash
stellar contract optimize \
  --wasm target/wasm32v1-none/release/soroscan_core.wasm
```

This produces an optimized file alongside the original:

```
target/wasm32v1-none/release/soroscan_core.optimized.wasm
```

---

## Running Tests

```bash
cargo test
```

All tests use `soroban-sdk`'s `testutils` feature (`Env::default()`,
`register_contract`, `mock_all_auths`) and run entirely off-chain — no network
connection is required.

### Test coverage

| Test | What it covers |
| ---- | -------------- |
| `test_add_indexer` | Admin can add an indexer; `IndexerAdded` event is emitted |
| `test_remove_indexer` | Admin can remove an indexer; `IndexerRemoved` event is emitted |
| `test_pause_indexer` | Admin can pause an indexer; `IndexerPaused` event is emitted |
| `test_resume_indexer` | Admin can resume a paused indexer; `IndexerResumed` event is emitted |
| `test_transfer_admin` | Admin ownership is transferred; `AdminTransferred` event is emitted |
| `test_pause_contract` | Admin can pause the contract; `ContractPaused` event is emitted |
| `test_unpause_contract` | Admin can unpause the contract; `ContractUnpaused` event is emitted |
| `test_rejected_calls_publish_no_events` | Unauthorized/rejected calls emit no events |
| `test_record_event_topics_and_payload` | `record_event` emits the expected topics and payload |
| `test_record_event_stored_record_matches` | Stored record matches the submitted event |
| `test_structured_event_duplicate_correlation` | Structured SC-38 events handle duplicate correlation IDs |
| `test_tagged_event` | Tagged SC-24 events are emitted correctly |

---

## Deploying

### Testnet

```bash
stellar contract deploy \
  --wasm target/wasm32v1-none/release/soroscan_core.wasm \
  --source <YOUR_SECRET_KEY_OR_ALIAS> \
  --network testnet
```

Stellar CLI resolves `--network testnet` automatically when you have configured
it via `stellar network add`. To configure it manually:

```bash
stellar network add testnet \
  --rpc-url [https://soroban-testnet.stellar.org](https://soroban-testnet.stellar.org) \
  --network-passphrase "Test SDF Network ; September 2015"
```

### Futurenet / Custom RPC

```bash
stellar contract deploy \
  --wasm target/wasm32v1-none/release/soroscan_core.wasm \
  --source <YOUR_SECRET_KEY_OR_ALIAS> \
  --rpc-url <RPC_URL> \
  --network-passphrase "<NETWORK_PASSPHRASE>"
```

A successful deploy prints the new **contract ID** (a `C…` address). Copy it
into your environment configuration:

```bash
# django-backend/.env
SOROSCAN_CONTRACT_ID=CXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX
```

### Initializing the contract

After deployment, call `initialize` to set the contract admin:

```bash
stellar contract invoke \
  --id <CONTRACT_ID> \
  --source <YOUR_SECRET_KEY_OR_ALIAS> \
  --network testnet \
  -- \
  initialize \
  --admin <ADMIN_ADDRESS>
```

---

## Quick Reference

```bash
# 0. Toolchain and wasm32v1-none target are pinned by ../rust-toolchain.toml;
#    rustup installs them automatically on first cargo command.

# 1. Build
cargo build --target wasm32v1-none --release

# 2. (Optional) Optimize
stellar contract optimize \
  --wasm target/wasm32v1-none/release/soroscan_core.wasm

# 3. Deploy to testnet
stellar contract deploy \
  --wasm target/wasm32v1-none/release/soroscan_core.wasm \
  --source <YOUR_SECRET_KEY_OR_ALIAS> \
  --network testnet

# 4. Initialize
stellar contract invoke \
  --id <CONTRACT_ID> \
  --source <YOUR_SECRET_KEY_OR_ALIAS> \
  --network testnet \
  -- initialize --admin <ADMIN_ADDRESS>
```

---

## Related

- [Soroban Contracts README](../README.md) — workspace-level build and test overview
- [Troubleshooting: `WasmVm InvalidAction`](../../docs/troubleshooting/guide.md#25-soroban-contract-wasmvm-invalidaction-error) — cause, fix, and target verification for Rust 1.82+ builds
- [SoroScan Django Backend](../../django-backend/) — ingestion layer and API
- [Stellar CLI documentation](https://developers.stellar.org/docs/tools/stellar-cli)
- [Soroban SDK documentation](https://developers.stellar.org/docs/smart-contracts)