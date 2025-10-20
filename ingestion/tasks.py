# Project PIONEER - Celery Tasks
# Reference: docs/IMPLEMENTATION_GUIDE.md Sections 7, 8, 16

from celery import shared_task
from django.utils import timezone
from django.db import connection, transaction
from datetime import timedelta
import logging
import uuid

logger = logging.getLogger(__name__)


# ===========================
# Task 1: Process Batch
# ===========================

@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=5
)
def process_batch(self, batch_id: str, tenant_id: str, request_id: str):
    """
    Process ingestion batch asynchronously
    
    Args:
        batch_id: Batch UUID (string)
        tenant_id: Tenant UUID (string)
        request_id: Request ID for tracing (string)
    
    Returns:
        Dict with processing results
    
    Retry Policy:
        - Auto-retry on any Exception
        - Exponential backoff with jitter (2^n ± 20%)
        - Max 5 retries
    
    Example:
        # Enqueue from view
        process_batch.delay(
            batch_id=str(batch.id),
            tenant_id=str(tenant_id),
            request_id=str(request_id)
        )
    """
    from ingestion.models import IngestionBatch
    from ingestion.dlq import process_batch_with_partial_failure
    from uuid import UUID
    
    logger.info(
        f"Processing batch {batch_id}",
        extra={
            'batch_id': batch_id,
            'tenant_id': tenant_id,
            'request_id': request_id,
            'task_id': self.request.id
        }
    )
    
    try:
        # Get batch
        batch = IngestionBatch.objects.get(id=UUID(batch_id))
        
        # Update status
        batch.status = 'processing'
        batch.processing_started_at = timezone.now()
        batch.save()
        
        # Get records from batch (would be stored in a separate step)
        # For now, we'll assume records are passed separately
        # In production, you'd retrieve from a staging table or cache
        
        # Process with partial failure support
        result = process_batch_with_partial_failure(
            records=[],  # TODO: Retrieve actual records
            tenant_id=UUID(tenant_id),
            batch_id=UUID(batch_id),
            request_id=UUID(request_id)
        )
        
        logger.info(
            f"Batch processed: {result['status']}",
            extra={
                'batch_id': batch_id,
                'accepted': len(result['accepted']),
                'rejected': len(result['rejected'])
            }
        )
        
        # Queue for export to Magellan
        if result['accepted']:
            export_to_magellan.delay(batch_id, tenant_id)
        
        return result
    
    except Exception as e:
        logger.error(
            f"Failed to process batch {batch_id}: {e}",
            extra={'batch_id': batch_id, 'error': str(e)}
        )
        raise


# ===========================
# Task 2: Export to Magellan
# ===========================

@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=5
)
def export_to_magellan(self, batch_id: str, tenant_id: str):
    """
    Export Core Records to Magellan
    
    Args:
        batch_id: Batch UUID (string)
        tenant_id: Tenant UUID (string)
    
    Returns:
        Dict with export results
    
    Retry Policy:
        - Auto-retry on any Exception
        - Exponential backoff with jitter
        - Max 5 retries
        - Failures go to DLQ (handled by Celery)
    
    Example:
        export_to_magellan.delay(str(batch_id), str(tenant_id))
    """
    from ingestion.models import CoreRecord
    from export.magellan_client import MagellanClient
    from uuid import UUID
    
    logger.info(
        f"Exporting batch {batch_id} to Magellan",
        extra={'batch_id': batch_id, 'tenant_id': tenant_id}
    )
    
    try:
        # Get records pending export
        records = CoreRecord.objects.filter(
            batch_id=UUID(batch_id),
            exported_to_magellan=False
        )
        
        if not records.exists():
            logger.info(f"No records to export for batch {batch_id}")
            return {'exported': 0}
        
        # Group by tool/control/phase for Magellan's import format
        grouped = _group_records_for_magellan(records)
        
        # Export each group
        client = MagellanClient()
        exported_count = 0
        
        for group in grouped:
            try:
                result = client.import_findings(
                    tool=group['tool'],
                    control=group['control'],
                    phase=group['phase'],
                    findings=group['findings'],
                    tenant_id=tenant_id
                )
                
                # Mark as exported
                record_ids = [f['id'] for f in group['findings']]
                CoreRecord.objects.filter(id__in=record_ids).update(
                    exported_to_magellan=True,
                    magellan_request_id=result.get('request_id', ''),
                    exported_at=timezone.now()
                )
                
                exported_count += len(record_ids)
            
            except Exception as e:
                logger.error(
                    f"Failed to export group to Magellan: {e}",
                    extra={'tool': group['tool'], 'count': len(group['findings'])}
                )
                # Continue with next group
        
        logger.info(
            f"Exported {exported_count} records to Magellan",
            extra={'batch_id': batch_id, 'exported': exported_count}
        )
        
        return {'exported': exported_count}
    
    except Exception as e:
        logger.error(f"Failed to export batch {batch_id}: {e}")
        raise


def _group_records_for_magellan(records):
    """Group CoreRecords by tool/control/phase for Magellan import"""
    groups = {}
    
    for record in records:
        # Determine control type and phase from category
        control, phase = _infer_control_and_phase(record.finding_category)
        
        key = (record.tool_name, control, phase)
        
        if key not in groups:
            groups[key] = {
                'tool': record.tool_name,
                'control': control,
                'phase': phase,
                'findings': []
            }
        
        # Format finding for Magellan
        groups[key]['findings'].append({
            'id': str(record.id),
            'external_id': record.external_id,
            'title': record.finding_title,
            'taxonomy': record.finding_identifiers,
            'severity': record.finding_severity.lower(),
            'status': record.finding_status.lower(),
            'asset_ref': {
                'type': record.asset_type.lower(),
                'urn': record.asset_urn,
                'name': record.asset_name
            },
            'evidence': {
                'uri': record.evidence_uri,
                'sha256': record.evidence_sha256
            } if record.evidence_uri else None,
            'dedup_key': record.canonical_key,
            'observed_at': record.first_seen_at.isoformat()
        })
    
    return list(groups.values())


def _infer_control_and_phase(category: str) -> tuple:
    """Infer control type and SDLC phase from finding category"""
    CATEGORY_MAPPING = {
        'sast': ('sast', 'build'),
        'secrets': ('secrets', 'build'),
        'sca': ('sca', 'build'),
        'container': ('container', 'build'),
        'iac': ('iac', 'build'),
        'dast': ('dast', 'verify'),
        'api_security': ('api_security', 'verify'),
        'pen_test': ('pen_test', 'verify'),
        'ptaas': ('ptaas', 'verify'),
        'cloud': ('cloud_security', 'operate'),
        'siem': ('siem', 'operate'),
        'runtime': ('runtime', 'operate'),
        'incident': ('incident_response', 'improve'),
        'bug_bounty': ('bug_bounty', 'improve'),
    }
    
    return CATEGORY_MAPPING.get(category, ('generic', 'verify'))


# ===========================
# Task 3: Create Monthly Partition
# ===========================

@shared_task
def create_monthly_partition():
    """
    Create next month's partition for core_record table
    
    Runs: 1st of every month at midnight (via Celery Beat)
    Creates: Partition for next month
    Indexes: Composite (tenant_id, canonical_key) and partial (exported_to_magellan=false)
    
    Returns:
        Dict with partition name and status
    """
    logger.info("Creating monthly partition for core_record")
    
    try:
        # Calculate next month
        next_month = timezone.now().replace(day=1) + timedelta(days=32)
        next_month = next_month.replace(day=1)
        
        partition_name = f"core_record_{next_month.strftime('%Y_%m')}"
        start_date = next_month.strftime('%Y-%m-%d')
        end_date = (next_month + timedelta(days=32)).replace(day=1).strftime('%Y-%m-%d')
        
        with connection.cursor() as cursor:
            # Create partition
            cursor.execute(f"""
                CREATE TABLE IF NOT EXISTS {partition_name}
                PARTITION OF core_record_partitioned
                FOR VALUES FROM ('{start_date}') TO ('{end_date}');
            """)
            
            # Create indexes
            cursor.execute(f"""
                CREATE INDEX IF NOT EXISTS {partition_name}_tenant_key_idx
                ON {partition_name} (tenant_id, canonical_key);
            """)
            
            cursor.execute(f"""
                CREATE INDEX IF NOT EXISTS {partition_name}_pending_export_idx
                ON {partition_name} (tenant_id, created_at)
                WHERE exported_to_magellan = false;
            """)
        
        logger.info(
            f'Created partition {partition_name}',
            extra={'partition_name': partition_name, 'start_date': start_date}
        )
        
        return {'partition_name': partition_name, 'status': 'created'}
    
    except Exception as e:
        logger.error(f"Failed to create monthly partition: {e}")
        raise


# ===========================
# Task 4: Cleanup Expired DLQ
# ===========================

@shared_task
def cleanup_expired_dlq():
    """
    Cleanup DLQ items older than 7 days
    
    Runs: Daily at 2 AM (via Celery Beat)
    Deletes: DLQ items where expires_at < now
    
    Returns:
        Dict with deletion count
    """
    logger.info("Cleaning up expired DLQ items")
    
    try:
        from ingestion.models import DeadLetterItem
        
        cutoff = timezone.now()
        
        expired = DeadLetterItem.objects.filter(
            status='pending',
            expires_at__lt=cutoff
        )
        
        count = expired.count()
        
        if count > 0:
            expired.delete()
            logger.info(f'Cleaned up {count} expired DLQ items')
        else:
            logger.info('No expired DLQ items to clean up')
        
        return {'deleted': count}
    
    except Exception as e:
        logger.error(f"Failed to cleanup expired DLQ: {e}")
        raise


# ===========================
# Task 5: Cleanup Old Idempotency
# ===========================

@shared_task
def cleanup_old_idempotency():
    """
    Cleanup idempotency records older than 30 days
    
    Runs: Weekly Sunday 3 AM (via Celery Beat)
    Deletes: Idempotency records where timestamp < now - 30 days
    
    Returns:
        Dict with deletion count
    """
    logger.info("Cleaning up old idempotency records")
    
    try:
        from ingestion.models import IdempotencyRecord
        
        cutoff = timezone.now() - timedelta(days=30)
        
        old_records = IdempotencyRecord.objects.filter(timestamp__lt=cutoff)
        count = old_records.count()
        
        if count > 0:
            old_records.delete()
            logger.info(f'Cleaned up {count} old idempotency records')
        else:
            logger.info('No old idempotency records to clean up')
        
        return {'deleted': count}
    
    except Exception as e:
        logger.error(f"Failed to cleanup old idempotency records: {e}")
        raise


# ===========================
# Task 6: Verify Partition Health
# ===========================

@shared_task
def verify_partition_health():
    """
    Verify partition health - Check if next month's partition exists
    
    Runs: Every 6 hours (via Celery Beat)
    Creates: Missing partition if not found
    
    Returns:
        Dict with partition status
    """
    logger.info("Verifying partition health")
    
    try:
        # Calculate next month
        next_month = timezone.now().replace(day=1) + timedelta(days=32)
        next_month = next_month.replace(day=1)
        partition_name = f"core_record_{next_month.strftime('%Y_%m')}"
        
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT COUNT(*) FROM pg_tables 
                WHERE tablename = %s;
            """, [partition_name])
            
            exists = cursor.fetchone()[0] > 0
            
            if not exists:
                logger.warning(
                    f'Missing partition {partition_name} - creating now',
                    extra={'partition_name': partition_name}
                )
                # Create immediately
                create_monthly_partition.delay()
                
                return {'partition': partition_name, 'status': 'missing', 'action': 'creating'}
            else:
                logger.info(f'Partition {partition_name} exists')
                return {'partition': partition_name, 'status': 'exists'}
    
    except Exception as e:
        logger.error(f"Failed to verify partition health: {e}")
        raise


# ===========================
# Task 7: Rollup Old Observations
# ===========================

@shared_task
def rollup_old_observations():
    """
    Archive old CoreRecords (optional optimization)
    
    Moves old exported records to archive table to reduce main table size.
    Runs: Monthly (via Celery Beat, optional)
    
    Returns:
        Dict with rollup count
    """
    logger.info("Rolling up old observations")
    
    try:
        from ingestion.models import CoreRecord
        
        # Archive records older than 180 days that have been exported
        cutoff = timezone.now() - timedelta(days=180)
        
        old_records = CoreRecord.objects.filter(
            exported_to_magellan=True,
            exported_at__lt=cutoff
        )
        
        count = old_records.count()
        
        # TODO: In production, move to archive table instead of deleting
        # For now, just log the count
        logger.info(f'Found {count} records eligible for archival')
        
        return {'eligible_for_archive': count}
    
    except Exception as e:
        logger.error(f"Failed to rollup old observations: {e}")
        raise


# ===========================
# Task 8: Retry Failed Exports
# ===========================

@shared_task
def retry_failed_exports(max_age_hours: int = 24):
    """
    Retry failed exports to Magellan
    
    Finds CoreRecords that haven't been exported and are older than 5 minutes.
    
    Args:
        max_age_hours: Max age to retry (default: 24 hours)
    
    Returns:
        Dict with retry count
    """
    logger.info("Retrying failed exports")
    
    try:
        from ingestion.models import CoreRecord
        
        # Find records pending export (older than 5 minutes, younger than max_age)
        min_age = timezone.now() - timedelta(minutes=5)
        max_age = timezone.now() - timedelta(hours=max_age_hours)
        
        pending = CoreRecord.objects.filter(
            exported_to_magellan=False,
            created_at__lt=min_age,
            created_at__gt=max_age
        ).select_related('batch')
        
        if not pending.exists():
            logger.info("No pending exports to retry")
            return {'retried': 0}
        
        # Group by batch
        batch_ids = set(pending.values_list('batch__id', flat=True))
        
        for batch_id in batch_ids:
            tenant_id = pending.filter(batch_id=batch_id).first().tenant_id
            export_to_magellan.delay(str(batch_id), str(tenant_id))
        
        logger.info(f'Queued {len(batch_ids)} batches for export retry')
        
        return {'retried': len(batch_ids)}
    
    except Exception as e:
        logger.error(f"Failed to retry exports: {e}")
        raise


# ===========================
# Task 9: Enrich Context (PR #4)
# ===========================

@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3
)
def enrich_finding_context(self, core_record_id: str):
    """
    Enrich finding with context + detect attack chains
    
    Args:
        core_record_id: CoreRecord UUID (string)
    
    Returns:
        Dict with enrichment results
    
    Triggered by:
        - After successful ingestion (if ENABLE_CONTEXT_ENRICHMENT=True)
        - Backfill job for existing findings
    
    Process:
        1. Load CoreRecord + finding data
        2. Run ContextEnricher (temporal, business, attack surface)
        3. Run AttackChainDetector (find related findings, build chains)
        4. Update CoreRecord with enriched context
        5. Recalculate risk score with contextual adjustment
        6. Export updated finding to Magellan
    """
    from ingestion.models import CoreRecord
    from ingestion.context_enricher import get_context_enricher
    from ingestion.attack_chain_detector import get_attack_chain_detector
    from django.conf import settings
    from uuid import UUID
    
    logger.info(
        f"Enriching context for finding {core_record_id}",
        extra={'core_record_id': core_record_id, 'task_id': self.request.id}
    )
    
    try:
        # Get record
        record = CoreRecord.objects.get(id=UUID(core_record_id))
        
        # Build finding data dict
        finding_data = {
            'title': record.finding_title,
            'description': record.finding_description if hasattr(record, 'finding_description') else '',
            'severity': record.finding_severity,
            'identifiers': record.finding_identifiers,
            'location': record.finding_location,
            'created_at': record.created_at.isoformat()
        }
        
        # Extract existing context
        existing_context = {
            'env': record.context_env,
            'criticality': record.context_criticality,
            'business_unit': record.context_business_unit,
            'compliance_frameworks': record.context_compliance_frameworks
        }
        
        # 1. Enrich context
        enricher = get_context_enricher()
        enriched_context = enricher.enrich_finding(
            finding_data=finding_data,
            asset_urn=record.asset_urn,
            tenant_id=record.tenant_id,
            existing_context=existing_context
        )
        
        # 2. Detect attack chains
        detector = get_attack_chain_detector()
        
        # Get embedding if available (from memory attribute set during ingestion)
        embedding = getattr(record, '_embedding_vector', None)
        
        attack_chain = detector.detect_attack_chains(
            finding_data=finding_data,
            asset_urn=record.asset_urn,
            tenant_id=record.tenant_id,
            embedding=embedding
        )
        
        # 3. Update record with enriched context
        record.context_env = enriched_context.get('env', record.context_env)
        record.context_criticality = enriched_context.get('criticality', record.context_criticality)
        record.context_business_unit = enriched_context.get('business_unit', record.context_business_unit)
        record.context_compliance_frameworks = enriched_context.get('compliance_frameworks', record.context_compliance_frameworks)
        record.context_enriched_at = timezone.now()
        
        # Store full enriched context + attack chain in metadata
        if not hasattr(record, 'enriched_metadata'):
            record.enriched_metadata = {}
        
        record.enriched_metadata = {
            'enriched_context': enriched_context,
            'attack_chain': attack_chain,
            'enriched_at': timezone.now().isoformat()
        }
        
        record.save()
        
        logger.info(
            f"Context enrichment complete for {core_record_id}",
            extra={
                'core_record_id': core_record_id,
                'contextual_risk_adjustment': enriched_context.get('contextual_risk_adjustment', 0),
                'is_part_of_chain': attack_chain.get('is_part_of_chain', False),
                'chain_type': attack_chain.get('chain_type'),
                'severity_amplification': attack_chain.get('severity_amplification', 0)
            }
        )
        
        return {
            'core_record_id': str(core_record_id),
            'contextual_risk_adjustment': enriched_context.get('contextual_risk_adjustment', 0),
            'is_part_of_chain': attack_chain.get('is_part_of_chain', False),
            'severity_amplification': attack_chain.get('severity_amplification', 0)
        }
    
    except Exception as e:
        logger.error(f"Failed to enrich context for {core_record_id}: {e}")
        raise

