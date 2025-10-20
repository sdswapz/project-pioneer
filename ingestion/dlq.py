# Project PIONEER - Dead-Letter Queue Handler
# Reference: docs/IMPLEMENTATION_GUIDE.md Section 7 (lines 1103-1150)

from typing import Dict, Any, List
from uuid import UUID
from django.utils import timezone
from datetime import timedelta
import hashlib
import logging

logger = logging.getLogger(__name__)


def send_to_dlq(
    record: Dict[str, Any],
    error: Exception,
    error_code: str,
    tenant_id: UUID,
    batch_id: UUID
) -> 'DeadLetterItem':
    """
    Send failed item to dead-letter queue
    
    Items are sent to DLQ after all retries are exhausted or on schema errors.
    DLQ items expire after 7 days (auto-cleanup via Celery beat task).
    
    Args:
        record: Original Core Record that failed
        error: Exception that caused failure
        error_code: Machine-readable error code (e.g., 'SCHEMA_VALIDATION_FAILED')
        tenant_id: Tenant UUID
        batch_id: Batch UUID
    
    Returns:
        Created DeadLetterItem
    
    Example:
        try:
            process_record(record)
        except ValidationError as e:
            send_to_dlq(
                record=record,
                error=e,
                error_code='SCHEMA_VALIDATION_FAILED',
                tenant_id=tenant_id,
                batch_id=batch_id
            )
    """
    from ingestion.models import DeadLetterItem
    
    dlq_item = DeadLetterItem.objects.create(
        tenant_id=tenant_id,
        batch_id=batch_id,
        original_record=record,
        error_code=error_code,
        error_message=str(error),
        status='pending',
        expires_at=timezone.now() + timedelta(days=7)
    )
    
    logger.warning(
        f"Sent item to DLQ: {dlq_item.id}",
        extra={
            'tenant_id': str(tenant_id),
            'batch_id': str(batch_id),
            'error_code': error_code,
            'dlq_id': str(dlq_item.id)
        }
    )
    
    return dlq_item


def process_batch_with_partial_failure(
    records: List[Dict[str, Any]],
    tenant_id: UUID,
    batch_id: UUID,
    request_id: UUID
) -> Dict[str, Any]:
    """
    Process batch with partial failure support
    
    Processes each record individually, collecting successes and failures.
    Failed items are sent to DLQ with appropriate error codes.
    
    Args:
        records: List of Core Record dicts
        tenant_id: Tenant UUID
        batch_id: Batch UUID
        request_id: Request ID for tracing
    
    Returns:
        Dict with:
            - accepted: List of successful record IDs
            - rejected: List of dicts with index, reason, error_code
            - status: 'completed', 'failed', or 'failed_partial'
    
    Example:
        result = process_batch_with_partial_failure(records, tenant_id, batch_id, request_id)
        
        if result['status'] == 'completed':
            # All records processed successfully
            return Response({'accepted': len(result['accepted'])}, status=202)
        elif result['status'] == 'failed_partial':
            # Some succeeded, some failed
            return Response({
                'accepted': len(result['accepted']),
                'rejected': result['rejected']
            }, status=207)  # Multi-Status
    """
    from ingestion.models import IngestionBatch, CoreRecord
    from django.core.exceptions import ValidationError
    from ingestion.canonical_keys import CanonicalKeyGenerator
    
    accepted = []
    rejected = []
    
    # Get batch
    batch = IngestionBatch.objects.get(id=batch_id)
    
    for idx, record in enumerate(records):
        try:
            # Validate record structure
            _validate_core_record(record)
            
            # Generate canonical key
            canonical_data = CanonicalKeyGenerator.generate(record)
            
            # Generate embedding (PR #2 integration)
            embedding_meta = _generate_embedding_with_retry(record)
            
            # Extract context dimensions
            context_data = _extract_contextual_dimensions(record)
            
            # Create CoreRecord
            core_record = CoreRecord.objects.create(
                batch=batch,
                tenant_id=tenant_id,
                schema_version=record.get('schema_version', 'v1'),
                
                # Deduplication
                canonical_key=canonical_data['canonical_key'],
                fingerprint=_generate_fingerprint(record),
                projection_hash=canonical_data['projection_hash'],
                canonical_projection=canonical_data['canonical_projection'],
                
                # Source
                external_id=record['external']['id'],
                connector_id=UUID(record['source']['connector_id']),
                tool_name=record['source']['tool'],
                tool_version=record['source']['version'],
                
                # Asset
                asset_type=record['asset']['type'],
                asset_urn=record['asset']['urn'],
                asset_name=record['asset'].get('name', ''),
                asset_metadata=record['asset'].get('metadata', {}),
                
                # Finding
                finding_category=record['finding']['category'],
                finding_title=record['finding']['title'],
                finding_identifiers=record['finding']['identifiers'],
                finding_severity=record['finding']['severity'],
                finding_status=record['finding']['status'],
                finding_location=record['finding']['location'],
                
                # Evidence
                evidence_uri=record['finding'].get('evidence', {}).get('uri', ''),
                evidence_sha256=record['finding'].get('evidence', {}).get('sha256', ''),
                
                # Semantic metadata (PR #2)
                embedding_hash=embedding_meta.get('embedding_hash', ''),
                embedding_version=embedding_meta.get('embedding_version', ''),
                text_fingerprint=embedding_meta.get('text_fingerprint', ''),
                embedding_source=embedding_meta.get('embedding_source', 'pioneer'),
                semantic_pipeline_version=embedding_meta.get('semantic_pipeline_version', 'sem:v1.0.0'),
                
                # Contextual dimensions (PR #2)
                context_env=context_data.get('env', ''),
                context_criticality=context_data.get('criticality', 3),
                context_business_unit=context_data.get('business_unit', ''),
                context_compliance_frameworks=context_data.get('compliance_frameworks', []),
                
                # Timestamps
                first_seen_at=record['external']['timestamp'],
                last_seen_at=record['external']['timestamp']
            )
            
            # Store full embedding for export (keep in memory only, not in DB)
            if 'embedding' in embedding_meta:
                core_record._embedding_vector = embedding_meta['embedding']
            
            accepted.append(str(core_record.id))
        
        except ValidationError as e:
            # Schema error - don't retry, send to DLQ
            rejected.append({
                'index': idx,
                'reason': str(e),
                'error_code': 'SCHEMA_VALIDATION_FAILED'
            })
            send_to_dlq(record, e, 'SCHEMA_VALIDATION_FAILED', tenant_id, batch_id)
        
        except KeyError as e:
            # Missing required field - schema error
            rejected.append({
                'index': idx,
                'reason': f'Missing required field: {e}',
                'error_code': 'SCHEMA_VALIDATION_FAILED'
            })
            send_to_dlq(record, e, 'SCHEMA_VALIDATION_FAILED', tenant_id, batch_id)
        
        except Exception as e:
            # Unexpected error - might be transient
            logger.error(f"Unexpected error processing record {idx}: {e}")
            rejected.append({
                'index': idx,
                'reason': str(e),
                'error_code': 'PROCESSING_ERROR'
            })
            # For transient errors, we'll retry via Celery (not DLQ immediately)
    
    # Update batch status
    if rejected and accepted:
        batch.status = 'failed_partial'
    elif not accepted:
        batch.status = 'failed'
    else:
        batch.status = 'completed'
    
    batch.accepted_items = len(accepted)
    batch.rejected_items = len(rejected)
    batch.completed_at = timezone.now()
    batch.save()
    
    return {
        'accepted': accepted,
        'rejected': rejected,
        'status': batch.status
    }


def _validate_core_record(record: Dict[str, Any]):
    """
    Validate Core Record structure
    
    Raises ValidationError if required fields are missing or invalid.
    
    Required fields:
    - source: connector, tool, version, connector_id, sync_id
    - external: id, timestamp
    - asset: type, urn
    - finding: category, title, identifiers, severity, status, location
    - tenant: id
    - lineage: batch_id
    """
    from django.core.exceptions import ValidationError
    
    required_sections = ['source', 'external', 'asset', 'finding', 'tenant', 'lineage']
    for section in required_sections:
        if section not in record:
            raise ValidationError(f"Missing required section: {section}")
    
    # Validate source
    source_fields = ['connector', 'tool', 'version', 'connector_id', 'sync_id']
    for field in source_fields:
        if field not in record['source']:
            raise ValidationError(f"Missing source.{field}")
    
    # Validate external
    if 'id' not in record['external'] or 'timestamp' not in record['external']:
        raise ValidationError("Missing external.id or external.timestamp")
    
    # Validate asset
    if 'type' not in record['asset'] or 'urn' not in record['asset']:
        raise ValidationError("Missing asset.type or asset.urn")
    
    # Validate finding
    finding_fields = ['category', 'title', 'identifiers', 'severity', 'status', 'location']
    for field in finding_fields:
        if field not in record['finding']:
            raise ValidationError(f"Missing finding.{field}")
    
    # Validate tenant
    if 'id' not in record['tenant']:
        raise ValidationError("Missing tenant.id")
    
    # Validate lineage
    if 'batch_id' not in record['lineage']:
        raise ValidationError("Missing lineage.batch_id")


def _generate_fingerprint(record: Dict[str, Any]) -> str:
    """
    Generate fingerprint (SHA256 of full record)
    
    This is different from projection_hash:
    - Fingerprint: Hash of entire record (all fields)
    - Projection Hash: Hash of canonical projection (selected fields only)
    
    Args:
        record: Core Record dict
    
    Returns:
        SHA256 hex digest
    """
    import json
    
    # Sort keys for deterministic hash
    canonical_json = json.dumps(record, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(canonical_json.encode('utf-8')).hexdigest()


def _generate_embedding_with_retry(record: Dict[str, Any]) -> Dict[str, Any]:
    """
    Generate embedding for finding with retry logic
    
    PR #2 Integration: Semantic Engine
    
    Args:
        record: Core Record dict
    
    Returns:
        Embedding metadata dict (embedding, hash, version, fingerprint)
        Empty dict on failure (fail gracefully - embeddings are optional)
    
    Metrics:
        - embedding_generation_total{status=success|cached|error}
        - semantic_inputs_bytes_total{tenant_id}
    """
    from django.conf import settings
    from ingestion.semantic_engine import get_semantic_engine, InputTooLargeError
    from ingestion.metrics import embedding_generation_total, semantic_inputs_bytes_total
    
    # Check if semantic features enabled
    if not getattr(settings, 'ENABLE_SEMANTIC_DEDUP', False):
        return {}
    
    try:
        engine = get_semantic_engine()
        
        # Preprocess finding (mask secrets, normalize)
        finding_data = {
            'title': record['finding']['title'],
            'description': record['finding'].get('description', ''),
            'location': record['finding']['location'],
            'tenant': record['tenant']
        }
        
        preprocessed_text = engine.preprocess_for_embedding(finding_data)
        
        # Track input bytes
        tenant_id = record['tenant'].get('id', 'unknown')
        semantic_inputs_bytes_total.labels(tenant_id=str(tenant_id)).inc(len(preprocessed_text))
        
        # Generate embedding
        embedding_meta = engine.generate_embedding(preprocessed_text)
        
        # Track success
        if embedding_meta.get('text_fingerprint') in ['cached']:  # Simplified check
            embedding_generation_total.labels(status='cached').inc()
        else:
            embedding_generation_total.labels(status='success').inc()
        
        return embedding_meta
    
    except InputTooLargeError as e:
        logger.warning(f"Input too large for embedding: {e}")
        embedding_generation_total.labels(status='input_too_large').inc()
        return {}
    
    except Exception as e:
        logger.error(f"Failed to generate embedding: {e}")
        embedding_generation_total.labels(status='error').inc()
        # Fail gracefully - embeddings are nice-to-have, not critical
        return {}


def _extract_contextual_dimensions(record: Dict[str, Any]) -> Dict[str, Any]:
    """
    Extract contextual dimensions from record
    
    PR #2 Integration: Contextual Intelligence
    
    Dimensions:
    - env: dev/staging/prod (from asset.metadata or asset.urn)
    - criticality: 1-5 (will be enriched from Magellan later)
    - business_unit: BU name (from asset.metadata)
    - compliance_frameworks: [SOC2, ISO27001] (from tenant metadata)
    
    Args:
        record: Core Record dict
    
    Returns:
        Dict with context dimensions
    """
    context = {
        'env': 'unknown',
        'criticality': 3,  # Default: medium
        'business_unit': '',
        'compliance_frameworks': []
    }
    
    # Extract environment from asset metadata or URN
    asset_meta = record['asset'].get('metadata', {})
    asset_urn = record['asset'].get('urn', '')
    
    # Try asset metadata first
    if 'environment' in asset_meta:
        context['env'] = asset_meta['environment']
    elif 'env' in asset_meta:
        context['env'] = asset_meta['env']
    else:
        # Infer from URN (e.g., arn:aws:...:prod:...)
        if ':prod:' in asset_urn or '/prod/' in asset_urn:
            context['env'] = 'prod'
        elif ':staging:' in asset_urn or '/staging/' in asset_urn:
            context['env'] = 'staging'
        elif ':dev:' in asset_urn or '/dev/' in asset_urn:
            context['env'] = 'dev'
    
    # Extract business unit
    if 'business_unit' in asset_meta:
        context['business_unit'] = asset_meta['business_unit']
    elif 'bu' in asset_meta:
        context['business_unit'] = asset_meta['bu']
    
    # Extract compliance frameworks (will be enriched from Magellan)
    # For now, just check tenant metadata
    tenant_meta = record.get('tenant', {}).get('metadata', {})
    if 'compliance_frameworks' in tenant_meta:
        context['compliance_frameworks'] = tenant_meta['compliance_frameworks']
    
    return context

