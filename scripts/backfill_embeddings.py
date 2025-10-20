#!/usr/bin/env python3
# Project PIONEER - Backfill Embeddings
# Reference: Semantic + Contextual Intelligence Plan, PR #6

"""
Backfill embeddings for existing findings

Usage:
    python scripts/backfill_embeddings.py --tenant-id <uuid> --batch-size 1000

Features:
- Priority queue (critical assets first)
- Adaptive rate limiting (based on system load)
- Progress tracking
- Pause/resume support
- Circuit breaker for downstream dependencies

Strategy:
=========
1. Query findings without embeddings
2. Prioritize by:
   - Criticality (5 → 1)
   - Environment (prod → staging → dev)
   - Open status (open → closed)
3. Batch process (1k per batch)
4. Monitor system load
5. Adaptive throttling

Safeguards:
===========
- Max concurrency: 4 workers
- CPU threshold: <80% (pause if exceeded)
- Memory threshold: <90% (pause if exceeded)
- Neo4j index state: ONLINE (required)
- Backlog cap: 50k (pause new scans if exceeded)
"""

import sys
import time
import logging
import psutil
import argparse
from typing import List, Dict, Any
from uuid import UUID
from pathlib import Path
from datetime import datetime, timedelta

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

import django
django.setup()

from ingestion.models import CoreRecord
from ingestion.semantic_engine import get_semantic_engine
from ingestion.tasks import enrich_finding_context
from django.core.cache import cache
from django.db.models import Q

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class EmbeddingBackfiller:
    """Backfill embeddings with adaptive rate limiting"""
    
    def __init__(
        self,
        tenant_id: UUID,
        batch_size: int = 1000,
        max_workers: int = 4,
        cpu_threshold: float = 0.80,
        memory_threshold: float = 0.90
    ):
        self.tenant_id = tenant_id
        self.batch_size = batch_size
        self.max_workers = max_workers
        self.cpu_threshold = cpu_threshold
        self.memory_threshold = memory_threshold
        
        self.processed_count = 0
        self.skipped_count = 0
        self.error_count = 0
        
        # Load progress from cache
        progress_key = f'backfill_progress:{tenant_id}'
        self.last_id = cache.get(progress_key)
    
    def check_system_health(self) -> Dict[str, Any]:
        """
        Check system health before processing
        
        Returns:
            Dict with health status and metrics
        """
        cpu_percent = psutil.cpu_percent(interval=1)
        memory = psutil.virtual_memory()
        memory_percent = memory.percent / 100
        
        # Check Neo4j index state
        index_state = cache.get('vector_index_state', 'unknown')
        
        # Check embedding backlog
        backlog = cache.get('embedding_jobs_backlog', 0)
        
        healthy = (
            cpu_percent < self.cpu_threshold * 100 and
            memory_percent < self.memory_threshold and
            index_state == 'ONLINE' and
            backlog < 50000
        )
        
        return {
            'healthy': healthy,
            'cpu_percent': cpu_percent,
            'memory_percent': memory_percent * 100,
            'index_state': index_state,
            'backlog': backlog,
            'reasons': self._get_unhealthy_reasons(
                cpu_percent,
                memory_percent,
                index_state,
                backlog
            )
        }
    
    def _get_unhealthy_reasons(
        self,
        cpu_percent: float,
        memory_percent: float,
        index_state: str,
        backlog: int
    ) -> List[str]:
        """Get list of reasons system is unhealthy"""
        reasons = []
        
        if cpu_percent >= self.cpu_threshold * 100:
            reasons.append(f"CPU: {cpu_percent:.1f}% (threshold: {self.cpu_threshold*100:.1f}%)")
        
        if memory_percent >= self.memory_threshold:
            reasons.append(f"Memory: {memory_percent*100:.1f}% (threshold: {self.memory_threshold*100:.1f}%)")
        
        if index_state != 'ONLINE':
            reasons.append(f"Neo4j index: {index_state} (required: ONLINE)")
        
        if backlog >= 50000:
            reasons.append(f"Backlog: {backlog} (max: 50,000)")
        
        return reasons
    
    def query_candidates(self, limit: int) -> List[CoreRecord]:
        """
        Query findings needing embeddings (priority order)
        
        Priority:
        1. Criticality (5 → 1)
        2. Environment (prod → staging → dev)
        3. Status (open → closed)
        4. Created date (recent first)
        
        Returns:
            List of CoreRecord objects
        """
        query = CoreRecord.objects.filter(
            tenant_id=self.tenant_id,
            embedding_hash__isnull=True  # No embedding yet
        )
        
        # Resume from last processed
        if self.last_id:
            query = query.filter(id__gt=self.last_id)
        
        # Order by priority
        query = query.order_by(
            '-context_criticality',  # Higher criticality first
            '-context_env',          # prod > staging > dev
            '-finding_status',       # open > closed
            '-created_at'            # Recent first
        )
        
        return list(query[:limit])
    
    def process_batch(self, records: List[CoreRecord]) -> Dict[str, int]:
        """
        Process a batch of records
        
        Returns:
            Dict with counts (processed, skipped, errors)
        """
        engine = get_semantic_engine()
        
        processed = 0
        skipped = 0
        errors = 0
        
        for record in records:
            try:
                # Build finding data
                finding_data = {
                    'title': record.finding_title,
                    'description': getattr(record, 'finding_description', ''),
                    'location': record.finding_location,
                    'tenant': {'id': str(record.tenant_id)}
                }
                
                # Preprocess and generate embedding
                preprocessed = engine.preprocess_for_embedding(finding_data)
                embedding_meta = engine.generate_embedding(preprocessed)
                
                # Update record
                record.embedding_hash = embedding_meta['embedding_hash']
                record.embedding_version = embedding_meta['embedding_version']
                record.text_fingerprint = embedding_meta['text_fingerprint']
                record.embedding_source = embedding_meta.get('embedding_source', 'pioneer')
                record.semantic_pipeline_version = embedding_meta.get('semantic_pipeline_version', 'sem:v1.0.0')
                
                # Store full embedding in memory for export
                record._embedding_vector = embedding_meta['embedding']
                
                record.save()
                
                # Queue context enrichment
                enrich_finding_context.delay(str(record.id))
                
                processed += 1
                self.last_id = record.id
                
            except Exception as e:
                logger.error(f"Failed to process record {record.id}: {e}")
                errors += 1
        
        return {
            'processed': processed,
            'skipped': skipped,
            'errors': errors
        }
    
    def save_progress(self):
        """Save progress to cache"""
        if self.last_id:
            progress_key = f'backfill_progress:{self.tenant_id}'
            cache.set(progress_key, self.last_id, timeout=None)
    
    def run_backfill(self):
        """
        Run backfill with adaptive rate limiting
        
        Process:
        1. Check system health
        2. If healthy, process batch
        3. If unhealthy, wait and retry
        4. Save progress periodically
        5. Repeat until complete
        """
        logger.info(f"Starting embedding backfill for tenant {self.tenant_id}")
        logger.info(f"Batch size: {self.batch_size}, Max workers: {self.max_workers}")
        
        start_time = time.time()
        
        while True:
            # Check system health
            health = self.check_system_health()
            
            if not health['healthy']:
                logger.warning(f"System unhealthy, pausing: {health['reasons']}")
                logger.info(f"Waiting 60s before retry...")
                time.sleep(60)
                continue
            
            # Query candidates
            candidates = self.query_candidates(self.batch_size)
            
            if not candidates:
                logger.info("No more candidates to process")
                break
            
            logger.info(f"Processing batch of {len(candidates)} records...")
            
            # Process batch
            result = self.process_batch(candidates)
            
            self.processed_count += result['processed']
            self.skipped_count += result['skipped']
            self.error_count += result['errors']
            
            # Save progress
            self.save_progress()
            
            # Log progress
            elapsed = time.time() - start_time
            rate = self.processed_count / elapsed if elapsed > 0 else 0
            
            logger.info(
                f"Progress: {self.processed_count} processed, "
                f"{self.error_count} errors "
                f"({rate:.1f} records/sec)"
            )
            
            # Adaptive throttle (slow down if system under load)
            if health['cpu_percent'] > 70:
                logger.info("High CPU, throttling...")
                time.sleep(5)
            elif health['backlog'] > 10000:
                logger.info("High backlog, throttling...")
                time.sleep(10)
            else:
                time.sleep(1)  # Normal throttle
        
        # Final summary
        elapsed = time.time() - start_time
        logger.info(f"\nBackfill complete!")
        logger.info(f"  Processed: {self.processed_count}")
        logger.info(f"  Errors: {self.error_count}")
        logger.info(f"  Duration: {elapsed/60:.1f} minutes")
        logger.info(f"  Rate: {self.processed_count/elapsed:.1f} records/sec")


def main():
    parser = argparse.ArgumentParser(description='Backfill embeddings for existing findings')
    parser.add_argument('--tenant-id', required=True, help='Tenant UUID')
    parser.add_argument('--batch-size', type=int, default=1000, help='Batch size')
    parser.add_argument('--max-workers', type=int, default=4, help='Max concurrent workers')
    parser.add_argument('--cpu-threshold', type=float, default=0.80, help='CPU threshold (0-1)')
    parser.add_argument('--memory-threshold', type=float, default=0.90, help='Memory threshold (0-1)')
    
    args = parser.parse_args()
    
    # Create backfiller
    backfiller = EmbeddingBackfiller(
        tenant_id=UUID(args.tenant_id),
        batch_size=args.batch_size,
        max_workers=args.max_workers,
        cpu_threshold=args.cpu_threshold,
        memory_threshold=args.memory_threshold
    )
    
    # Run backfill
    backfiller.run_backfill()


if __name__ == '__main__':
    main()

