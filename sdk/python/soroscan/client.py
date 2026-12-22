"""SoroScan API client implementations."""

import asyncio
import random
import time
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urljoin

import httpx
from pydantic import TypeAdapter

from soroscan.exceptions import (
    SoroScanAPIError,
    SoroScanAuthenticationError,
    SoroScanAuthorizationError,
    SoroScanConnectionError,
    SoroScanNotFoundError,
    SoroScanRateLimitError,
    SoroScanServerError,
    SoroScanTimeoutError,
    SoroScanValidationError,
)
from soroscan.models import (
    MAX_RECENT_EVENTS_LIMIT,
    AddIndexerRequest,
    AddIndexerResponse,
    ContractEvent,
    ContractHealth,
    ContractStats,
    ContractStatus,
    EventEntry,
    GetAdminResponse,
    GetEventsByContractsRequest,
    GetEventsByContractsResponse,
    IndexerStats,
    IsIndexerResponse,
    PaginatedResponse,
    RecordEventRequest,
    RecordEventResponse,
    RecordEventsBatchRequest,
    RecordEventsBatchResponse,
    StructuredEventRequest,
    TaggedEventRequest,
    TaggedEventResponse,
    TrackedContract,
    WebhookSubscription,
)

if TYPE_CHECKING:
    from soroscan.builder import (
        AsyncContractQueryBuilder,
        AsyncEventQueryBuilder,
        AsyncWebhookQueryBuilder,
        ContractQueryBuilder,
        EventQueryBuilder,
        WebhookQueryBuilder,
    )


class _RetryingSyncClient(httpx.Client):
    """HTTPX client that retries transient connection and gateway failures."""

    def __init__(self, *, max_retries: int, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._max_retries = max_retries

    def request(self, method: str, url: str | httpx.URL, **kwargs: Any) -> httpx.Response:
        for attempt in range(self._max_retries + 1):
            try:
                response = super().request(method, url, **kwargs)
            except (httpx.NetworkError, httpx.ConnectTimeout):
                if attempt >= self._max_retries:
                    raise
            else:
                if response.status_code not in {502, 503, 504} or attempt >= self._max_retries:
                    return response
                response.close()

            delay_ceiling = min(10.0, 0.25 * 2**attempt)
            delay = random.uniform(0.0, delay_ceiling)
            if delay:
                time.sleep(delay)

        raise RuntimeError("Request retry loop exited unexpectedly")


class _RetryingAsyncClient(httpx.AsyncClient):
    """Async HTTPX client that retries transient connection and gateway failures."""

    def __init__(self, *, max_retries: int, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._max_retries = max_retries

    async def request(
        self, method: str, url: str | httpx.URL, **kwargs: Any
    ) -> httpx.Response:
        for attempt in range(self._max_retries + 1):
            try:
                response = await super().request(method, url, **kwargs)
            except (httpx.NetworkError, httpx.ConnectTimeout):
                if attempt >= self._max_retries:
                    raise
            else:
                if response.status_code not in {502, 503, 504} or attempt >= self._max_retries:
                    return response
                await response.aclose()

            delay_ceiling = min(10.0, 0.25 * 2**attempt)
            delay = random.uniform(0.0, delay_ceiling)
            if delay:
                await asyncio.sleep(delay)

        raise RuntimeError("Request retry loop exited unexpectedly")


class SoroScanClient:
    """
    Synchronous client for the SoroScan API.

    Example:
        >>> client = SoroScanClient(base_url="https://api.soroscan.io", api_key="your-key")
        >>> events = client.get_events(contract_id="CCAAA...", first=50)
    """

    def __init__(
        self,
        base_url: str = "https://api.soroscan.io",
        api_key: str | None = None,
        timeout: float = 30.0,
        max_retries: int = 3,
    ) -> None:
        """
        Initialize the SoroScan client.

        Args:
            base_url: Base URL of the SoroScan API
            api_key: Optional API key for authentication
            timeout: Request timeout in seconds
            max_retries: Maximum retries for connection errors and 502/503/504 responses
        """
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max(0, int(max_retries))
        self._client = _RetryingSyncClient(timeout=timeout, max_retries=self.max_retries)

    def __enter__(self) -> "SoroScanClient":
        """
        Enter context manager.

        Returns:
            SoroScanClient instance
        """
        return self

    def __exit__(self, *args: Any) -> None:
        """
        Exit context manager and close the HTTP client.

        Args:
            *args: Exception information (type, value, traceback)

        Returns:
            None
        """
        self.close()

    def close(self) -> None:
        """
        Close the HTTP client connection.

        Returns:
            None
        """
        self._client.close()

    def events(self) -> "EventQueryBuilder":
        """
        Create a fluent event query builder (issue #481).
        
        Example:
            >>> events = (client.events()
            ...     .filter_by_contract("CCAAA...")
            ...     .filter_by_event_type("transfer")
            ...     .paginate(limit=50, offset=0)
            ...     .execute())
        
        Returns:
            EventQueryBuilder instance for method chaining
        """
        from soroscan.builder import EventQueryBuilder
        return EventQueryBuilder(self)

    def contracts(self) -> "ContractQueryBuilder":
        """
        Create a fluent contract query builder (issue #481).
        
        Example:
            >>> contracts = (client.contracts()
            ...     .filter_by_active(True)
            ...     .search("token")
            ...     .execute())
        
        Returns:
            ContractQueryBuilder instance for method chaining
        """
        from soroscan.builder import ContractQueryBuilder
        return ContractQueryBuilder(self)

    def webhooks(self) -> "WebhookQueryBuilder":
        """
        Create a fluent webhook query builder (issue #1281).

        Example:
            >>> webhooks = (client.webhooks()
            ...     .filter_by_active(True)
            ...     .filter_by_event_type("transfer")
            ...     .paginate(limit=20, offset=0)
            ...     .execute())

        Returns:
            WebhookQueryBuilder instance for method chaining
        """
        from soroscan.builder import WebhookQueryBuilder
        return WebhookQueryBuilder(self)

    def _get_headers(self) -> dict[str, str]:
        """
        Build request headers with authorization if available.

        Returns:
            Dictionary of HTTP headers including Content-Type and optional Authorization
        """
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _handle_response(self, response: httpx.Response) -> dict[str, Any]:
        """
        Handle API response and raise appropriate exceptions based on status code.

        Args:
            response: HTTP response object from httpx

        Returns:
            Parsed JSON response data as dictionary

        Raises:
            SoroScanValidationError: On HTTP 400 Bad Request
            SoroScanAuthError: On HTTP 401 Unauthorized or 403 Forbidden
            SoroScanNotFoundError: On HTTP 404 Not Found
            SoroScanRateLimitError: On HTTP 429 Too Many Requests
            SoroScanAPIError: On other HTTP errors (5xx, etc.)
        """
        if response.status_code == 200 or response.status_code == 201:
            return response.json()  # type: ignore[no-any-return]
        elif response.status_code == 202:
            return response.json()  # type: ignore[no-any-return]

        # Error handling
        try:
            error_data = response.json()
        except Exception:
            error_data = {}

        error_message = error_data.get("detail") or error_data.get("error") or response.text
        error_code = error_data.get("code") or "unknown_error"

        if response.status_code == 400:
            raise SoroScanValidationError(
                error_message,
                response.status_code,
                error_code,
                error_data,
                field=error_data.get("field"),
                value=error_data.get("value"),
                errors=error_data.get("errors"),
            )
        elif response.status_code == 401:
            raise SoroScanAuthenticationError(
                error_message, response.status_code, error_code, error_data
            )
        elif response.status_code == 403:
            raise SoroScanAuthorizationError(
                error_message, response.status_code, error_code, error_data
            )
        elif response.status_code == 404:
            raise SoroScanNotFoundError(
                error_message,
                response.status_code,
                error_code,
                error_data,
                resource_type=error_data.get("resource_type"),
                resource_id=error_data.get("resource_id"),
            )
        elif response.status_code == 429:
            raise SoroScanRateLimitError(
                error_message,
                response.status_code,
                error_code,
                error_data,
                retry_after=error_data.get("retry_after"),
                limit=error_data.get("limit"),
                remaining=error_data.get("remaining"),
            )
        elif response.status_code >= 500:
            raise SoroScanServerError(error_message, response.status_code, error_code, error_data)
        else:
            raise SoroScanAPIError(error_message, response.status_code, error_code, error_data)

    def _safe_request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """Execute an httpx request, converting network exceptions to typed SDK errors."""
        try:
            return self._client.request(method, url, **kwargs)
        except httpx.TimeoutException as exc:
            raise SoroScanTimeoutError(
                f"Request timed out after {self.timeout}s: {exc}",
                url=url,
                timeout=self.timeout,
            ) from exc
        except httpx.ConnectError as exc:
            raise SoroScanConnectionError(f"Could not connect to {url}: {exc}", url=url) from exc
        except httpx.NetworkError as exc:
            raise SoroScanConnectionError(f"Network error reaching {url}: {exc}", url=url) from exc

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        """
        Execute an HTTP request via _safe_request and handle the response.

        Args:
            method: HTTP method (GET, POST, PATCH, DELETE, etc.)
            path: API path (e.g., "/api/ingest/contracts/")
            **kwargs: Additional arguments passed to _safe_request

        Returns:
            Parsed JSON response data

        Raises:
            SoroScanConnectionError: On connection/timeout errors
            SoroScanTimeoutError: On request timeout
            SoroScanAPIError / SoroScanValidationError / etc.: On HTTP errors
        """
        url = urljoin(self.base_url, path)
        response = self._safe_request(method, url, **kwargs)
        return self._handle_response(response)

    def get_contracts(
        self,
        is_active: bool | None = None,
        search: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> PaginatedResponse[TrackedContract]:
        """
        List tracked contracts.

        Args:
            is_active: Filter by active status
            search: Search by name or contract_id
            page: Page number (1-indexed)
            page_size: Number of results per page

        Returns:
            Paginated list of tracked contracts
        """
        params: dict[str, Any] = {"page": page, "page_size": page_size}
        if is_active is not None:
            params["is_active"] = is_active
        if search:
            params["search"] = search

        url = urljoin(self.base_url, "/api/ingest/contracts/")
        response = self._safe_request("GET", url, headers=self._get_headers(), params=params)
        data = self._handle_response(response)

        adapter = TypeAdapter(PaginatedResponse[TrackedContract])
        return adapter.validate_python(data)

    def get_contract(self, contract_id: str) -> TrackedContract:
        """
        Get a specific contract by ID.

        Args:
            contract_id: Contract database ID or contract address

        Returns:
            Contract details
        """
        url = urljoin(self.base_url, f"/api/ingest/contracts/{contract_id}/")
        response = self._safe_request("GET", url, headers=self._get_headers())
        data = self._handle_response(response)
        return TrackedContract.model_validate(data)

    def create_contract(
        self,
        contract_id: str,
        name: str,
        description: str = "",
        abi_schema: dict[str, Any] | None = None,
    ) -> TrackedContract:
        """
        Register a new contract for indexing.

        Args:
            contract_id: Stellar contract address (C...)
            name: Human-readable name
            description: Optional description
            abi_schema: Optional ABI/schema for decoding

        Returns:
            Created contract
        """
        url = urljoin(self.base_url, "/api/ingest/contracts/")
        payload: dict[str, Any] = {
            "contract_id": contract_id,
            "name": name,
            "description": description,
        }
        if abi_schema:
            payload["abi_schema"] = abi_schema

        response = self._safe_request("POST", url, headers=self._get_headers(), json=payload)
        data = self._handle_response(response)
        return TrackedContract.model_validate(data)

    def update_contract(
        self,
        contract_id: str,
        name: str | None = None,
        description: str | None = None,
        is_active: bool | None = None,
    ) -> TrackedContract:
        """
        Update a tracked contract.

        Args:
            contract_id: Contract database ID
            name: New name
            description: New description
            is_active: Active status

        Returns:
            Updated contract
        """
        url = urljoin(self.base_url, f"/api/ingest/contracts/{contract_id}/")
        payload: dict[str, Any] = {}
        if name is not None:
            payload["name"] = name
        if description is not None:
            payload["description"] = description
        if is_active is not None:
            payload["is_active"] = is_active

        response = self._safe_request("PATCH", url, headers=self._get_headers(), json=payload)
        data = self._handle_response(response)
        return TrackedContract.model_validate(data)

    def delete_contract(self, contract_id: str) -> None:
        """
        Delete a tracked contract.

        Args:
            contract_id: Contract database ID
        """
        url = urljoin(self.base_url, f"/api/ingest/contracts/{contract_id}/")
        response = self._safe_request("DELETE", url, headers=self._get_headers())
        if response.status_code != 204:
            self._handle_response(response)

    def get_contract_stats(self, contract_id: str) -> ContractStats:
        """
        Get aggregate statistics for a contract.

        Args:
            contract_id: Contract database ID

        Returns:
            Contract statistics
        """
        url = urljoin(self.base_url, f"/api/ingest/contracts/{contract_id}/stats/")
        response = self._safe_request("GET", url, headers=self._get_headers())
        data = self._handle_response(response)
        return ContractStats.model_validate(data)

    def get_contract_events(
        self,
        contract_id: str,
        limit: int = 100,
    ) -> list[ContractEvent]:
        """
        Get recent events for a specific contract (SC-16).

        Args:
            contract_id: Contract address (C...)
            limit: Maximum number of events to return (default 100)

        Returns:
            List of contract events ordered by recency
        """
        params: dict[str, Any] = {"limit": limit}
        url = urljoin(self.base_url, f"/api/ingest/contracts/{contract_id}/events/")
        response = self._safe_request("GET", url, headers=self._get_headers(), params=params)
        data = self._handle_response(response)
        return [ContractEvent.model_validate(item) for item in data]

    def get_contract_health(self, contract_id: str) -> ContractHealth:
        """
        Get health status for a tracked contract (SC-16).

        Args:
            contract_id: Contract address (C...)

        Returns:
            Contract health status including error counts and last event time
        """
        url = urljoin(self.base_url, f"/api/ingest/contracts/{contract_id}/health/")
        response = self._safe_request("GET", url, headers=self._get_headers())
        data = self._handle_response(response)
        return ContractHealth.model_validate(data)

    def get_contract_recent_events(
        self,
        contract_id: str,
        limit: int = 10,
    ) -> list[ContractEvent]:
        """
        Get the most recent events for a specific contract, newest first (SC-30).

        Args:
            contract_id: Contract address (C...)
            limit: Maximum number of events to return (1-20, default 10)

        Returns:
            List of the most recent events, ordered newest first

        Raises:
            ValueError: If limit is not between 1 and MAX_RECENT_EVENTS_LIMIT
        """
        if not 1 <= limit <= MAX_RECENT_EVENTS_LIMIT:
            raise ValueError(f"limit must be between 1 and {MAX_RECENT_EVENTS_LIMIT}")

        url = urljoin(self.base_url, f"/api/ingest/contracts/{contract_id}/recent-events/")
        response = self._safe_request("GET", url, headers=self._get_headers(), params={"limit": limit})
        data = self._handle_response(response)
        return [ContractEvent.model_validate(item) for item in data]

    def get_events(
        self,
        contract_id: str | None = None,
        event_type: str | None = None,
        ledger: int | None = None,
        ledger_min: int | None = None,
        ledger_max: int | None = None,
        validation_status: Literal["passed", "failed"] | None = None,
        ordering: str = "-timestamp",
        page: int = 1,
        page_size: int = 50,
    ) -> PaginatedResponse[ContractEvent]:
        """
        Query indexed events with flexible filtering.

        Args:
            contract_id: Filter by contract address
            event_type: Filter by event type
            ledger: Filter by specific ledger
            ledger_min: Filter events from this ledger onwards
            ledger_max: Filter events up to this ledger
            validation_status: Filter by validation status
            ordering: Sort order (prefix with - for descending)
            page: Page number (1-indexed)
            page_size: Number of results per page

        Returns:
            Paginated list of events
        """
        params: dict[str, Any] = {
            "page": page,
            "page_size": page_size,
            "ordering": ordering,
        }
        if contract_id:
            params["contract__contract_id"] = contract_id
        if event_type:
            params["event_type"] = event_type
        if ledger is not None:
            params["ledger"] = ledger
        if ledger_min is not None:
            params["ledger__gte"] = ledger_min
        if ledger_max is not None:
            params["ledger__lte"] = ledger_max
        if validation_status:
            params["validation_status"] = validation_status

        url = urljoin(self.base_url, "/api/ingest/events/")
        response = self._safe_request("GET", url, headers=self._get_headers(), params=params)
        data = self._handle_response(response)

        adapter = TypeAdapter(PaginatedResponse[ContractEvent])
        return adapter.validate_python(data)

    def get_event(self, event_id: int) -> ContractEvent:
        """
        Get a specific event by ID.

        Args:
            event_id: Event database ID

        Returns:
            Event details
        """
        url = urljoin(self.base_url, f"/api/ingest/events/{event_id}/")
        response = self._safe_request("GET", url, headers=self._get_headers())
        data = self._handle_response(response)
        return ContractEvent.model_validate(data)

    def get_events_by_contracts(
        self,
        contract_ids: list[str],
        event_type: str | None = None,
        ledger_min: int | None = None,
        ledger_max: int | None = None,
        ordering: str = "-timestamp",
        page: int = 1,
        page_size: int = 50,
    ) -> GetEventsByContractsResponse:
        """Query indexed events across up to ten contracts (SC-23)."""
        request = GetEventsByContractsRequest(
            contract_ids=contract_ids, event_type=event_type, ledger_min=ledger_min,
            ledger_max=ledger_max, ordering=ordering, page=page, page_size=page_size,
        )
        response = self._safe_request("POST", 
            urljoin(self.base_url, "/api/ingest/events/by-contracts/"),
            headers=self._get_headers(), json=request.model_dump(exclude_none=True),
        )
        return GetEventsByContractsResponse.model_validate(self._handle_response(response))

    def record_event(
        self,
        contract_id: str,
        event_type: str,
        payload_hash: str,
    ) -> RecordEventResponse:
        """
        Record a new event by submitting to the SoroScan contract.

        Args:
            contract_id: Target contract address
            event_type: Event type name
            payload_hash: SHA-256 hash of payload (hex)

        Returns:
            Submission result
        """
        url = urljoin(self.base_url, "/api/ingest/record/")
        request = RecordEventRequest(
            contract_id=contract_id,
            event_type=event_type,
            payload_hash=payload_hash,
        )
        response = self._safe_request("POST", url, headers=self._get_headers(), json=request.model_dump())
        return RecordEventResponse.model_validate(self._handle_response(response))

    def record_structured_event(
        self,
        contract_id: str,
        event_type: str,
        payload_hash: str,
        schema_version: int,
        correlation_id: str,
    ) -> RecordEventResponse:
        """Submit an idempotent SC-38 structured event."""
        request = StructuredEventRequest(
            contract_id=contract_id,
            event_type=event_type,
            payload_hash=payload_hash,
            schema_version=schema_version,
            correlation_id=correlation_id,
        )
        response = self._safe_request("POST", 
            urljoin(self.base_url, "/api/ingest/record/structured/"),
            headers=self._get_headers(),
            json=request.model_dump(),
        )
        return RecordEventResponse.model_validate(self._handle_response(response))

    def record_tagged_event(
        self,
        contract_id: str,
        event_type: str,
        payload_hash: str,
        tags: list[str] | None = None,
    ) -> "TaggedEventResponse":
        """Submit an SC-24 tagged event.

        Tags are short producer-defined classification strings that allow
        off-chain indexers to filter events without decoding the full payload.
        At most 4 tags may be supplied per event.

        Args:
            contract_id: Target contract address
            event_type: Event type name
            payload_hash: SHA-256 hash of payload (hex)
            tags: Up to 4 classification tag strings (default: empty list)

        Returns:
            TaggedEventResponse with submission status and echoed tags
        """
        request = TaggedEventRequest(
            contract_id=contract_id,
            event_type=event_type,
            payload_hash=payload_hash,
            tags=tags or [],
        )
        response = self._safe_request("POST", 
            urljoin(self.base_url, "/api/ingest/record/tagged/"),
            headers=self._get_headers(),
            json=request.model_dump(),
        )
        return TaggedEventResponse.model_validate(self._handle_response(response))

    def add_indexer(self, indexer_address: str) -> AddIndexerResponse:
        """
        Authorize an indexer address on the SoroScan contract (SC-9).

        Args:
            indexer_address: Stellar address of the indexer to authorize

        Returns:
            Submission result with transaction hash
        """
        url = urljoin(self.base_url, "/api/ingest/indexers/add/")
        request = AddIndexerRequest(indexer_address=indexer_address)
        response = self._safe_request("POST", 
            url, headers=self._get_headers(), json=request.model_dump()
        )
        data = self._handle_response(response)
        return AddIndexerResponse.model_validate(data)
    def is_indexer(self, indexer_address: str) -> IsIndexerResponse:
        """Check whether an address is an authorized indexer (SC-15)."""
        url = urljoin(self.base_url, "/api/ingest/indexers/check/")
        response = self._safe_request("GET", 
            url,
            headers=self._get_headers(),
            params={"indexer_address": indexer_address},
        )
        data = self._handle_response(response)
        return IsIndexerResponse.model_validate(data)

    def get_admin(self) -> GetAdminResponse:
        """Return the current SoroScan contract admin address (SC-15)."""
        url = urljoin(self.base_url, "/api/ingest/contract/admin/")
        response = self._safe_request("GET", url, headers=self._get_headers())
        data = self._handle_response(response)
        return GetAdminResponse.model_validate(data)

    def record_events_batch(
        self,
        events: list[EventEntry],
    ) -> RecordEventsBatchResponse:
        """
        Record multiple events in a single transaction (SC-29).
        Maximum 25 events per batch.

        Args:
            events: List of EventEntry objects (1–25 entries)

        Returns:
            Batch submission result including new total event count
        """
        url = urljoin(self.base_url, "/api/record-events-batch/")
        request = RecordEventsBatchRequest(events=events)
        response = self._safe_request("POST", 
            url, headers=self._get_headers(), json=request.model_dump()
        )
        data = self._handle_response(response)
        return RecordEventsBatchResponse.model_validate(data)

    def get_indexer_stats(self, indexer: str) -> IndexerStats:
        """
        Get event recording statistics for a specific indexer (SC-13).

        Args:
            indexer: The indexer's Stellar address

        Returns:
            IndexerStats with the indexer's address and total events recorded
        """
        url = urljoin(self.base_url, f"/api/indexer-stats/{indexer}/")
        response = self._safe_request("GET", url, headers=self._get_headers())
        data = self._handle_response(response)
        return IndexerStats.model_validate(data)
    def get_contract_status(self) -> ContractStatus:
        """
        Get the contract's current pause/health status (SC-28).

        Returns:
            ContractStatus with paused flag, admin address, and total event count
        """
        url = urljoin(self.base_url, "/api/contract-status/")
        response = self._safe_request("GET", url, headers=self._get_headers())
        data = self._handle_response(response)
        return ContractStatus.model_validate(data)

    def get_webhooks(
        self,
        page: int = 1,
        page_size: int = 50,
    ) -> PaginatedResponse[WebhookSubscription]:
        """
        List webhook subscriptions.

        Args:
            page: Page number (1-indexed)
            page_size: Number of results per page

        Returns:
            Paginated list of webhooks
        """
        params: dict[str, Any] = {"page": page, "page_size": page_size}
        url = urljoin(self.base_url, "/api/ingest/webhooks/")
        response = self._safe_request("GET", url, headers=self._get_headers(), params=params)
        data = self._handle_response(response)

        adapter = TypeAdapter(PaginatedResponse[WebhookSubscription])
        return adapter.validate_python(data)

    def get_webhook(self, webhook_id: int) -> WebhookSubscription:
        """
        Get a specific webhook by ID.

        Args:
            webhook_id: Webhook database ID

        Returns:
            Webhook details
        """
        url = urljoin(self.base_url, f"/api/ingest/webhooks/{webhook_id}/")
        response = self._safe_request("GET", url, headers=self._get_headers())
        data = self._handle_response(response)
        return WebhookSubscription.model_validate(data)

    def create_webhook(
        self,
        contract_id: int,
        target_url: str,
        event_type: str = "",
    ) -> WebhookSubscription:
        """
        Create a new webhook subscription.

        Args:
            contract_id: Contract database ID to monitor
            target_url: URL to POST event data to
            event_type: Event type filter (empty = all events)

        Returns:
            Created webhook
        """
        url = urljoin(self.base_url, "/api/ingest/webhooks/")
        payload = {
            "contract": contract_id,
            "target_url": target_url,
            "event_type": event_type,
        }
        response = self._safe_request("POST", url, headers=self._get_headers(), json=payload)
        data = self._handle_response(response)
        return WebhookSubscription.model_validate(data)

    def update_webhook(
        self,
        webhook_id: int,
        target_url: str | None = None,
        event_type: str | None = None,
        is_active: bool | None = None,
    ) -> WebhookSubscription:
        """
        Update a webhook subscription.

        Args:
            webhook_id: Webhook database ID
            target_url: New target URL
            event_type: New event type filter
            is_active: Active status

        Returns:
            Updated webhook
        """
        url = urljoin(self.base_url, f"/api/ingest/webhooks/{webhook_id}/")
        payload: dict[str, Any] = {}
        if target_url is not None:
            payload["target_url"] = target_url
        if event_type is not None:
            payload["event_type"] = event_type
        if is_active is not None:
            payload["is_active"] = is_active

        response = self._safe_request("PATCH", url, headers=self._get_headers(), json=payload)
        data = self._handle_response(response)
        return WebhookSubscription.model_validate(data)

    def delete_webhook(self, webhook_id: int) -> None:
        """
        Delete a webhook subscription.

        Args:
            webhook_id: Webhook database ID
        """
        url = urljoin(self.base_url, f"/api/ingest/webhooks/{webhook_id}/")
        response = self._safe_request("DELETE", url, headers=self._get_headers())
        if response.status_code != 204:
            self._handle_response(response)

    def test_webhook(self, webhook_id: int) -> dict[str, Any]:
        """
        Send a test webhook.

        Args:
            webhook_id: Webhook database ID

        Returns:
            Test result
        """
        url = urljoin(self.base_url, f"/api/ingest/webhooks/{webhook_id}/test/")
        response = self._safe_request("POST", url, headers=self._get_headers())
        return self._handle_response(response)


class AsyncSoroScanClient:
    """
    Asynchronous client for the SoroScan API.

    Example:
        >>> async with AsyncSoroScanClient(base_url="https://api.soroscan.io") as client:
        ...     events = await client.get_events(contract_id="CCAAA...", first=50)
    """

    def __init__(
        self,
        base_url: str = "https://api.soroscan.io",
        api_key: str | None = None,
        timeout: float = 30.0,
        max_retries: int = 3,
    ) -> None:
        """
        Initialize the async SoroScan client.

        Args:
            base_url: Base URL of the SoroScan API
            api_key: Optional API key for authentication
            timeout: Request timeout in seconds
            max_retries: Maximum retries for connection errors and 502/503/504 responses
        """
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max(0, int(max_retries))
        self._client = _RetryingAsyncClient(timeout=timeout, max_retries=self.max_retries)

    async def __aenter__(self) -> "AsyncSoroScanClient":
        """
        Enter async context manager.

        Returns:
            AsyncSoroScanClient instance
        """
        return self

    async def __aexit__(self, *args: Any) -> None:
        """
        Exit async context manager and close the HTTP client.

        Args:
            *args: Exception information (type, value, traceback)

        Returns:
            None
        """
        await self.close()

    async def close(self) -> None:
        """
        Close the async HTTP client connection.

        Returns:
            None
        """
        await self._client.aclose()

    def events(self) -> "AsyncEventQueryBuilder":
        """
        Create a fluent async event query builder (issue #481).
        
        Example:
            >>> events = await (client.events()
            ...     .filter_by_contract("CCAAA...")
            ...     .filter_by_event_type("transfer")
            ...     .execute())
        
        Returns:
            AsyncEventQueryBuilder instance for method chaining
        """
        from soroscan.builder import AsyncEventQueryBuilder
        return AsyncEventQueryBuilder(self)

    def contracts(self) -> "AsyncContractQueryBuilder":
        """
        Create a fluent async contract query builder (issue #481).
        
        Example:
            >>> contracts = await (client.contracts()
            ...     .filter_by_active(True)
            ...     .execute())
        
        Returns:
            AsyncContractQueryBuilder instance for method chaining
        """
        from soroscan.builder import AsyncContractQueryBuilder
        return AsyncContractQueryBuilder(self)

    def webhooks(self) -> "AsyncWebhookQueryBuilder":
        """
        Create a fluent async webhook query builder (issue #1281).

        Example:
            >>> webhooks = await (client.webhooks()
            ...     .filter_by_active(True)
            ...     .execute())

        Returns:
            AsyncWebhookQueryBuilder instance for method chaining
        """
        from soroscan.builder import AsyncWebhookQueryBuilder
        return AsyncWebhookQueryBuilder(self)

    def _get_headers(self) -> dict[str, str]:
        """
        Build request headers with authorization if available.

        Returns:
            Dictionary of HTTP headers including Content-Type and optional Authorization
        """
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _handle_response(self, response: httpx.Response) -> dict[str, Any]:
        """
        Handle API response and raise appropriate exceptions based on status code.

        Args:
            response: HTTP response object from httpx

        Returns:
            Parsed JSON response data as dictionary

        Raises:
            SoroScanValidationError: On HTTP 400 Bad Request
            SoroScanAuthError: On HTTP 401 Unauthorized or 403 Forbidden
            SoroScanNotFoundError: On HTTP 404 Not Found
            SoroScanRateLimitError: On HTTP 429 Too Many Requests
            SoroScanAPIError: On other HTTP errors (5xx, etc.)
        """
        if response.status_code == 200 or response.status_code == 201:
            return response.json()  # type: ignore[no-any-return]
        elif response.status_code == 202:
            return response.json()  # type: ignore[no-any-return]

        try:
            error_data = response.json()
        except Exception:
            error_data = {}

        error_message = error_data.get("detail") or error_data.get("error") or response.text
        error_code = error_data.get("code") or "unknown_error"

        if response.status_code == 400:
            raise SoroScanValidationError(
                error_message,
                response.status_code,
                error_code,
                error_data,
                field=error_data.get("field"),
                value=error_data.get("value"),
                errors=error_data.get("errors"),
            )
        elif response.status_code == 401:
            raise SoroScanAuthenticationError(
                error_message, response.status_code, error_code, error_data
            )
        elif response.status_code == 403:
            raise SoroScanAuthorizationError(
                error_message, response.status_code, error_code, error_data
            )
        elif response.status_code == 404:
            raise SoroScanNotFoundError(
                error_message,
                response.status_code,
                error_code,
                error_data,
                resource_type=error_data.get("resource_type"),
                resource_id=error_data.get("resource_id"),
            )
        elif response.status_code == 429:
            raise SoroScanRateLimitError(
                error_message,
                response.status_code,
                error_code,
                error_data,
                retry_after=error_data.get("retry_after"),
                limit=error_data.get("limit"),
                remaining=error_data.get("remaining"),
            )
        elif response.status_code >= 500:
            raise SoroScanServerError(error_message, response.status_code, error_code, error_data)
        else:
            raise SoroScanAPIError(error_message, response.status_code, error_code, error_data)

    async def _safe_request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """Execute an async httpx request, converting network exceptions to typed SDK errors."""
        try:
            return await self._client.request(method, url, **kwargs)
        except httpx.TimeoutException as exc:
            raise SoroScanTimeoutError(
                f"Request timed out after {self.timeout}s: {exc}",
                url=url,
                timeout=self.timeout,
            ) from exc
        except httpx.ConnectError as exc:
            raise SoroScanConnectionError(f"Could not connect to {url}: {exc}", url=url) from exc
        except httpx.NetworkError as exc:
            raise SoroScanConnectionError(f"Network error reaching {url}: {exc}", url=url) from exc


    async def get_contracts(
        self,
        is_active: bool | None = None,
        search: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> PaginatedResponse[TrackedContract]:
        """
        List tracked contracts.

        Args:
            is_active: Filter by active status
            search: Search by name or contract_id
            page: Page number (1-indexed)
            page_size: Number of results per page

        Returns:
            Paginated list of tracked contracts
        """
        params: dict[str, Any] = {"page": page, "page_size": page_size}
        if is_active is not None:
            params["is_active"] = is_active
        if search:
            params["search"] = search

        url = urljoin(self.base_url, "/api/ingest/contracts/")
        response = await self._safe_request("GET", url, headers=self._get_headers(), params=params)
        data = self._handle_response(response)

        adapter = TypeAdapter(PaginatedResponse[TrackedContract])
        return adapter.validate_python(data)

    async def get_contract(self, contract_id: str) -> TrackedContract:
        """
        Get a specific contract by ID.

        Args:
            contract_id: Contract database ID or contract address

        Returns:
            Contract details
        """
        url = urljoin(self.base_url, f"/api/ingest/contracts/{contract_id}/")
        response = await self._safe_request("GET", url, headers=self._get_headers())
        data = self._handle_response(response)
        return TrackedContract.model_validate(data)

    async def create_contract(
        self,
        contract_id: str,
        name: str,
        description: str = "",
        abi_schema: dict[str, Any] | None = None,
    ) -> TrackedContract:
        """
        Register a new contract for indexing.

        Args:
            contract_id: Stellar contract address (C...)
            name: Human-readable name
            description: Optional description
            abi_schema: Optional ABI/schema for decoding

        Returns:
            Created contract
        """
        url = urljoin(self.base_url, "/api/ingest/contracts/")
        payload: dict[str, Any] = {
            "contract_id": contract_id,
            "name": name,
            "description": description,
        }
        if abi_schema:
            payload["abi_schema"] = abi_schema

        response = await self._safe_request("POST", url, headers=self._get_headers(), json=payload)
        data = self._handle_response(response)
        return TrackedContract.model_validate(data)

    async def update_contract(
        self,
        contract_id: str,
        name: str | None = None,
        description: str | None = None,
        is_active: bool | None = None,
    ) -> TrackedContract:
        """
        Update a tracked contract.

        Args:
            contract_id: Contract database ID
            name: New name
            description: New description
            is_active: Active status

        Returns:
            Updated contract
        """
        url = urljoin(self.base_url, f"/api/ingest/contracts/{contract_id}/")
        payload: dict[str, Any] = {}
        if name is not None:
            payload["name"] = name
        if description is not None:
            payload["description"] = description
        if is_active is not None:
            payload["is_active"] = is_active

        response = await self._safe_request("PATCH", url, headers=self._get_headers(), json=payload)
        data = self._handle_response(response)
        return TrackedContract.model_validate(data)

    async def delete_contract(self, contract_id: str) -> None:
        """
        Delete a tracked contract.

        Args:
            contract_id: Contract database ID
        """
        url = urljoin(self.base_url, f"/api/ingest/contracts/{contract_id}/")
        response = await self._safe_request("DELETE", url, headers=self._get_headers())
        if response.status_code != 204:
            self._handle_response(response)

    async def get_contract_stats(self, contract_id: str) -> ContractStats:
        """
        Get aggregate statistics for a contract.

        Args:
            contract_id: Contract database ID

        Returns:
            Contract statistics
        """
        url = urljoin(self.base_url, f"/api/ingest/contracts/{contract_id}/stats/")
        response = await self._safe_request("GET", url, headers=self._get_headers())
        data = self._handle_response(response)
        return ContractStats.model_validate(data)

    async def get_contract_events(
        self,
        contract_id: str,
        limit: int = 100,
    ) -> list[ContractEvent]:
        """
        Get recent events for a specific contract (SC-16).

        Args:
            contract_id: Contract address (C...)
            limit: Maximum number of events to return (default 100)

        Returns:
            List of contract events ordered by recency
        """
        params: dict[str, Any] = {"limit": limit}
        url = urljoin(self.base_url, f"/api/ingest/contracts/{contract_id}/events/")
        response = await self._safe_request("GET", url, headers=self._get_headers(), params=params)
        data = self._handle_response(response)
        return [ContractEvent.model_validate(item) for item in data]

    async def get_contract_health(self, contract_id: str) -> ContractHealth:
        """
        Get health status for a tracked contract (SC-16).

        Args:
            contract_id: Contract address (C...)

        Returns:
            Contract health status including error counts and last event time
        """
        url = urljoin(self.base_url, f"/api/ingest/contracts/{contract_id}/health/")
        response = await self._safe_request("GET", url, headers=self._get_headers())
        data = self._handle_response(response)
        return ContractHealth.model_validate(data)

    async def get_contract_recent_events(
        self,
        contract_id: str,
        limit: int = 10,
    ) -> list[ContractEvent]:
        """
        Get the most recent events for a specific contract, newest first (SC-30).

        Args:
            contract_id: Contract address (C...)
            limit: Maximum number of events to return (1-20, default 10)

        Returns:
            List of the most recent events, ordered newest first

        Raises:
            ValueError: If limit is not between 1 and MAX_RECENT_EVENTS_LIMIT
        """
        if not 1 <= limit <= MAX_RECENT_EVENTS_LIMIT:
            raise ValueError(f"limit must be between 1 and {MAX_RECENT_EVENTS_LIMIT}")

        url = urljoin(self.base_url, f"/api/ingest/contracts/{contract_id}/recent-events/")
        response = await self._safe_request("GET", 
            url, headers=self._get_headers(), params={"limit": limit}
        )
        data = self._handle_response(response)
        return [ContractEvent.model_validate(item) for item in data]

    async def get_events(
        self,
        contract_id: str | None = None,
        event_type: str | None = None,
        ledger: int | None = None,
        ledger_min: int | None = None,
        ledger_max: int | None = None,
        validation_status: Literal["passed", "failed"] | None = None,
        ordering: str = "-timestamp",
        page: int = 1,
        page_size: int = 50,
    ) -> PaginatedResponse[ContractEvent]:
        """
        Query indexed events with flexible filtering.

        Args:
            contract_id: Filter by contract address
            event_type: Filter by event type
            ledger: Filter by specific ledger
            ledger_min: Filter events from this ledger onwards
            ledger_max: Filter events up to this ledger
            validation_status: Filter by validation status
            ordering: Sort order (prefix with - for descending)
            page: Page number (1-indexed)
            page_size: Number of results per page

        Returns:
            Paginated list of events
        """
        params: dict[str, Any] = {
            "page": page,
            "page_size": page_size,
            "ordering": ordering,
        }
        if contract_id:
            params["contract__contract_id"] = contract_id
        if event_type:
            params["event_type"] = event_type
        if ledger is not None:
            params["ledger"] = ledger
        if ledger_min is not None:
            params["ledger__gte"] = ledger_min
        if ledger_max is not None:
            params["ledger__lte"] = ledger_max
        if validation_status:
            params["validation_status"] = validation_status

        url = urljoin(self.base_url, "/api/ingest/events/")
        response = await self._safe_request("GET", url, headers=self._get_headers(), params=params)
        data = self._handle_response(response)

        adapter = TypeAdapter(PaginatedResponse[ContractEvent])
        return adapter.validate_python(data)

    async def get_event(self, event_id: int) -> ContractEvent:
        """
        Get a specific event by ID.

        Args:
            event_id: Event database ID

        Returns:
            Event details
        """
        url = urljoin(self.base_url, f"/api/ingest/events/{event_id}/")
        response = await self._safe_request("GET", url, headers=self._get_headers())
        data = self._handle_response(response)
        return ContractEvent.model_validate(data)

    async def get_events_by_contracts(
        self,
        contract_ids: list[str],
        event_type: str | None = None,
        ledger_min: int | None = None,
        ledger_max: int | None = None,
        ordering: str = "-timestamp",
        page: int = 1,
        page_size: int = 50,
    ) -> GetEventsByContractsResponse:
        """Query indexed events across up to ten contracts asynchronously (SC-23)."""
        request = GetEventsByContractsRequest(
            contract_ids=contract_ids, event_type=event_type, ledger_min=ledger_min,
            ledger_max=ledger_max, ordering=ordering, page=page, page_size=page_size,
        )
        response = await self._safe_request("POST", 
            urljoin(self.base_url, "/api/ingest/events/by-contracts/"),
            headers=self._get_headers(), json=request.model_dump(exclude_none=True),
        )
        return GetEventsByContractsResponse.model_validate(self._handle_response(response))

    async def record_event(
        self,
        contract_id: str,
        event_type: str,
        payload_hash: str,
    ) -> RecordEventResponse:
        """
        Record a new event by submitting to the SoroScan contract.

        Args:
            contract_id: Target contract address
            event_type: Event type name
            payload_hash: SHA-256 hash of payload (hex)

        Returns:
            Submission result
        """
        url = urljoin(self.base_url, "/api/ingest/record/")
        request = RecordEventRequest(
            contract_id=contract_id,
            event_type=event_type,
            payload_hash=payload_hash,
        )
        response = await self._safe_request("POST", 
            url, headers=self._get_headers(), json=request.model_dump()
        )
        data = self._handle_response(response)
        return RecordEventResponse.model_validate(data)

    async def record_structured_event(
        self,
        contract_id: str,
        event_type: str,
        payload_hash: str,
        schema_version: int,
        correlation_id: str,
    ) -> RecordEventResponse:
        """Submit an idempotent SC-38 structured event asynchronously."""
        request = StructuredEventRequest(
            contract_id=contract_id,
            event_type=event_type,
            payload_hash=payload_hash,
            schema_version=schema_version,
            correlation_id=correlation_id,
        )
        response = await self._safe_request("POST", 
            urljoin(self.base_url, "/api/ingest/record/structured/"),
            headers=self._get_headers(),
            json=request.model_dump(),
        )
        data = self._handle_response(response)
        return RecordEventResponse.model_validate(data)

    async def record_tagged_event(
        self,
        contract_id: str,
        event_type: str,
        payload_hash: str,
        tags: list[str] | None = None,
    ) -> TaggedEventResponse:
        """Submit an SC-24 tagged event asynchronously.

        Tags are short producer-defined classification strings that allow
        off-chain indexers to filter events without decoding the full payload.
        At most ``MAX_TAGS`` tags may be supplied per event.

        Args:
            contract_id: Target contract address
            event_type: Event type name
            payload_hash: SHA-256 hash of payload (hex)
            tags: Up to 4 classification tag strings (default: empty list)

        Returns:
            TaggedEventResponse with submission status and echoed tags
        """
        request = TaggedEventRequest(
            contract_id=contract_id,
            event_type=event_type,
            payload_hash=payload_hash,
            tags=tags or [],
        )
        response = await self._safe_request("POST", 
            urljoin(self.base_url, "/api/ingest/record/tagged/"),
            headers=self._get_headers(),
            json=request.model_dump(),
        )
        data = self._handle_response(response)
        return TaggedEventResponse.model_validate(data)

    async def add_indexer(self, indexer_address: str) -> AddIndexerResponse:
        """
        Authorize an indexer address on the SoroScan contract (SC-9).

        Args:
            indexer_address: Stellar address of the indexer to authorize

        Returns:
            Submission result with transaction hash
        """
        url = urljoin(self.base_url, "/api/ingest/indexers/add/")
        request = AddIndexerRequest(indexer_address=indexer_address)
        response = await self._safe_request("POST", 
            url, headers=self._get_headers(), json=request.model_dump()
        )
        data = self._handle_response(response)
        return AddIndexerResponse.model_validate(data)
    async def is_indexer(self, indexer_address: str) -> IsIndexerResponse:
        """Check whether an address is an authorized indexer (SC-15)."""
        url = urljoin(self.base_url, "/api/ingest/indexers/check/")
        response = await self._safe_request("GET", 
            url,
            headers=self._get_headers(),
            params={"indexer_address": indexer_address},
        )
        data = self._handle_response(response)
        return IsIndexerResponse.model_validate(data)

    async def get_admin(self) -> GetAdminResponse:
        """Return the current SoroScan contract admin address (SC-15)."""
        url = urljoin(self.base_url, "/api/ingest/contract/admin/")
        response = await self._safe_request("GET", url, headers=self._get_headers())
        data = self._handle_response(response)
        return GetAdminResponse.model_validate(data)

    async def record_events_batch(
        self,
        events: list[EventEntry],
    ) -> RecordEventsBatchResponse:
        """
        Record multiple events in a single transaction (SC-29).
        Maximum 25 events per batch.

        Args:
            events: List of EventEntry objects (1–25 entries)

        Returns:
            Batch submission result including new total event count
        """
        url = urljoin(self.base_url, "/api/record-events-batch/")
        request = RecordEventsBatchRequest(events=events)
        response = await self._safe_request("POST", 
            url, headers=self._get_headers(), json=request.model_dump()
        )
        data = self._handle_response(response)
        return RecordEventsBatchResponse.model_validate(data)

    async def get_indexer_stats(self, indexer: str) -> IndexerStats:
        """
        Get event recording statistics for a specific indexer (SC-13).

        Args:
            indexer: The indexer's Stellar address

        Returns:
            IndexerStats with the indexer's address and total events recorded
        """
        url = urljoin(self.base_url, f"/api/indexer-stats/{indexer}/")
        response = await self._safe_request("GET", url, headers=self._get_headers())
        data = self._handle_response(response)
        return IndexerStats.model_validate(data)
    async def get_contract_status(self) -> ContractStatus:
        """
        Get the contract's current pause/health status (SC-28).

        Returns:
            ContractStatus with paused flag, admin address, and total event count
        """
        url = urljoin(self.base_url, "/api/contract-status/")
        response = await self._safe_request("GET", url, headers=self._get_headers())
        data = self._handle_response(response)
        return ContractStatus.model_validate(data)

    async def get_webhooks(
        self,
        page: int = 1,
        page_size: int = 50,
    ) -> PaginatedResponse[WebhookSubscription]:
        """
        List webhook subscriptions.

        Args:
            page: Page number (1-indexed)
            page_size: Number of results per page

        Returns:
            Paginated list of webhooks
        """
        params: dict[str, Any] = {"page": page, "page_size": page_size}
        url = urljoin(self.base_url, "/api/ingest/webhooks/")
        response = await self._safe_request("GET", url, headers=self._get_headers(), params=params)
        data = self._handle_response(response)

        adapter = TypeAdapter(PaginatedResponse[WebhookSubscription])
        return adapter.validate_python(data)

    async def get_webhook(self, webhook_id: int) -> WebhookSubscription:
        """
        Get a specific webhook by ID.

        Args:
            webhook_id: Webhook database ID

        Returns:
            Webhook details
        """
        url = urljoin(self.base_url, f"/api/ingest/webhooks/{webhook_id}/")
        response = await self._safe_request("GET", url, headers=self._get_headers())
        data = self._handle_response(response)
        return WebhookSubscription.model_validate(data)

    async def create_webhook(
        self,
        contract_id: int,
        target_url: str,
        event_type: str = "",
    ) -> WebhookSubscription:
        """
        Create a new webhook subscription.

        Args:
            contract_id: Contract database ID to monitor
            target_url: URL to POST event data to
            event_type: Event type filter (empty = all events)

        Returns:
            Created webhook
        """
        url = urljoin(self.base_url, "/api/ingest/webhooks/")
        payload = {
            "contract": contract_id,
            "target_url": target_url,
            "event_type": event_type,
        }
        response = await self._safe_request("POST", url, headers=self._get_headers(), json=payload)
        data = self._handle_response(response)
        return WebhookSubscription.model_validate(data)

    async def update_webhook(
        self,
        webhook_id: int,
        target_url: str | None = None,
        event_type: str | None = None,
        is_active: bool | None = None,
    ) -> WebhookSubscription:
        """
        Update a webhook subscription.

        Args:
            webhook_id: Webhook database ID
            target_url: New target URL
            event_type: New event type filter
            is_active: Active status

        Returns:
            Updated webhook
        """
        url = urljoin(self.base_url, f"/api/ingest/webhooks/{webhook_id}/")
        payload: dict[str, Any] = {}
        if target_url is not None:
            payload["target_url"] = target_url
        if event_type is not None:
            payload["event_type"] = event_type
        if is_active is not None:
            payload["is_active"] = is_active

        response = await self._safe_request("PATCH", url, headers=self._get_headers(), json=payload)
        data = self._handle_response(response)
        return WebhookSubscription.model_validate(data)

    async def delete_webhook(self, webhook_id: int) -> None:
        """
        Delete a webhook subscription.

        Args:
            webhook_id: Webhook database ID
        """
        url = urljoin(self.base_url, f"/api/ingest/webhooks/{webhook_id}/")
        response = await self._safe_request("DELETE", url, headers=self._get_headers())
        if response.status_code != 204:
            self._handle_response(response)

    async def test_webhook(self, webhook_id: int) -> dict[str, Any]:
        """
        Send a test webhook.

        Args:
            webhook_id: Webhook database ID

        Returns:
            Test result
        """
        url = urljoin(self.base_url, f"/api/ingest/webhooks/{webhook_id}/test/")
        response = await self._safe_request("POST", url, headers=self._get_headers())
        return self._handle_response(response)
