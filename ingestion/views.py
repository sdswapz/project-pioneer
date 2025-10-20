"""
Project PIONEER - API Layer (Phase 4)

Implements the ingestion API endpoints, batch queries, admin utilities, and
health checks. All behaviour aligns with docs/IMPLEMENTATION_GUIDE.md
Sections 2 and 15.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, Iterable, Optional
from uuid import UUID, uuid4

from dateutil import parser as date_parser
from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ingestion import metrics
from ingestion.canonical_keys import CanonicalKeyGenerator
from ingestion.health import readiness_report
from ingestion.idempotency import (
    IdempotencyConflictError,
    check_idempotency,
    generate_body_hash,
    store_idempotency_record,
)
from ingestion.masking import SnippetMasker
from ingestion.pii_budget import PIIBudgetExceeded, enforce_pii_budget
from ingestion.serializers import (
    BatchDetailSerializer,
    BatchSerializer,
    IngestionAcceptedSerializer,
    IngestionRequestSerializer,
    PreviewResponseSerializer,
    ReplayDLQRequestSerializer,
    TenantIngestToggleSerializer,
    flatten_record,
    sanitize_location,
)
from ingestion.webhook_security import (
    HermesWebhookSecurity,
    InvalidSignatureError,
    InvalidTimestampError,
    ReplayDetectedError,
)
from ingestion.models import CoreRecord, DeadLetterItem, IngestionBatch, Preview

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _get_request_id(request) -> UUID:
    header_value = request.headers.get("X-Request-ID")
    try:
        return UUID(header_value) if header_value else uuid4()
    except ValueError:
        return uuid4()


def _get_tenant_id(request) -> UUID:
    header_value = request.headers.get("X-Tenant-ID")
    user_tenant = getattr(request.user, "tenant_id", None)
    tenant_to_use = header_value or user_tenant
    if not tenant_to_use:
        raise ValueError("Missing tenant identifier")
    tenant_uuid = UUID(str(tenant_to_use))
    if user_tenant and tenant_uuid != UUID(str(user_tenant)):
        raise ValueError("Tenant header does not match authenticated tenant")
    return tenant_uuid


def _flatten_scopes(permissions: Dict[str, Iterable[str]]) -> set[str]:
    scopes: set[str] = set()
    if not permissions:
        return scopes
    for scope_list in permissions.values():
        if isinstance(scope_list, Iterable):
            scopes.update(scope_list)
    return scopes


def _ingestion_disabled(tenant_id: UUID) -> bool:
    cache_key = f"pioneer:tenant_ingest_disabled:{tenant_id}"
    return bool(cache.get(cache_key))


def _set_ingestion_disabled(tenant_id: UUID, enabled: bool) -> None:
    cache_key = f"pioneer:tenant_ingest_disabled:{tenant_id}"
    if enabled:
        cache.delete(cache_key)
    else:
        cache.set(cache_key, True, timeout=None)


def _error_response(
    request_id: UUID,
    *,
    code: str,
    message: str,
    detail: Optional[Dict[str, Any]] = None,
    http_status: int = status.HTTP_400_BAD_REQUEST,
) -> Response:
    payload: Dict[str, Any] = {
        "error": {
            "code": code,
            "message": message,
        },
        "request_id": str(request_id),
    }
    if detail:
        payload["error"]["details"] = [detail]
    return Response(payload, status=http_status)


# --------------------------------------------------------------------------- #
# Pagination utilities
# --------------------------------------------------------------------------- #


class BatchPagination(PageNumberPagination):
    page_size_query_param = "page_size"
    max_page_size = 100
    page_size = 50

    def get_paginated_response(self, data):
        response = Response(data)
        response["X-Total-Count"] = self.page.paginator.count
        return response


# --------------------------------------------------------------------------- #
# API Views
# --------------------------------------------------------------------------- #


class IngestionWebhookView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_scope = "user"

    def post(self, request):
        request_id = _get_request_id(request)
        start_time = time.perf_counter()

        try:
            HermesWebhookSecurity().validate(request.body or b"", request.headers)
        except InvalidSignatureError as exc:
            return _error_response(request_id, code="SIGNATURE_INVALID", message=str(exc), http_status=status.HTTP_401_UNAUTHORIZED)
        except ReplayDetectedError as exc:
            return _error_response(request_id, code="REPLAY_DETECTED", message=str(exc), http_status=status.HTTP_409_CONFLICT)
        except InvalidTimestampError as exc:
            return _error_response(request_id, code="REPLAY_DETECTED", message=str(exc), http_status=status.HTTP_409_CONFLICT)

        try:
            tenant_id = _get_tenant_id(request)
        except ValueError as exc:
            return _error_response(request_id, code="VALIDATION_ERROR", message=str(exc), http_status=status.HTTP_400_BAD_REQUEST)

        if _ingestion_disabled(tenant_id):
            return _error_response(
                request_id,
                code="SERVICE_UNAVAILABLE",
                message="Ingestion disabled for tenant",
                http_status=status.HTTP_423_LOCKED,
            )

        serializer = IngestionRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {
                    "error": {
                        "code": "SCHEMA_VALIDATION_FAILED",
                        "message": "Invalid ingestion payload",
                        "details": [
                            {"path": "/".join(map(str, err_path)), "reason": str(err_msg)}
                            for err_path, err_list in serializer.errors.items()
                            for err_msg in (
                                err_list if isinstance(err_list, list) else [err_list]
                            )
                        ],
                    },
                    "request_id": str(request_id),
                },
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )

        normalized_payload = serializer.data
        records = serializer.validated_data["records"]
        if len(records) > getattr(settings, "MAX_BATCH_SIZE", 10_000):
            return _error_response(
                request_id,
                code="PAYLOAD_TOO_LARGE",
                message="Batch exceeds maximum record count",
                http_status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            )

        idempotency_key = request.headers.get("Idempotency-Key")
        if not idempotency_key:
            return _error_response(
                request_id,
                code="VALIDATION_ERROR",
                message="Missing Idempotency-Key header",
                http_status=status.HTTP_400_BAD_REQUEST,
            )

        payload_hash = generate_body_hash(normalized_payload)
        try:
            existing = check_idempotency(tenant_id, idempotency_key, normalized_payload)
        except IdempotencyConflictError as exc:
            metrics.record_idempotency_conflict(str(tenant_id))
            return _error_response(
                request_id,
                code="IDEMPOTENCY_CONFLICT",
                message=str(exc),
                http_status=status.HTTP_409_CONFLICT,
            )

        if existing:
            logger.info("Returning cached response for idempotency key %s", idempotency_key)
            metrics.record_idempotency_replay(str(tenant_id))
            return Response(existing.response_body, status=existing.response_status)

        try:
            pii_result = enforce_pii_budget(tenant_id, records)
        except PIIBudgetExceeded as exc:
            return _error_response(
                request_id,
                code="PII_BUDGET_EXCEEDED",
                message="Monthly PII budget exceeded",
                detail={"current": exc.current, "limit": exc.limit},
                http_status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        with transaction.atomic():
            batch = IngestionBatch.objects.create(
                tenant_id=tenant_id,
                workspace_id=request.headers.get("X-Workspace-ID"),
                project_id=request.headers.get("X-Project-ID"),
                idempotency_key=idempotency_key,
                body_hash=payload_hash,
                source_service="hermes",
                source_connector_id=records[0]["source"]["connector_id"],
                status="pending",
                received_items=len(records),
                accepted_items=len(records),
                rejected_items=0,
                request_id=request_id,
            )

            stored_records = []
            for raw_record, record in zip(normalized_payload["records"], records):
                stored_records.append(self._store_core_record(request, tenant_id, batch, raw_record, record))

        elapsed = time.perf_counter() - start_time
        first_category = records[0]["finding"]["category"] if records else "unknown"
        metrics.record_new_batch("hermes", "accepted", len(records), len(records), first_category)
        metrics.observe_ingest_latency(first_category, elapsed)
        metrics.update_pii_budget(str(tenant_id), pii_result.total_for_month, pii_result.limit)

        response_payload = {
            "batch_id": str(batch.id),
            "status": "accepted",
            "received_items": batch.received_items,
            "accepted_items": batch.accepted_items,
            "rejected_items": batch.rejected_items,
            "pii_budget_consumed": pii_result.consumed_this_request,
            "pii_budget_total": pii_result.total_for_month,
            "pii_budget_limit": pii_result.limit,
        }

        headers = {
            "X-Batch-ID": str(batch.id),
            "Retry-After": "5",
        }
        serializer = IngestionAcceptedSerializer(response_payload)
        response_data = serializer.data
        store_idempotency_record(
            tenant_id=tenant_id,
            idempotency_key=idempotency_key,
            body_hash=payload_hash,
            request_id=request_id,
            response_status=status.HTTP_202_ACCEPTED,
            response_body=response_data,
            batch_id=batch.id,
        )

        return Response(response_data, status=status.HTTP_202_ACCEPTED, headers=headers)

    def _store_core_record(self, request, tenant_id: UUID, batch: IngestionBatch, raw_record: Dict[str, Any], record: Dict[str, Any]) -> CoreRecord:
        canonical = CanonicalKeyGenerator.generate(raw_record)
        fingerprint = generate_body_hash(raw_record)
        severity = record["finding"]["severity"]
        status_value = record["finding"]["status"]

        raw_timestamp = record["external"]["timestamp"]
        if isinstance(raw_timestamp, str):
            timestamp = date_parser.isoparse(raw_timestamp)
        else:
            timestamp = raw_timestamp
        if timestamp.tzinfo is None:
            timestamp = timezone.make_aware(timestamp)
        timestamp = timestamp.astimezone(timezone.utc)

        scopes = _flatten_scopes(getattr(request.user, "permissions", {}) or {})
        roles = getattr(request.user, "roles", []) or []
        allow_debug = request.headers.get("X-Debug-Snippets", "").lower() in {"1", "true", "yes"}
        location = record["finding"].get("location", {})
        masked = SnippetMasker.mask(
            location.get("snippet", ""),
            allow_debug=allow_debug,
            user_roles=roles,
            permission_scopes=scopes,
            expose_raw=False,
        )
        location_payload = sanitize_location(location, masked.to_dict())

        evidence = record["finding"].get("evidence", {})
        core_record = CoreRecord.objects.create(
            batch=batch,
            tenant_id=tenant_id,
            schema_version=settings.SCHEMA_VERSION,
            canonical_key=canonical["canonical_key"],
            fingerprint=fingerprint,
            projection_hash=canonical["projection_hash"],
            canonical_projection=canonical["canonical_projection"],
            external_id=record["external"]["id"],
            connector_id=record["source"]["connector_id"],
            tool_name=record["source"]["tool"],
            tool_version=record["source"]["version"],
            asset_type=record["asset"]["type"],
            asset_urn=record["asset"]["urn"],
            asset_name=record["asset"].get("name", ""),
            asset_metadata=record["asset"].get("metadata", {}) or {},
            finding_category=record["finding"]["category"],
            finding_title=record["finding"]["title"],
            finding_identifiers=record["finding"]["identifiers"],
            finding_severity=severity,
            finding_status=status_value,
            finding_location=location_payload,
            evidence_uri=evidence.get("uri", ""),
            evidence_sha256=evidence.get("sha256", ""),
            first_seen_at=timestamp,
            last_seen_at=timestamp,
        )
        return core_record


class BatchListView(generics.ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = BatchSerializer
    pagination_class = BatchPagination

    def get_queryset(self):
        try:
            tenant_id = _get_tenant_id(self.request)
        except ValueError:
            return IngestionBatch.objects.none()
        queryset = IngestionBatch.objects.filter(tenant_id=tenant_id).order_by("-created_at")

        status_filter = self.request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)

        connector_id = self.request.query_params.get("connector_id")
        if connector_id:
            queryset = queryset.filter(source_connector_id=connector_id)

        since_param = self.request.query_params.get("since")
        if since_param:
            try:
                since = date_parser.isoparse(since_param)
                if since.tzinfo is None:
                    since = timezone.make_aware(since)
                queryset = queryset.filter(created_at__gte=since)
            except (ValueError, TypeError):
                pass

        return queryset


class BatchDetailView(generics.RetrieveAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = BatchDetailSerializer
    lookup_field = "id"
    queryset = IngestionBatch.objects.all()

    def get_queryset(self):
        try:
            tenant_id = _get_tenant_id(self.request)
        except ValueError:
            return super().get_queryset().none()
        return super().get_queryset().filter(tenant_id=tenant_id)


class PreviewView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        try:
            tenant_id = _get_tenant_id(request)
        except ValueError as exc:
            return _error_response(_get_request_id(request), code="VALIDATION_ERROR", message=str(exc), http_status=status.HTTP_400_BAD_REQUEST)
        try:
            batch = IngestionBatch.objects.get(id=pk, tenant_id=tenant_id)
        except IngestionBatch.DoesNotExist:
            return _error_response(_get_request_id(request), code="VALIDATION_ERROR", message="Batch not found", http_status=status.HTTP_404_NOT_FOUND)

        start = time.perf_counter()
        preview = getattr(batch, "preview", None)
        if preview:
            records = preview.preview_data
            row_count = preview.row_count
            preview_bytes = preview.preview_bytes
        else:
            qs = CoreRecord.objects.filter(batch=batch).order_by("created_at")[:200]
            records = [flatten_record(r.__dict__) for r in qs.values(
                "canonical_key",
                "asset_urn",
                "finding_title",
                "finding_category",
                "finding_severity",
                "finding_status",
                "first_seen_at",
                "last_seen_at",
                "finding_location",
            )]
            row_count = len(records)
            preview_bytes = len(json.dumps(records).encode("utf-8"))

        metrics.observe_preview_latency(time.perf_counter() - start, preview_bytes)

        serializer = PreviewResponseSerializer(
            {
                "batch_id": batch.id,
                "row_count": row_count,
                "records": records,
            }
        )
        return Response(serializer.data)


class ReplayDLQView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        request_id = _get_request_id(request)
        serializer = ReplayDLQRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tenant_id = serializer.validated_data["tenant_id"]
        dry_run = serializer.validated_data["dry_run"]

        scopes = _flatten_scopes(getattr(request.user, "permissions", {}) or {})
        roles = getattr(request.user, "roles", []) or []

        if "dlq:replay" not in scopes or "security_admin" not in [r.lower() for r in roles]:
            return _error_response(request_id, code="RBAC_DENIED", message="Insufficient permissions", http_status=status.HTTP_403_FORBIDDEN)

        qs = DeadLetterItem.objects.filter(tenant_id=tenant_id, status="pending")
        item_count = qs.count()

        if dry_run:
            message = f"{item_count} DLQ items would be replayed (dry run)"
        else:
            qs.update(status="reprocessing", retry_count=0)
            if item_count:
                metrics.DLQ_ITEMS_TOTAL.labels(status="reprocessing").inc(item_count)
            message = f"Queued {item_count} DLQ items for replay"

        return Response(
            {
                "status": "queued" if not dry_run else "dry_run",
                "items": item_count,
                "message": message,
            },
            status=status.HTTP_202_ACCEPTED,
        )


class TenantIngestToggleView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        request_id = _get_request_id(request)
        serializer = TenantIngestToggleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tenant_id = serializer.validated_data["tenant_id"]
        enabled = serializer.validated_data["enabled"]

        scopes = _flatten_scopes(getattr(request.user, "permissions", {}) or {})
        roles = getattr(request.user, "roles", []) or []
        if "ingest:admin" not in scopes or "security_admin" not in [r.lower() for r in roles]:
            return _error_response(request_id, code="RBAC_DENIED", message="Insufficient permissions", http_status=status.HTTP_403_FORBIDDEN)

        _set_ingestion_disabled(tenant_id, enabled)
        return Response({"tenant_id": str(tenant_id), "enabled": enabled}, status=status.HTTP_200_OK)


class HealthCheckView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []

    def get(self, request):
        return Response(
            {
                "status": "healthy",
                "service": "pioneer",
                "timestamp": timezone.now(),
            }
        )


class ReadinessCheckView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []

    def get(self, request):
        report = readiness_report(include_network=False)
        status_code = status.HTTP_200_OK if report["overall"] == "ready" else status.HTTP_503_SERVICE_UNAVAILABLE
        return Response(
            {
                "status": report["overall"],
                "checks": {k: v for k, v in report.items() if k != "overall"},
                "timestamp": timezone.now(),
            },
            status=status_code,
        )
