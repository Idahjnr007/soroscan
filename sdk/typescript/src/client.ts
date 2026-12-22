import type {
  SoroScanClientConfig,
  SoroScanApiErrorResponse,
  ContractHealth,
  GetEventsParams,
  GetEventsResponse,
  GetEventsByContractsParams,
  GetEventsByContractsResponse,
  RecordStructuredEventParams,
  RecordStructuredEventResponse,
  RecordTaggedEventParams,
  RecordTaggedEventResponse,
  GetContractsParams,
  GetContractsResponse,
  GetContractParams,
  Contract,
  GetTransactionsParams,
  GetTransactionsResponse,
  GetLedgersParams,
  GetLedgersResponse,
  GetAccountParams,
  Account,
  SubscribeWebhookParams,
  UpdateWebhookParams,
  Webhook,
  WebhookListResponse,
  PaginatedResponse,
  RecordEventsBatchParams,
  RecordEventsBatchResponse,
  IndexerStats,
  ContractStatus,
  ContractStats,
  AddIndexerParams,
  AddIndexerResponse,
  GetAdminResponse,
  IsIndexerResponse,
} from "./types.js";
import { MAX_RECENT_EVENTS_LIMIT } from "./types.js";
import { EventQueryBuilder, ContractQueryBuilder } from "./builder.js";

// ─────────────────────────────────────────────────────────────────────────────
// Error classes — re-exported from errors.ts for backward compatibility
// ─────────────────────────────────────────────────────────────────────────────

export {
  SoroScanError,
  SoroScanApiError as SoroScanApiError,
  SoroScanAuthenticationError,
  SoroScanAuthorizationError,
  SoroScanNotFoundError,
  SoroScanRateLimitError,
  SoroScanValidationError,
  SoroScanServerError,
  SoroScanNetworkError,
  SoroScanTimeoutError,
  SoroScanConnectionError,
} from "./errors.js";
import {
  SoroScanError,
  mapApiError,
  SoroScanTimeoutError,
  SoroScanConnectionError,
  SoroScanValidationError,
} from "./errors.js";

// ─────────────────────────────────────────────────────────────────────────────
// Helpers
// ─────────────────────────────────────────────────────────────────────────────

function toQueryString(params: Record<string, unknown>): string {
  const entries = Object.entries(params).filter(
    ([, v]) => v !== undefined && v !== null
  );
  if (entries.length === 0) return "";
  return "?" + new URLSearchParams(entries.map(([k, v]) => [k, String(v)])).toString();
}

// ─────────────────────────────────────────────────────────────────────────────
// Client
// ─────────────────────────────────────────────────────────────────────────────

/** Default User-Agent sent with every SDK request. */
export const DEFAULT_USER_AGENT = "SoroScan-TS-SDK/1.4.0";

export class SoroScanClient {
  readonly #baseUrl: string;
  readonly #apiKey: string | undefined;
  readonly #userAgent: string;
  readonly #timeoutMs: number;
  readonly #maxRetries: number;
  readonly #initialDelayMs: number;
  readonly #maxDelayMs: number;

  constructor(config: SoroScanClientConfig) {
    if (!config.baseUrl) {
      throw new Error("SoroScanClient: baseUrl is required");
    }
    this.#baseUrl = config.baseUrl.replace(/\/$/, "");
    this.#apiKey = config.apiKey;
    this.#userAgent = config.userAgent ?? DEFAULT_USER_AGENT;
    this.#timeoutMs = config.timeoutMs ?? 10_000;
    this.#maxRetries = Math.max(0, Math.trunc(config.maxRetries ?? 3));
    this.#initialDelayMs = Math.max(0, config.initialDelayMs ?? 250);
    this.#maxDelayMs = Math.max(0, config.maxDelayMs ?? 10_000);
  }

  // ─── Core fetch ────────────────────────────────────────────────────────────
  async #request<T>(
    method: "GET" | "POST" | "PATCH" | "DELETE",
    path: string,
    options: {
      query?: Record<string, unknown>;
      body?: unknown;
    } = {}
  ): Promise<T> {
    const url =
      this.#baseUrl +
      path +
      (options.query ? toQueryString(options.query) : "");
    const headers: Record<string, string> = {
      "Content-Type": "application/json",
      Accept: "application/json",
      "User-Agent": this.#userAgent,
    };
    if (this.#apiKey) {
      headers["Authorization"] = `Bearer ${this.#apiKey}`;
    }

    const init: Omit<RequestInit, "signal"> = {
      method,
      headers,
    };
    if (options.body !== undefined) {
      init.body = JSON.stringify(options.body);
    }

    for (let attempt = 0; ; attempt += 1) {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), this.#timeoutMs);
      let response: Response;

      try {
        response = await fetch(url, {
          ...init,
          signal: controller.signal as RequestInit["signal"],
        });
      } catch (err) {
        clearTimeout(timer);
        if (err instanceof Error && err.name === "AbortError") {
          throw new SoroScanTimeoutError(
            `SoroScanClient: request timed out after ${this.#timeoutMs}ms`,
            url,
            this.#timeoutMs
          );
        }
        // Transport-level failure (DNS, connection refused, etc.)
        const msg = err instanceof Error ? err.message : String(err);
        throw new SoroScanConnectionError(
          `SoroScanClient: network error — ${msg}`,
          url
        );
      } finally {
        clearTimeout(timer);
      }

      const retryable =
        response.status === 429 ||
        (response.status >= 500 && response.status <= 599);

      if (retryable && attempt < this.#maxRetries) {
        const exponentialCeiling = Math.min(
          this.#maxDelayMs,
          this.#initialDelayMs * 2 ** attempt
        );
        const delayMs = Math.random() * exponentialCeiling;
        if (delayMs > 0) {
          await new Promise<void>((resolve) => setTimeout(resolve, delayMs));
        }
        continue;
      }

      if (response.status === 204) {
        return undefined as T;
      }

      const json = await response.json().catch(() => null);

      if (!response.ok) {
        const body = (json as Record<string, unknown> | null) ?? {};
        const code =
          (body["code"] as string | undefined) ??
          (body["error"] as string | undefined) ??
          "unknown_error";
        const message =
          (body["message"] as string | undefined) ??
          (body["detail"] as string | undefined) ??
          `HTTP ${response.status} ${response.statusText}`;
        throw mapApiError(response.status, code, message, body);
      }

      return json as T;
    }
  }

  // ─── Builder factories (SC-10) ────────────────────────────────────────────

  /**
   * Create a fluent event query builder (SC-10).
   *
   * @example
   * const result = await client
   *   .events()
   *   .filterByContract("CCAAA...")
   *   .filterByEventType("transfer")
   *   .filterByLedgerRange(1_000, 2_000)
   *   .execute();
   */
  events(): EventQueryBuilder {
    return new EventQueryBuilder(this);
  }

  /**
   * Create a fluent contract query builder (SC-10).
   *
   * @example
   * const result = await client
   *   .contracts()
   *   .filterByType("token")
   *   .filterByVerified(true)
   *   .search("my-token")
   *   .execute();
   */
  contracts(): ContractQueryBuilder {
    return new ContractQueryBuilder(this);
  }

  // ─── Events ────────────────────────────────────────────────────────────────

  /**
   * Retrieve a paginated list of contract events.
   *
   * @example
   * const result = await client.getEvents({ contractId: 'CCAAA...', first: 50 });
   * for (const event of result.items) { console.log(event.type, event.txHash); }
   */
  async getEvents(params: GetEventsParams = {}): Promise<GetEventsResponse> {
    return this.#request<GetEventsResponse>("GET", "/v1/events", {
      query: params as Record<string, unknown>,
    });
  }

  /** Fetch events for several contracts with one indexed query. */
  async getEventsByContracts(
    params: GetEventsByContractsParams
  ): Promise<GetEventsByContractsResponse> {
    return this.#request<GetEventsByContractsResponse>("POST", "/v1/events/by-contracts", {
      body: params,
    });
  }

  /**
   * Submit an SC-38 structured event. The correlation ID makes retry handling
   * explicit: the contract rejects a repeated ID without publishing twice.
   */
  async recordStructuredEvent(
    params: RecordStructuredEventParams
  ): Promise<RecordStructuredEventResponse> {
    const response = await this.#request<{
      status: "submitted" | "failed";
      tx_hash?: string;
      transaction_status: string;
      error?: string;
    }>("POST", "/api/ingest/record/structured/", {
      body: {
        contract_id: params.contractId,
        event_type: params.eventType,
        payload_hash: params.payloadHash,
        schema_version: params.schemaVersion,
        correlation_id: params.correlationId,
      },
    });
    return {
      status: response.status,
      txHash: response.tx_hash,
      transactionStatus: response.transaction_status,
      error: response.error,
    };
  }

  // ─── Contracts ─────────────────────────────────────────────────────────────


  /**
   * Retrieve a paginated list of deployed contracts.
   *
   * @example
   * const result = await client.getContracts({ type: 'token', verified: true });
   */
  async getContracts(
    params: GetContractsParams = {}
  ): Promise<GetContractsResponse> {
    return this.#request<GetContractsResponse>("GET", "/v1/contracts", {
      query: params as Record<string, unknown>,
    });
  }

  /**
   * Retrieve details for a single contract by its address.
   *
   * @example
   * const contract = await client.getContract({ contractId: 'CCAAA...' });
   */
  async getContract(params: GetContractParams): Promise<Contract> {
    const { contractId } = params;
    return this.#request<Contract>(
      "GET",
      `/v1/contracts/${encodeURIComponent(contractId)}`
    );
  }

  /**
   * Get recent events for a specific contract (SC-16).
   *
   * @example
   * const events = await client.getContractEvents('CCAAA...', 20);
   * for (const event of events) {
   *   console.log(event.event_type, event.timestamp);
   * }
   */
  async getContractEvents(
    contractId: string,
    limit: number = 100
  ): Promise<import("./types.js").ContractEvent[]> {
    return this.#request<import("./types.js").ContractEvent[]>(
      "GET",
      `/v1/contracts/${encodeURIComponent(contractId)}/events`,
      { query: { limit } }
    );
  }

  /**
   * Get the most recent events for a specific contract, newest first (SC-30).
   *
   * `limit` must be between 1 and `MAX_RECENT_EVENTS_LIMIT` (20). An
   * out-of-range value is rejected before any request is sent.
   *
   * @example
   * const events = await client.getContractRecentEvents('CCAAA...', 20);
   * for (const event of events) {
   *   console.log(event.event_type, event.timestamp);
   * }
   */
  async getContractRecentEvents(
    contractId: string,
    limit: number = 10
  ): Promise<import("./types.js").ContractEvent[]> {
    if (!Number.isFinite(limit) || limit < 1 || limit > MAX_RECENT_EVENTS_LIMIT) {
      throw new SoroScanValidationError(
        `getContractRecentEvents: limit must be between 1 and ${MAX_RECENT_EVENTS_LIMIT}`,
        "validation_error",
        { field: "limit", value: limit },
        "limit",
        limit
      );
    }
    const safeLimit = Math.trunc(limit);
    return this.#request<import("./types.js").ContractEvent[]>(
      "GET",
      `/api/ingest/contracts/${encodeURIComponent(contractId)}/recent-events/`,
      { query: { limit: safeLimit } }
    );
  }

  /**
   * Get aggregate statistics for a contract (SC-42).
   *
   * The backend `stats` action is keyed by the contract's database id (not its
   * Stellar address), so `contractId` here is the database id. The returned
   * `ContractStats.contractId` is the Stellar address reported by the API.
   *
   * @example
   * const stats = await client.getContractStats('42');
   * console.log(stats.totalEvents, stats.latestLedger);
   */
  async getContractStats(contractId: string): Promise<ContractStats> {
    const raw = await this.#request<{
      contract_id?: unknown;
      name?: unknown;
      total_events?: unknown;
      unique_event_types?: unknown;
      latest_ledger?: unknown;
      last_activity?: unknown;
    }>(
      "GET",
      `/api/ingest/contracts/${encodeURIComponent(contractId)}/stats/`
    );

    if (
      !raw ||
      typeof raw.contract_id !== "string" ||
      typeof raw.name !== "string" ||
      typeof raw.total_events !== "number" ||
      typeof raw.unique_event_types !== "number"
    ) {
      throw new SoroScanValidationError(
        "SoroScanClient: invalid contract stats response",
        "invalid_response"
      );
    }

    const latestLedger =
      typeof raw.latest_ledger === "number" ? raw.latest_ledger : null;
    const lastActivity =
      typeof raw.last_activity === "string" ? raw.last_activity : null;

    return {
      contractId: raw.contract_id,
      name: raw.name,
      totalEvents: raw.total_events,
      uniqueEventTypes: raw.unique_event_types,
      latestLedger,
      lastActivity,
    };
  }

  /**
   * Get health status for a tracked contract (SC-16).
   *
   * @example
   * const health = await client.getContractHealth('CCAAA...');
   * console.log('Status:', health.status);
   * console.log('Consecutive failures:', health.consecutiveFailures);
   */
  async getContractHealth(contractId: string): Promise<ContractHealth> {
    return this.#request<ContractHealth>(
      "GET",
      `/v1/contracts/${encodeURIComponent(contractId)}/health`
    );
  }

  // ─── Transactions ──────────────────────────────────────────────────────────

  /**
   * Submit an SC-24 tagged event.
   *
   * Tags are short producer-defined classification strings (e.g. `["defi",
   * "token"]`) that allow off-chain indexers to filter events without decoding
   * the full payload. At most 4 tags may be supplied per event.
   *
   * @example
   * const result = await client.recordTaggedEvent({
   *   contractId: 'CCAAA...',
   *   eventType: 'transfer',
   *   payloadHash: 'a'.repeat(64),
   *   tags: ['defi', 'token'],
   * });
   */
  async recordTaggedEvent(
    params: RecordTaggedEventParams
  ): Promise<RecordTaggedEventResponse> {
    const response = await this.#request<{
      status: "submitted" | "failed";
      tx_hash?: string;
      transaction_status: string;
      error?: string;
      tags: string[];
    }>("POST", "/api/record/tagged/", {
      body: {
        contract_id: params.contractId,
        event_type: params.eventType,
        payload_hash: params.payloadHash,
        tags: params.tags ?? [],
      },
    });
    return {
      status: response.status,
      txHash: response.tx_hash,
      transactionStatus: response.transaction_status,
      error: response.error,
      tags: response.tags,
    };
  }

  /**
   * Retrieve a paginated list of transactions, optionally filtered by contract
   * or account.
   */
  async getTransactions(
    params: GetTransactionsParams = {}
  ): Promise<GetTransactionsResponse> {
    return this.#request<GetTransactionsResponse>("GET", "/v1/transactions", {
      query: params as Record<string, unknown>,
    });
  }

  /**
   * Retrieve a single transaction by hash.
   */
  async getTransaction(
    txHash: string
  ): Promise<import("./types.js").Transaction> {
    return this.#request("GET", `/v1/transactions/${encodeURIComponent(txHash)}`);
  }

  // ─── Ledgers ───────────────────────────────────────────────────────────────

  /**
   * Retrieve a paginated list of ledgers.
   */
  async getLedgers(params: GetLedgersParams = {}): Promise<GetLedgersResponse> {
    return this.#request<GetLedgersResponse>("GET", "/v1/ledgers", {
      query: params as Record<string, unknown>,
    });
  }

  /**
   * Retrieve a single ledger by sequence number.
   */
  async getLedger(sequence: number): Promise<import("./types.js").Ledger> {
    return this.#request("GET", `/v1/ledgers/${sequence}`);
  }

  // ─── Accounts ──────────────────────────────────────────────────────────────

  /**
   * Retrieve account details including balances and contract interaction count.
   */
  async getAccount(params: GetAccountParams): Promise<Account> {
    const { accountId } = params;
    return this.#request<Account>(
      "GET",
      `/v1/accounts/${encodeURIComponent(accountId)}`
    );
  }

  // ─── Webhooks ──────────────────────────────────────────────────────────────

  /**
   * Record multiple events in a single transaction (SC-29).
   * Maximum 25 events per batch.
   *
   * @example
   * const result = await client.recordEventsBatch({
   *   events: [
   *     { contractId: 'CCAAA...', eventType: 'transfer', payloadHash: 'abc...' },
   *     { contractId: 'CCAAA...', eventType: 'swap', payloadHash: 'def...' },
   *   ],
   * });
   * console.log('Total events:', result.totalEvents);
   */
  async recordEventsBatch(
    params: RecordEventsBatchParams
  ): Promise<RecordEventsBatchResponse> {
    return this.#request<RecordEventsBatchResponse>(
      "POST",
      "/v1/record-events-batch",
      { body: params }
    );
  }

  /** Check whether an address is an authorized indexer (SC-15). */
  async isIndexer(indexerAddress: string): Promise<IsIndexerResponse> {
    return this.#request<IsIndexerResponse>("GET", "/api/ingest/indexers/check/", {
      query: { indexer_address: indexerAddress },
    });
  }

  /** Return the current SoroScan contract admin address (SC-15). */
  async getAdmin(): Promise<GetAdminResponse> {
    return this.#request<GetAdminResponse>("GET", "/api/ingest/contract/admin/");
  }

  /**
   * Authorize an indexer address on the SoroScan contract (SC-9).
   *
   * @example
   * const result = await client.addIndexer({
   *   indexerAddress: 'GABC...',
   * });
   */
  async addIndexer(params: AddIndexerParams): Promise<AddIndexerResponse> {
    return this.#request<AddIndexerResponse>(
      "POST",
      "/api/ingest/indexers/add/",
      {
        body: {
          indexer_address: params.indexerAddress,
        },
      }
    );
  }

  /**
   * Get event recording statistics for a specific indexer (SC-13).
   *
   * @example
   * const stats = await client.getIndexerStats('GABC...');
   * console.log('Events recorded:', stats.eventsRecorded);
   */
  async getIndexerStats(indexer: string): Promise<IndexerStats> {
    return this.#request<IndexerStats>("GET", `/v1/indexer-stats/${indexer}`);
  }
  /*
   * Get the contract's current pause/health status (SC-28).
   *
   * @example
   * const status = await client.getContractStatus();
   * console.log('Paused:', status.paused);
   */
  async getContractStatus(): Promise<ContractStatus> {
    return this.#request<ContractStatus>("GET", "/v1/contract-status");
  }

  /**
   * Create a new webhook subscription.
   *
   * @example
   * const webhook = await client.subscribeWebhook({
   *   url: 'https://myapp.com/webhook',
   *   triggers: ['event.created'],
   *   contractId: 'CCAAA...',
   * });
   * console.log('Webhook secret:', webhook.secret);
   */
  async subscribeWebhook(params: SubscribeWebhookParams): Promise<Webhook> {
    return this.#request<Webhook>("POST", "/v1/webhooks", { body: params });
  }

  /**
   * List all webhook subscriptions for the authenticated API key.
   */
  async listWebhooks(): Promise<WebhookListResponse> {
    return this.#request<WebhookListResponse>("GET", "/v1/webhooks");
  }

  /**
   * Retrieve a single webhook by ID.
   */
  async getWebhook(webhookId: string): Promise<Webhook> {
    return this.#request<Webhook>(
      "GET",
      `/v1/webhooks/${encodeURIComponent(webhookId)}`
    );
  }

  /**
   * Update a webhook (URL, triggers, or status).
   */
  async updateWebhook(
    webhookId: string,
    params: UpdateWebhookParams
  ): Promise<Webhook> {
    return this.#request<Webhook>(
      "PATCH",
      `/v1/webhooks/${encodeURIComponent(webhookId)}`,
      { body: params }
    );
  }

  /**
   * Delete (unsubscribe) a webhook.
   */
  async deleteWebhook(webhookId: string): Promise<void> {
    return this.#request<void>(
      "DELETE",
      `/v1/webhooks/${encodeURIComponent(webhookId)}`
    );
  }

  /**
   * Trigger a test delivery for an existing webhook subscription.
   *
   * The backend sends a synthetic test event to the webhook's target URL and
   * returns immediately. The response status string mirrors the Python SDK
   * (`"test_webhook_queued"`).
   *
   * @example
   * const result = await client.testWebhook("wh_001");
   * console.log(result.status); // "test_webhook_queued"
   */
  async testWebhook(webhookId: string): Promise<{ status: string }> {
    return this.#request<{ status: string }>(
      "POST",
      `/api/webhooks/${encodeURIComponent(webhookId)}/test/`
    );
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// Pagination helpers — issue #483 / #1283
// ─────────────────────────────────────────────────────────────────────────────

/**
 * A stateful cursor-based paginator that wraps any SoroScan list method.
 *
 * Provides `hasNextPage()`, `nextPage()`, `previousPage()`, and `goToPage(n)`
 * so callers never have to manage cursors manually.
 *
 * @example
 * const paginator = new Paginator(
 *   (params) => client.getEvents(params),
 *   { contractId: 'CCAAA...', first: 20 }
 * );
 *
 * // Load first page
 * const page1 = await paginator.nextPage();
 *
 * if (paginator.hasNextPage()) {
 *   const page2 = await paginator.nextPage();
 * }
 *
 * // Jump to a specific page (1-indexed)
 * const page5 = await paginator.goToPage(5);
 *
 * // Go back
 * const page4 = await paginator.previousPage();
 */
export class Paginator<T, P extends { first?: number; after?: string; before?: string }> {
  readonly #fetcher: (params: P) => Promise<PaginatedResponse<T>>;
  readonly #baseParams: P;
  readonly #pageSize: number;

  #currentPage: PaginatedResponse<T> | null = null;
  /** Cursor history: index 0 = before page 1, index n = endCursor of page n */
  #cursorHistory: Array<string | null> = [null];
  #currentIndex = 0;

  constructor(
    fetcher: (params: P) => Promise<PaginatedResponse<T>>,
    baseParams: P = {} as P,
    pageSize = 20
  ) {
    this.#fetcher = fetcher;
    this.#baseParams = baseParams;
    this.#pageSize = baseParams.first ?? pageSize;
  }

  // ─── State queries ──────────────────────────────────────────────────────────

  /**
   * Returns `true` if there is a next page available.
   * Always `true` before the first fetch (no data loaded yet).
   */
  hasNextPage(): boolean {
    if (this.#currentPage === null) return true;
    return this.#currentPage.pageInfo.hasNextPage;
  }

  /**
   * Returns `true` if there is a previous page available.
   */
  hasPreviousPage(): boolean {
    return this.#currentIndex > 1;
  }

  /**
   * The 1-indexed number of the page currently loaded, or `0` if no page has
   * been fetched yet.
   */
  get currentPageNumber(): number {
    return this.#currentIndex;
  }

  /**
   * The most recently fetched page, or `null` before the first fetch.
   */
  get currentPage(): PaginatedResponse<T> | null {
    return this.#currentPage;
  }

  // ─── Navigation ─────────────────────────────────────────────────────────────

  /**
   * Fetch the next page and return it.
   * Throws if there is no next page.
   */
  async nextPage(): Promise<PaginatedResponse<T>> {
    if (this.#currentPage !== null && !this.#currentPage.pageInfo.hasNextPage) {
      throw new Error("Paginator: no next page available");
    }

    const afterCursor = this.#cursorHistory[this.#currentIndex] ?? undefined;
    const result = await this.#fetcher({
      ...this.#baseParams,
      first: this.#pageSize,
      after: afterCursor,
    } as P);

    this.#currentIndex += 1;
    // Record the end cursor for this page so we can navigate forward again
    this.#cursorHistory[this.#currentIndex] = result.pageInfo.endCursor;
    this.#currentPage = result;
    return result;
  }

  /**
   * Fetch the previous page and return it.
   * Throws if already on the first page.
   */
  async previousPage(): Promise<PaginatedResponse<T>> {
    if (!this.hasPreviousPage()) {
      throw new Error("Paginator: already on the first page");
    }

    this.#currentIndex -= 1;
    const afterCursor = this.#cursorHistory[this.#currentIndex - 1] ?? undefined;
    const result = await this.#fetcher({
      ...this.#baseParams,
      first: this.#pageSize,
      after: afterCursor,
    } as P);

    this.#currentPage = result;
    return result;
  }

  /**
   * Jump to a specific 1-indexed page number.
   *
   * Pages already visited are reached via the cached cursor history.
   * Pages beyond the current furthest-fetched page are fetched sequentially
   * until the target is reached.
   *
   * @param pageNumber - 1-indexed target page (must be ≥ 1)
   */
  async goToPage(pageNumber: number): Promise<PaginatedResponse<T>> {
    if (pageNumber < 1) {
      throw new Error("Paginator: pageNumber must be ≥ 1");
    }

    if (pageNumber <= this.#currentIndex) {
      // Navigate backwards using cached cursors
      this.#currentIndex = pageNumber;
      const afterCursor =
        this.#cursorHistory[this.#currentIndex - 1] ?? undefined;
      const result = await this.#fetcher({
        ...this.#baseParams,
        first: this.#pageSize,
        after: afterCursor,
      } as P);
      this.#currentPage = result;
      return result;
    }

    // Navigate forward, fetching pages we haven't seen yet
    while (this.#currentIndex < pageNumber) {
      if (this.#currentPage !== null && !this.#currentPage.pageInfo.hasNextPage) {
        throw new Error(
          `Paginator: page ${pageNumber} does not exist (only ${this.#currentIndex} pages available)`
        );
      }
      await this.nextPage();
    }

    return this.#currentPage!;
  }

  /**
   * Reset the paginator back to its initial state.
   * The next call to `nextPage()` will fetch page 1 again.
   */
  reset(): void {
    this.#currentPage = null;
    this.#cursorHistory = [null];
    this.#currentIndex = 0;
  }
}
