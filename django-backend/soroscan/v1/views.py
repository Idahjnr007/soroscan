"""
Public v1 API views consumed by the TypeScript SDK.

These endpoints return the cursor-based pagination shape expected by
@soroscan/sdk while sourcing data from the ingest models.
"""
from __future__ import annotations

from django.db.models import Q
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from soroscan.ingest.models import (
    ContractEvent,
    ContractVerification,
    TrackedContract,
    WebhookDeadLetter,
    WebhookSubscription,
)
from soroscan.ingest.url_safety import UnsafeOutboundURL, check_outbound_url
from soroscan.ingest.services.webhook_replay import create_replay_job


def _isoformat(value) -> str | None:
    if value is None:
        return None
    text = value.isoformat()
    if text.endswith("+00:00"):
        return text.replace("+00:00", "Z")
    return text


def _event_to_sdk(event: ContractEvent) -> dict:
    return {
        "id": str(event.id),
        "ledger": event.ledger,
        "ledgerClosedAt": _isoformat(event.timestamp),
        "txHash": event.tx_hash,
        "contractId": event.contract.contract_id,
        "type": event.event_type,
        "topics": [{"type": "symbol", "value": event.event_type}],
        "value": event.payload,
        "inSuccessfulContractCall": True,
        "pagingToken": f"{event.ledger}-{event.event_index}",
    }


def _contract_to_sdk(contract: TrackedContract) -> dict:
    verification = ContractVerification.objects.filter(contract=contract).first()
    return {
        "id": contract.contract_id,
        "network": contract.network,
        "type": "custom",
        "wasmHash": "",
        "creator": "",
        "createdAt": _isoformat(contract.created_at),
        "createdLedger": contract.last_indexed_ledger or 0,
        "lastActivityAt": _isoformat(contract.last_event_at),
        "totalEvents": contract.events.count(),
        "spec": None,
        "verified": (
            verification is not None
            and verification.status == ContractVerification.Status.VERIFIED
        ),
        "verifiedAt": _isoformat(verification.verified_at) if verification else None,
        "sourceCode": None,
        "label": contract.name,
    }


MAX_PAGE_SIZE = 200
DEFAULT_PAGE_SIZE = 20


def _parse_first(raw):
    """Read and bounds-check the ``first`` page-size parameter.

    Returns ``DEFAULT_PAGE_SIZE`` when the parameter is absent. A value that
    is not an integer is rejected with ``ValueError`` (the caller turns this
    into HTTP 400) rather than silently falling back to the default, so a
    caller who asks for a bad page size is told instead of quietly getting a
    differently sized page than requested.

    Out-of-range values are clamped into ``0..MAX_PAGE_SIZE`` rather than
    rejected, preserving the endpoint's long-standing contract with the
    TypeScript SDK: ``first=9999`` returns ``MAX_PAGE_SIZE`` rows and
    ``first=0`` (or a negative value) returns an empty page. Clamping keeps
    existing integrations working while still bounding the query.
    """
    if raw is None:
        return DEFAULT_PAGE_SIZE
    try:
        first = int(raw)
    except (TypeError, ValueError):
        raise ValueError("first must be a valid integer.")
    return max(0, min(first, MAX_PAGE_SIZE))


@api_view(["GET"])
@permission_classes([AllowAny])
def list_events(request):
    """
    List contract events in the cursor-based shape expected by the TypeScript SDK.

    Query params:
    - first (int) - Maximum items to return. Values outside ``0..200`` are
      clamped into range (``first=9999`` returns 200, ``first=0`` returns an
      empty page); the default is 20. A non-integer value is rejected with 400.
    - first (int) - Maximum items to return, capped at 200 (default 20)
    - after (string) - Return events after this ledger-event_index cursor
    - before (string) - Return events before this ledger-event_index cursor
    - contractId (string) - Filter by Soroban contract ID
    - eventType (string) - Filter by event type label

    - 200: Paginated event list with pageInfo cursors
    - 400: ``first`` was not a valid integer
    """
    try:
        first = _parse_first(request.query_params.get("first"))
    except ValueError as exc:
        return Response(
            {"code": "INVALID_ARGUMENT", "message": str(exc)},
            status=status.HTTP_400_BAD_REQUEST,
        )
        first = max(0, min(int(request.query_params.get("first", 20)), 200))
    except (TypeError, ValueError):
        first = 20

    queryset = ContractEvent.objects.select_related("contract")

    contract_id = request.query_params.get("contractId")
    if contract_id:
        queryset = queryset.filter(contract__contract_id=contract_id)

    event_type = request.query_params.get("eventType")
    if event_type:
        queryset = queryset.filter(event_type=event_type)

    base_queryset = queryset
    total = queryset.count()

    cursor_values: dict[str, tuple[int, int]] = {}
    for cursor_name in ("after", "before"):
        cursor = request.query_params.get(cursor_name)
        if cursor is None:
            continue
        try:
            ledger, event_index = (int(value) for value in cursor.split("-", 1))
        except (ValueError, TypeError):
            return Response(
                {"error": f"Invalid {cursor_name} cursor"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if ledger < 0 or event_index < 0:
            return Response(
                {"error": f"Invalid {cursor_name} cursor"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        cursor_values[cursor_name] = (ledger, event_index)

    queryset = base_queryset.order_by("-ledger", "-event_index", "-id")
    if "after" in cursor_values:
        ledger, event_index = cursor_values["after"]
        queryset = queryset.filter(
            Q(ledger__lt=ledger) | Q(ledger=ledger, event_index__lt=event_index)
        )
    if "before" in cursor_values:
        ledger, event_index = cursor_values["before"]
        queryset = queryset.filter(
            Q(ledger__gt=ledger) | Q(ledger=ledger, event_index__gt=event_index)
        )

    page_events = list(queryset[: first + 1])
    has_more_in_range = len(page_events) > first
    events = page_events[:first]

    if events:
        start_event = events[0]
        end_event = events[-1]
        has_previous_page = base_queryset.filter(
            Q(ledger__gt=start_event.ledger)
            | Q(
                ledger=start_event.ledger,
                event_index__gt=start_event.event_index,
            )
        ).exists()
        has_next_page = base_queryset.filter(
            Q(ledger__lt=end_event.ledger)
            | Q(
                ledger=end_event.ledger,
                event_index__lt=end_event.event_index,
            )
        ).exists()
    else:
        has_previous_page = False
        has_next_page = False
        if "after" in cursor_values:
            ledger, event_index = cursor_values["after"]
            has_previous_page = base_queryset.filter(
                Q(ledger__gt=ledger) | Q(ledger=ledger, event_index__gt=event_index)
            ).exists()
        if "before" in cursor_values:
            ledger, event_index = cursor_values["before"]
            has_next_page = base_queryset.filter(
                Q(ledger__lt=ledger) | Q(ledger=ledger, event_index__lt=event_index)
            ).exists()

    if first == 0:
        has_next_page = has_more_in_range

    items = [_event_to_sdk(event) for event in events]

    return Response(
        {
            "items": items,
            "pageInfo": {
                "hasNextPage": has_next_page,
                "hasPreviousPage": has_previous_page,
                "startCursor": items[0]["pagingToken"] if items else None,
                "endCursor": items[-1]["pagingToken"] if items else None,
            },
            "totalCount": total,
        }
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def get_contract(request, contract_id: str):
    """
    Retrieve a single tracked contract for the TypeScript SDK.

    - 200: Contract metadata and activity summary
    - 404: Contract not found
    """
    try:
        contract = TrackedContract.objects.get(contract_id=contract_id)
    except TrackedContract.DoesNotExist:
        return Response(
            {"code": "NOT_FOUND", "message": "Contract not found"},
            status=status.HTTP_404_NOT_FOUND,
        )
    return Response(_contract_to_sdk(contract))


def _dead_letter_entitlement_q(user) -> Q:
    """
    Lookup matching the dead letters a non-staff user is allowed to act on.

    A caller is entitled to a dead letter when they own the contract behind
    its subscription, or belong to the contract's team/organization.
    """
    return (
        Q(subscription__contract__owner=user)
        | Q(subscription__contract__team__memberships__user=user)
        | Q(subscription__contract__organization__memberships__user=user)
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def bulk_replay_dead_letters(request):
    """
    Bulk replay dead-letter webhooks.

    Expected payload: ``{"dead_letter_ids": [1, 2, 3]}``

    Restricted to staff or to users entitled to the affected subscriptions
    (contract owner, team member, or organization member). A non-staff caller
    who references a dead letter belonging to another tenant is rejected with
    ``403`` rather than having those ids silently skipped, so a cross-tenant
    replay attempt can never be mistaken for success.
    """
    dead_letter_ids = request.data.get("dead_letter_ids", [])
    if not isinstance(dead_letter_ids, list) or not dead_letter_ids:
        return Response(
            {"error": "A non-empty list of dead_letter_ids is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # Normalise to ints up front so the entitlement/ownership checks below
    # operate on the same values the ORM will filter against.
    try:
        requested_ids = {int(dead_letter_id) for dead_letter_id in dead_letter_ids}
    except (TypeError, ValueError):
        return Response(
            {"error": "dead_letter_ids must be a list of integers."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    is_staff = bool(request.user.is_staff)

    if not is_staff:
        # Reject any request that reaches for a dead letter outside the
        # caller's tenant before creating a single replay job.
        entitled_ids = set(
            WebhookDeadLetter.objects.filter(id__in=requested_ids)
            .filter(_dead_letter_entitlement_q(request.user))
            .values_list("id", flat=True)
        )
        existing_ids = set(
            WebhookDeadLetter.objects.filter(id__in=requested_ids).values_list(
                "id", flat=True
            )
        )
        if existing_ids - entitled_ids:
            return Response(
                {
                    "error": "You do not have permission to replay one or more "
                    "of the requested dead letters."
                },
                status=status.HTTP_403_FORBIDDEN,
            )

    dead_letters = WebhookDeadLetter.objects.filter(
        id__in=requested_ids, resolved=False
    ).select_related("subscription", "event")

    if not is_staff:
        dead_letters = dead_letters.filter(
            _dead_letter_entitlement_q(request.user)
        ).distinct()

    jobs_created = []
    for dl in dead_letters:
        if dl.event:
            # Leverage the existing replay job creation logic
            job = create_replay_job(
                subscription=dl.subscription,
                requested_by=request.user,
                contract_id=dl.subscription.contract.contract_id,
                event_type=dl.event.event_type,
                limit=1,
            )
            jobs_created.append(job.pk)

            # Optionally mark as resolved or pending
            dl.resolved = True
            dl.resolution_note = f"Enqueued replay job {job.pk}"
            dl.save(update_fields=["resolved", "resolution_note"])

    return Response({
        "message": f"Successfully queued {len(jobs_created)} replay jobs.",
        "job_ids": jobs_created
    }, status=status.HTTP_202_ACCEPTED)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def replay_dlq_webhooks(request):
    """
    Re-queue dead-lettered webhook deliveries in bulk (issue #1406).

    Accepts either an explicit ``delivery_ids`` list or a ``contract_id`` to
    replay every dead-lettered delivery for one contract:

    ``{"delivery_ids": [1, 2, 3]}`` or ``{"contract_id": "C..."}``

    The work is handed to the ``replay_dead_letter_webhooks`` Celery task and
    the request returns as soon as it is queued.
    """
    if not request.user.is_staff:
        return Response(
            {"error": "Admin access required"},
            status=status.HTTP_403_FORBIDDEN,
        )

    from soroscan.ingest.tasks import replay_dead_letter_webhooks

    delivery_ids = request.data.get("delivery_ids")
    contract_id = request.data.get("contract_id")

    if delivery_ids is not None and not isinstance(delivery_ids, list):
        return Response(
            {"error": "delivery_ids must be a list of delivery log ids."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if contract_id is not None and not isinstance(contract_id, str):
        return Response(
            {"error": "contract_id must be a string."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if not delivery_ids and not contract_id:
        return Response(
            {"error": "Provide either delivery_ids or contract_id."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    async_result = replay_dead_letter_webhooks.delay(
        delivery_ids=delivery_ids,
        contract_id=contract_id,
    )

    return Response(
        {
            "message": "Dead-letter replay queued.",
            "task_id": str(async_result.id),
            "delivery_ids": delivery_ids,
            "contract_id": contract_id,
        },
        status=status.HTTP_202_ACCEPTED,
    )


# ---------------------------------------------------------------------------
# Contracts list
# ---------------------------------------------------------------------------


def _bool_param(raw):
    if raw is None:
        return None
    return str(raw).strip().lower() in {"1", "true", "yes"}


@api_view(["GET"])
@permission_classes([AllowAny])
def list_contracts(request):
    """
    List tracked contracts in the cursor-based shape the SDKs expect.

    Query params: ``first`` (default 20, clamped to 0..200), ``after`` /
    ``before`` (opaque cursors), ``search`` (name or contract id, partial),
    ``verified`` (true/false), ``type`` and ``creator``.

    The backend does not record a contract's kind or creator yet, so every
    contract reports ``type: "custom"`` and an empty creator. Filtering by any
    other ``type``, or by a ``creator``, therefore matches nothing.
    """
    try:
        first = _parse_first(request.query_params.get("first"))
    except ValueError as exc:
        return Response(
            {"code": "INVALID_ARGUMENT", "message": str(exc)},
            status=status.HTTP_400_BAD_REQUEST,
        )

    queryset = TrackedContract.objects.all()

    contract_type = request.query_params.get("type")
    if contract_type and contract_type != "custom":
        queryset = queryset.none()
    if request.query_params.get("creator"):
        queryset = queryset.none()

    search = request.query_params.get("search")
    if search:
        queryset = queryset.filter(
            Q(name__icontains=search) | Q(contract_id__icontains=search)
        )

    verified = _bool_param(request.query_params.get("verified"))
    if verified is not None:
        verified_ids = ContractVerification.objects.filter(
            status=ContractVerification.Status.VERIFIED
        ).values("contract_id")
        queryset = (
            queryset.filter(pk__in=verified_ids)
            if verified
            else queryset.exclude(pk__in=verified_ids)
        )

    base = queryset
    total = base.count()

    ordered = base.order_by("-id")
    for name, lookup in (("after", "id__lt"), ("before", "id__gt")):
        raw = request.query_params.get(name)
        if raw is None:
            continue
        try:
            value = int(raw)
        except (TypeError, ValueError):
            return Response(
                {"error": f"Invalid {name} cursor"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        ordered = ordered.filter(**{lookup: value})

    page = list(ordered[: first + 1])
    contracts = page[:first]
    items = [_contract_to_sdk(c) for c in contracts]
    if contracts:
        has_next = base.filter(id__lt=contracts[-1].id).exists()
        has_previous = base.filter(id__gt=contracts[0].id).exists()
    else:
        has_next = len(page) > first
        has_previous = False

    return Response(
        {
            "items": items,
            "pageInfo": {
                "hasNextPage": has_next,
                "hasPreviousPage": has_previous,
                "startCursor": str(contracts[0].id) if contracts else None,
                "endCursor": str(contracts[-1].id) if contracts else None,
            },
            "totalCount": total,
        }
    )


# ---------------------------------------------------------------------------
# Webhooks
# ---------------------------------------------------------------------------

SUPPORTED_TRIGGERS = {"event.created"}


def _webhook_to_sdk(webhook: WebhookSubscription, *, reveal_secret: bool = False) -> dict:
    if webhook.status == WebhookSubscription.STATUS_SUSPENDED:
        state = "failed"
    elif not webhook.is_active:
        state = "paused"
    else:
        state = "active"
    return {
        "id": str(webhook.id),
        "url": webhook.target_url,
        "triggers": ["event.created"],
        "contractId": webhook.contract.contract_id,
        "status": state,
        # The secret is shown once, when the webhook is created.
        "secret": webhook.secret if reveal_secret else "",
        "createdAt": _isoformat(webhook.created_at),
        "lastDeliveredAt": _isoformat(webhook.last_triggered),
        "failureCount": webhook.failure_count,
    }


def _bad_request(message: str, code: str = "INVALID_ARGUMENT"):
    return Response(
        {"code": code, "message": message}, status=status.HTTP_400_BAD_REQUEST
    )


def _not_found(message: str = "Webhook not found"):
    return Response(
        {"code": "NOT_FOUND", "message": message}, status=status.HTTP_404_NOT_FOUND
    )


def _visible_webhooks(user):
    queryset = WebhookSubscription.objects.select_related("contract")
    return queryset if user.is_staff else queryset.filter(contract__owner=user)


def _validate_triggers(triggers):
    if (
        not isinstance(triggers, list)
        or not triggers
        or not all(isinstance(t, str) for t in triggers)
    ):
        return "triggers must be a non-empty list of strings."
    unsupported = sorted(set(triggers) - SUPPORTED_TRIGGERS)
    if unsupported:
        return (
            f"Unsupported trigger(s): {', '.join(unsupported)}. "
            f"Supported: {', '.join(sorted(SUPPORTED_TRIGGERS))}."
        )
    return None


def _validate_url(url):
    if not isinstance(url, str) or not url:
        return None, "url is required."
    try:
        return check_outbound_url(url), None
    except UnsafeOutboundURL as exc:
        return None, str(exc)


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def webhooks_collection(request):
    """List the caller's webhooks, or create one."""
    if request.method == "GET":
        webhooks = list(_visible_webhooks(request.user).order_by("-id"))
        return Response(
            {
                "items": [_webhook_to_sdk(w) for w in webhooks],
                "totalCount": len(webhooks),
            }
        )

    data = request.data if isinstance(request.data, dict) else {}
    url, error = _validate_url(data.get("url"))
    if error:
        return _bad_request(error)
    error = _validate_triggers(data.get("triggers"))
    if error:
        return _bad_request(error)

    contract_id = data.get("contractId")
    if not contract_id:
        return _bad_request(
            "contractId is required: webhooks are scoped to one tracked contract."
        )
    contract_qs = TrackedContract.objects.filter(contract_id=contract_id)
    if not request.user.is_staff:
        contract_qs = contract_qs.filter(owner=request.user)
    contract = contract_qs.first()
    if contract is None:
        return _not_found("Contract not found")

    secret = data.get("secret") or ""
    if not isinstance(secret, str) or len(secret) > 64:
        return _bad_request("secret must be a string of at most 64 characters.")

    webhook = WebhookSubscription.objects.create(
        contract=contract,
        target_url=url,
        event_type=str(data.get("eventType") or ""),
        secret=secret,
    )
    return Response(
        _webhook_to_sdk(webhook, reveal_secret=True), status=status.HTTP_201_CREATED
    )


@api_view(["GET", "PATCH", "DELETE"])
@permission_classes([IsAuthenticated])
def webhook_detail(request, webhook_id: str):
    """Read, update or delete one of the caller's webhooks."""
    if not str(webhook_id).isdigit():
        return _not_found()
    webhook = _visible_webhooks(request.user).filter(pk=int(webhook_id)).first()
    if webhook is None:
        return _not_found()

    if request.method == "GET":
        return Response(_webhook_to_sdk(webhook))

    if request.method == "DELETE":
        webhook.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    data = request.data if isinstance(request.data, dict) else {}
    update_fields = []
    if "url" in data:
        url, error = _validate_url(data.get("url"))
        if error:
            return _bad_request(error)
        webhook.target_url = url
        update_fields.append("target_url")
    if "triggers" in data:
        error = _validate_triggers(data.get("triggers"))
        if error:
            return _bad_request(error)
    if "status" in data:
        wanted = data.get("status")
        if wanted not in {"active", "paused"}:
            return _bad_request("status must be 'active' or 'paused'.")
        webhook.is_active = wanted == "active"
        update_fields.append("is_active")
        if wanted == "active":
            webhook.status = WebhookSubscription.STATUS_ACTIVE
            update_fields.append("status")
    if update_fields:
        webhook.save(update_fields=update_fields)
    return Response(_webhook_to_sdk(webhook))
