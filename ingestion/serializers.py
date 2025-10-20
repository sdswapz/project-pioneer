"""
DRF serializers for Project PIONEER API layer.

Implements request/response contracts for ingestion endpoints as described in
docs/IMPLEMENTATION_GUIDE.md Sections 2 and 15.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional
from uuid import UUID

from django.conf import settings
from django.utils import timezone
from rest_framework import serializers

from ingestion.models import CoreRecord, IngestionBatch, Preview


# --------------------------------------------------------------------------- #
# Request Serializers
# --------------------------------------------------------------------------- #


class SourceSerializer(serializers.Serializer):
    connector = serializers.CharField(max_length=128)
    tool = serializers.CharField(max_length=64)
    version = serializers.CharField(max_length=32)
    connector_id = serializers.UUIDField()
    sync_id = serializers.CharField(max_length=128)


class ExternalSerializer(serializers.Serializer):
    id = serializers.CharField(max_length=255)
    url = serializers.URLField(required=False, allow_null=True, allow_blank=True)
    timestamp = serializers.DateTimeField()


class AssetSerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=CoreRecord.ASSET_TYPE_CHOICES)
    urn = serializers.CharField(max_length=512)
    name = serializers.CharField(required=False, allow_blank=True)
    metadata = serializers.DictField(required=False)


class FindingIdentifiersSerializer(serializers.Serializer):
    cwe = serializers.ListField(
        child=serializers.RegexField(r"^CWE-\d+$"),
        required=False,
    )
    cve = serializers.ListField(
        child=serializers.RegexField(r"^CVE-\d{4}-\d+$"),
        required=False,
    )
    rule_id = serializers.CharField(required=False, allow_blank=True)
    owasp = serializers.ListField(child=serializers.CharField(), required=False)


class FindingLocationSerializer(serializers.Serializer):
    file = serializers.CharField(required=False, allow_blank=True)
    line = serializers.IntegerField(required=False, min_value=0)
    snippet = serializers.CharField(required=False)
    snippet_ref = serializers.RegexField(r"^snippet://[a-f0-9]{16,32}$", required=False)
    endpoint = serializers.CharField(required=False, allow_blank=True)
    method = serializers.CharField(required=False, allow_blank=True)
    column = serializers.IntegerField(required=False, min_value=0)


class FindingSerializer(serializers.Serializer):
    category = serializers.ChoiceField(choices=CoreRecord.CATEGORY_CHOICES)
    title = serializers.CharField(max_length=512)
    identifiers = FindingIdentifiersSerializer()
    severity = serializers.ChoiceField(choices=CoreRecord.SEVERITY_CHOICES)
    status = serializers.ChoiceField(choices=CoreRecord.STATUS_CHOICES)
    description = serializers.CharField(required=False, allow_blank=True)
    location = FindingLocationSerializer()
    remediation = serializers.DictField(required=False)
    evidence = serializers.DictField(required=False)
    metadata = serializers.DictField(required=False)
    pii_fields = serializers.ListField(child=serializers.CharField(), required=False)


class TenantSerializer(serializers.Serializer):
    id = serializers.UUIDField()


class LineageSerializer(serializers.Serializer):
    batch_id = serializers.CharField()
    hops = serializers.ListField(child=serializers.CharField(), required=False)


class CoreRecordSerializer(serializers.Serializer):
    source = SourceSerializer()
    external = ExternalSerializer()
    asset = AssetSerializer()
    finding = FindingSerializer()
    tenant = TenantSerializer()
    lineage = LineageSerializer()


class IngestionRequestSerializer(serializers.Serializer):
    records = serializers.ListField(
        child=CoreRecordSerializer(),
        allow_empty=False,
        max_length=getattr(settings, "MAX_BATCH_SIZE", 10_000),
    )


# --------------------------------------------------------------------------- #
# Response Serializers
# --------------------------------------------------------------------------- #


class ErrorDetailSerializer(serializers.Serializer):
    path = serializers.CharField()
    reason = serializers.CharField()


class ErrorResponseSerializer(serializers.Serializer):
    error = serializers.DictField()
    request_id = serializers.UUIDField()


class IngestionAcceptedSerializer(serializers.Serializer):
    batch_id = serializers.UUIDField()
    status = serializers.CharField()
    received_items = serializers.IntegerField()
    accepted_items = serializers.IntegerField()
    rejected_items = serializers.IntegerField()


class BatchSerializer(serializers.ModelSerializer):
    class Meta:
        model = IngestionBatch
        fields = [
            "id",
            "tenant_id",
            "workspace_id",
            "project_id",
            "status",
            "received_items",
            "accepted_items",
            "rejected_items",
            "created_at",
            "completed_at",
            "source_connector_id",
            "request_id",
        ]


class BatchDetailSerializer(serializers.ModelSerializer):
    preview = serializers.SerializerMethodField()

    class Meta:
        model = IngestionBatch
        fields = BatchSerializer.Meta.fields + ["preview"]

    def get_preview(self, batch: IngestionBatch) -> Optional[Dict[str, Any]]:
        preview = getattr(batch, "preview", None)
        if not preview:
            return None
        return {
            "row_count": preview.row_count,
            "preview_bytes": preview.preview_bytes,
            "severity_breakdown": preview.severity_breakdown,
            "category_breakdown": preview.category_breakdown,
            "schema_profile": preview.schema_profile,
        }


class PreviewRecordSerializer(serializers.Serializer):
    canonical_key = serializers.CharField()
    asset_urn = serializers.CharField()
    finding_title = serializers.CharField()
    finding_category = serializers.CharField()
    finding_severity = serializers.CharField()
    finding_status = serializers.CharField()
    first_seen_at = serializers.DateTimeField()
    last_seen_at = serializers.DateTimeField()
    location = serializers.DictField()


class PreviewResponseSerializer(serializers.Serializer):
    batch_id = serializers.UUIDField()
    row_count = serializers.IntegerField()
    records = PreviewRecordSerializer(many=True)


class ReplayDLQRequestSerializer(serializers.Serializer):
    tenant_id = serializers.UUIDField()
    dry_run = serializers.BooleanField(required=False, default=False)


class TenantIngestToggleSerializer(serializers.Serializer):
    tenant_id = serializers.UUIDField()
    enabled = serializers.BooleanField()


# --------------------------------------------------------------------------- #
# Utility helpers for views
# --------------------------------------------------------------------------- #


def sanitize_location(location: Dict[str, Any], masked_payload: Dict[str, Any]) -> Dict[str, Any]:
    """Merge original location details with masking results."""
    result = {k: v for k, v in location.items() if k not in {"snippet"}}
    result.update(masked_payload)
    return result


def flatten_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """
    Produce a simplified dict representation for Preview responses.
    """
    return {
        "canonical_key": record["canonical_key"],
        "asset_urn": record["asset_urn"],
        "finding_title": record["finding_title"],
        "finding_category": record["finding_category"],
        "finding_severity": record["finding_severity"],
        "finding_status": record["finding_status"],
        "first_seen_at": record["first_seen_at"],
        "last_seen_at": record["last_seen_at"],
        "location": record["finding_location"],
    }
