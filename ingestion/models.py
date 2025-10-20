# Project PIONEER - Ingestion Models
# Reference: docs/IMPLEMENTATION_GUIDE.md Section 3 (lines 446-643)

import uuid
from django.db import models
from django.utils import timezone


# Base Model with UUID Primary Key
class UUIDModel(models.Model):
    """Abstract base model with UUID primary key"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    
    class Meta:
        abstract = True


# Schema Version
SCHEMA_VERSION = 'v1'


# ===========================
# Model 1: IngestionBatch
# ===========================

class IngestionBatch(UUIDModel):
    """
    Ingestion batch with idempotency tracking
    
    Tracks batches of Core Records from Hermes with double-hash idempotency:
    - idempotency_key: User-provided key (e.g., "hermes-sync-{sync_id}")
    - body_hash: SHA256 of canonical JSON body
    
    Status Flow: pending → processing → completed/failed/failed_partial
    """
    
    # Tenant scope
    tenant_id = models.UUIDField(db_index=True)
    workspace_id = models.UUIDField(null=True, blank=True)
    project_id = models.UUIDField(null=True, blank=True)
    
    # Idempotency (double-hash)
    idempotency_key = models.CharField(max_length=255)
    body_hash = models.CharField(max_length=64)  # SHA256 of canonical JSON
    
    # Source tracking
    source_service = models.CharField(max_length=64, default='hermes')
    source_connector_id = models.UUIDField(null=True, blank=True)
    
    # Batch status
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('processing', 'Processing'),
        ('completed', 'Completed'),
        ('failed', 'Failed'),
        ('failed_partial', 'Failed Partial'),
    ]
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default='pending')
    
    # Item counts
    received_items = models.IntegerField(default=0)
    accepted_items = models.IntegerField(default=0)
    rejected_items = models.IntegerField(default=0)
    
    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    processing_started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    
    # Request tracking
    request_id = models.UUIDField()
    
    class Meta:
        db_table = 'ingestion_batch'
        unique_together = [('tenant_id', 'idempotency_key')]
        indexes = [
            models.Index(fields=['tenant_id', '-created_at']),
            models.Index(fields=['status', '-created_at']),
            models.Index(fields=['source_connector_id', '-created_at']),
        ]
        ordering = ['-created_at']
    
    def __str__(self):
        return f"Batch {self.id} ({self.status}): {self.accepted_items}/{self.received_items} items"


# ===========================
# Model 2: CoreRecord
# ===========================

class CoreRecord(UUIDModel):
    """
    Normalized core record from any source
    
    Stores normalized security findings with triple deduplication approach:
    - canonical_key: Human-readable category-specific key
    - fingerprint: SHA256 of full record
    - projection_hash: SHA256 of canonical projection (field-order independent)
    
    Will be partitioned by created_at (monthly).
    """
    
    # Relationships
    batch = models.ForeignKey(IngestionBatch, on_delete=models.CASCADE, related_name='records')
    tenant_id = models.UUIDField(db_index=True)
    
    # Schema versioning
    schema_version = models.CharField(max_length=16, default=SCHEMA_VERSION)
    
    # Deduplication (triple approach)
    canonical_key = models.CharField(max_length=512)
    fingerprint = models.CharField(max_length=64)  # SHA256 of full record
    projection_hash = models.CharField(max_length=64)  # SHA256 of canonical projection
    canonical_projection = models.JSONField()  # For debugging drift
    
    # Source
    external_id = models.CharField(max_length=255)
    connector_id = models.UUIDField()
    tool_name = models.CharField(max_length=64)
    tool_version = models.CharField(max_length=32)
    
    # Asset
    ASSET_TYPE_CHOICES = [
        ('REPOSITORY', 'Repository'),
        ('SERVICE', 'Service'),
        ('HOST', 'Host'),
        ('IMAGE', 'Container Image'),
        ('CLOUD_RESOURCE', 'Cloud Resource'),
    ]
    asset_type = models.CharField(max_length=64, choices=ASSET_TYPE_CHOICES)
    asset_urn = models.CharField(max_length=512)
    asset_name = models.CharField(max_length=255)
    asset_metadata = models.JSONField(default=dict)
    
    # Finding
    CATEGORY_CHOICES = [
        ('sast', 'SAST'),
        ('sca', 'SCA'),
        ('dast', 'DAST'),
        ('secrets', 'Secrets'),
        ('cloud', 'Cloud'),
        ('container', 'Container'),
        ('api_security', 'API Security'),
        ('iac', 'IaC'),
        ('pen_test', 'Penetration Test'),
        ('ptaas', 'PTaaS'),
        ('siem', 'SIEM'),
        ('runtime', 'Runtime'),
        ('incident', 'Incident'),
        ('bug_bounty', 'Bug Bounty'),
    ]
    finding_category = models.CharField(max_length=64, choices=CATEGORY_CHOICES)
    finding_title = models.CharField(max_length=512)
    finding_identifiers = models.JSONField()  # {cwe: [], cve: [], rule_id: ""}
    
    SEVERITY_CHOICES = [
        ('CRITICAL', 'Critical'),
        ('HIGH', 'High'),
        ('MEDIUM', 'Medium'),
        ('LOW', 'Low'),
        ('INFO', 'Info'),
    ]
    finding_severity = models.CharField(max_length=32, choices=SEVERITY_CHOICES)
    
    STATUS_CHOICES = [
        ('OPEN', 'Open'),
        ('CLOSED', 'Closed'),
        ('FALSE_POSITIVE', 'False Positive'),
        ('ACCEPTED_RISK', 'Accepted Risk'),
    ]
    finding_status = models.CharField(max_length=32, choices=STATUS_CHOICES)
    finding_location = models.JSONField()  # {file, line, snippet_ref}
    
    # Evidence
    evidence_uri = models.CharField(max_length=1024, blank=True)
    evidence_sha256 = models.CharField(max_length=64, blank=True)
    
    # Export tracking
    exported_to_magellan = models.BooleanField(default=False, db_index=True)
    magellan_finding_id = models.UUIDField(null=True, blank=True)
    magellan_request_id = models.CharField(max_length=255, blank=True)
    exported_at = models.DateTimeField(null=True, blank=True)
    
    # Semantic metadata (lightweight - NO full vectors)
    embedding_hash = models.CharField(max_length=32, blank=True, db_index=True,
                                      help_text='SHA256 hash of embedding (first 32 chars)')
    embedding_version = models.CharField(max_length=64, blank=True,
                                         help_text='Model version: st/all-MiniLM-L6-v2@sha256:...')
    text_fingerprint = models.CharField(max_length=64, blank=True, db_index=True,
                                        help_text='SHA256 of normalized text')
    embedding_source = models.CharField(max_length=32, default='pioneer',
                                        help_text='Source of embedding generation')
    semantic_pipeline_version = models.CharField(max_length=16, default='sem:v1.0.0',
                                                 help_text='Semantic pipeline version')
    similarity_cluster_id = models.UUIDField(null=True, blank=True, db_index=True,
                                             help_text='Link to FindingCluster in Magellan')
    
    # Contextual dimensions
    context_env = models.CharField(max_length=32, blank=True,
                                   help_text='Environment: dev/staging/prod')
    context_criticality = models.IntegerField(default=3,
                                              help_text='Asset criticality from Magellan (1-5)')
    context_business_unit = models.CharField(max_length=128, blank=True,
                                             help_text='Business unit from CMDB')
    context_compliance_frameworks = models.JSONField(default=list,
                                                     help_text='Compliance frameworks: [SOC2, ISO27001]')
    context_enriched_at = models.DateTimeField(null=True, blank=True,
                                               help_text='When context was last enriched')
    
    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    first_seen_at = models.DateTimeField()
    last_seen_at = models.DateTimeField()
    
    class Meta:
        db_table = 'core_record'
        indexes = [
            # Deduplication lookups
            models.Index(fields=['tenant_id', 'canonical_key']),
            models.Index(fields=['tenant_id', 'fingerprint']),
            models.Index(fields=['canonical_key', 'projection_hash']),  # Drift detection
            
            # Export queries (partial index - would need raw SQL)
            models.Index(fields=['tenant_id', 'created_at'], name='idx_pending_export'),
            
            # Connector queries
            models.Index(fields=['connector_id', '-created_at']),
            
            # Category queries
            models.Index(fields=['finding_category', 'finding_severity']),
        ]
        ordering = ['-created_at']
    
    def __str__(self):
        return f"{self.finding_category.upper()}: {self.finding_title[:50]}"


# ===========================
# Model 3: Preview
# ===========================

class Preview(UUIDModel):
    """
    Batch preview with schema profile
    
    Stores redacted preview of first 200 items with schema profiling:
    - Row count, severity breakdown, category breakdown
    - Field types, null %, distinct count
    """
    
    # Relationships
    batch = models.OneToOneField(IngestionBatch, on_delete=models.CASCADE, related_name='preview')
    tenant_id = models.UUIDField(db_index=True)
    
    # Preview data (first 200 items, masked)
    preview_data = models.JSONField()
    row_count = models.IntegerField()
    
    # Schema profile
    schema_profile = models.JSONField()  # {fields, type_%, null_%, distinct_count}
    severity_breakdown = models.JSONField()
    category_breakdown = models.JSONField()
    
    # Size tracking
    preview_bytes = models.IntegerField()
    
    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'preview'
        indexes = [
            models.Index(fields=['tenant_id', '-created_at']),
        ]
    
    def __str__(self):
        return f"Preview for Batch {self.batch_id}: {self.row_count} items"


# ===========================
# Model 4: DeadLetterItem
# ===========================

class DeadLetterItem(UUIDModel):
    """
    Failed items after all retries
    
    Dead-letter queue for items that failed validation or processing.
    Retention: 7 days (cleanup via Celery beat task)
    """
    
    # Relationships
    tenant_id = models.UUIDField(db_index=True)
    batch_id = models.UUIDField()
    
    # Original record
    original_record = models.JSONField()
    
    # Error details
    error_code = models.CharField(max_length=64)
    error_message = models.TextField()
    
    # Status
    STATUS_CHOICES = [
        ('pending', 'Pending Review'),
        ('reprocessing', 'Reprocessing'),
        ('discarded', 'Discarded'),
        ('resolved', 'Resolved'),
    ]
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default='pending')
    
    # Retry tracking
    retry_count = models.IntegerField(default=0)
    
    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()  # +7 days
    
    class Meta:
        db_table = 'dead_letter_item'
        indexes = [
            models.Index(fields=['tenant_id', 'status', '-created_at']),
            models.Index(fields=['batch_id']),
            models.Index(fields=['expires_at']),  # For cleanup job
        ]
        ordering = ['-created_at']
    
    def save(self, *args, **kwargs):
        if not self.expires_at:
            self.expires_at = timezone.now() + timezone.timedelta(days=7)
        super().save(*args, **kwargs)
    
    def __str__(self):
        return f"DLQ Item {self.id}: {self.error_code} ({self.status})"


# ===========================
# Model 5: PIIBudgetTracker
# ===========================

class PIIBudgetTracker(models.Model):
    """
    Track PII field usage per tenant per month
    
    Enforces monthly budget on PII fields to prevent excessive storage.
    Default: 100,000 PII fields per tenant per month.
    """
    
    # Primary key (composite: tenant + month)
    tenant_id = models.UUIDField(db_index=True)
    month = models.DateField()  # First day of month
    
    # Budget tracking
    pii_field_count = models.IntegerField(default=0)
    monthly_limit = models.IntegerField(default=100_000)
    
    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'pii_budget_tracker'
        unique_together = [('tenant_id', 'month')]
        indexes = [
            models.Index(fields=['tenant_id', 'month']),
        ]
    
    def __str__(self):
        return f"PII Budget {self.tenant_id} {self.month}: {self.pii_field_count}/{self.monthly_limit}"
    
    def is_over_budget(self):
        """Check if tenant has exceeded their PII budget"""
        return self.pii_field_count >= self.monthly_limit
    
    def remaining_budget(self):
        """Calculate remaining PII field budget"""
        return max(0, self.monthly_limit - self.pii_field_count)


# ===========================
# Model 6: IdempotencyRecord
# ===========================

class IdempotencyRecord(models.Model):
    """
    Idempotency tracking with cached responses
    
    Stores (tenant_id, idempotency_key, body_hash) for replay detection.
    Retention: 30 days (cleanup via Celery beat task)
    """
    
    # Primary key (composite: tenant + idempotency_key)
    tenant_id = models.UUIDField(db_index=True)
    idempotency_key = models.CharField(max_length=255)
    body_hash = models.CharField(max_length=64)
    
    # Request tracking
    request_id = models.UUIDField()
    timestamp = models.DateTimeField(auto_now_add=True)
    
    # Cached response
    response_status = models.IntegerField()
    response_body = models.JSONField()
    batch_id = models.UUIDField(null=True, blank=True)
    
    class Meta:
        db_table = 'idempotency_record'
        unique_together = [('tenant_id', 'idempotency_key')]
        indexes = [
            models.Index(fields=['tenant_id', 'idempotency_key']),
            models.Index(fields=['timestamp']),  # For cleanup job
        ]
        ordering = ['-timestamp']
    
    def __str__(self):
        return f"Idempotency {self.tenant_id}: {self.idempotency_key[:30]}"

