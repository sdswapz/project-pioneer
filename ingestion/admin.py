# Project PIONEER - Django Admin

from django.contrib import admin
from .models import (
    IngestionBatch,
    CoreRecord,
    Preview,
    DeadLetterItem,
    PIIBudgetTracker,
    IdempotencyRecord
)


@admin.register(IngestionBatch)
class IngestionBatchAdmin(admin.ModelAdmin):
    list_display = [
        'id', 'tenant_id', 'status', 'source_service',
        'received_items', 'accepted_items', 'rejected_items',
        'created_at'
    ]
    list_filter = ['status', 'source_service', 'created_at']
    search_fields = ['id', 'tenant_id', 'idempotency_key', 'source_connector_id']
    readonly_fields = ['id', 'created_at', 'processing_started_at', 'completed_at']
    
    fieldsets = (
        ('Identification', {
            'fields': ('id', 'tenant_id', 'workspace_id', 'project_id', 'request_id')
        }),
        ('Idempotency', {
            'fields': ('idempotency_key', 'body_hash')
        }),
        ('Source', {
            'fields': ('source_service', 'source_connector_id')
        }),
        ('Status', {
            'fields': ('status', 'received_items', 'accepted_items', 'rejected_items')
        }),
        ('Timestamps', {
            'fields': ('created_at', 'processing_started_at', 'completed_at')
        }),
    )


@admin.register(CoreRecord)
class CoreRecordAdmin(admin.ModelAdmin):
    list_display = [
        'id', 'tenant_id', 'finding_category', 'finding_severity',
        'finding_status', 'tool_name', 'exported_to_magellan', 'created_at'
    ]
    list_filter = [
        'finding_category', 'finding_severity', 'finding_status',
        'tool_name', 'asset_type', 'exported_to_magellan', 'created_at'
    ]
    search_fields = [
        'id', 'tenant_id', 'canonical_key', 'fingerprint',
        'finding_title', 'asset_urn', 'external_id'
    ]
    readonly_fields = ['id', 'created_at', 'first_seen_at', 'last_seen_at']
    
    fieldsets = (
        ('Identification', {
            'fields': ('id', 'batch', 'tenant_id', 'schema_version')
        }),
        ('Deduplication', {
            'fields': ('canonical_key', 'fingerprint', 'projection_hash', 'canonical_projection'),
            'classes': ('collapse',)
        }),
        ('Source', {
            'fields': ('external_id', 'connector_id', 'tool_name', 'tool_version')
        }),
        ('Asset', {
            'fields': ('asset_type', 'asset_urn', 'asset_name', 'asset_metadata'),
            'classes': ('collapse',)
        }),
        ('Finding', {
            'fields': (
                'finding_category', 'finding_title', 'finding_identifiers',
                'finding_severity', 'finding_status', 'finding_location'
            )
        }),
        ('Evidence', {
            'fields': ('evidence_uri', 'evidence_sha256'),
            'classes': ('collapse',)
        }),
        ('Export', {
            'fields': ('exported_to_magellan', 'magellan_finding_id', 'magellan_request_id', 'exported_at')
        }),
        ('Timestamps', {
            'fields': ('created_at', 'first_seen_at', 'last_seen_at')
        }),
    )


@admin.register(Preview)
class PreviewAdmin(admin.ModelAdmin):
    list_display = ['id', 'batch', 'tenant_id', 'row_count', 'preview_bytes', 'created_at']
    list_filter = ['created_at']
    search_fields = ['id', 'batch__id', 'tenant_id']
    readonly_fields = ['id', 'created_at']


@admin.register(DeadLetterItem)
class DeadLetterItemAdmin(admin.ModelAdmin):
    list_display = [
        'id', 'tenant_id', 'error_code', 'status',
        'retry_count', 'created_at', 'expires_at'
    ]
    list_filter = ['error_code', 'status', 'created_at']
    search_fields = ['id', 'tenant_id', 'batch_id', 'error_code', 'error_message']
    readonly_fields = ['id', 'created_at', 'expires_at']
    
    actions = ['mark_for_replay', 'mark_as_discarded']
    
    def mark_for_replay(self, request, queryset):
        """Mark selected DLQ items for replay"""
        count = queryset.update(status='pending', retry_count=0)
        self.message_user(request, f"{count} items marked for replay")
    mark_for_replay.short_description = "Mark selected items for replay"
    
    def mark_as_discarded(self, request, queryset):
        """Mark selected DLQ items as discarded"""
        count = queryset.update(status='discarded')
        self.message_user(request, f"{count} items discarded")
    mark_as_discarded.short_description = "Discard selected items"


@admin.register(PIIBudgetTracker)
class PIIBudgetTrackerAdmin(admin.ModelAdmin):
    list_display = [
        'tenant_id', 'month', 'pii_field_count', 'monthly_limit',
        'utilization_percent', 'updated_at'
    ]
    list_filter = ['month']
    search_fields = ['tenant_id']
    readonly_fields = ['created_at', 'updated_at', 'utilization_percent']
    
    def utilization_percent(self, obj):
        """Calculate budget utilization percentage"""
        return f"{(obj.pii_field_count / obj.monthly_limit * 100):.1f}%"
    utilization_percent.short_description = 'Utilization'


@admin.register(IdempotencyRecord)
class IdempotencyRecordAdmin(admin.ModelAdmin):
    list_display = [
        'tenant_id', 'idempotency_key', 'response_status',
        'batch_id', 'timestamp'
    ]
    list_filter = ['response_status', 'timestamp']
    search_fields = ['tenant_id', 'idempotency_key', 'request_id', 'batch_id']
    readonly_fields = ['timestamp']
    
    fieldsets = (
        ('Idempotency', {
            'fields': ('tenant_id', 'idempotency_key', 'body_hash')
        }),
        ('Request', {
            'fields': ('request_id', 'timestamp')
        }),
        ('Cached Response', {
            'fields': ('response_status', 'response_body', 'batch_id')
        }),
    )

