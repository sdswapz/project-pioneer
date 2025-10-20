# Project PIONEER - Backpressure Manager
# Reference: docs/IMPLEMENTATION_GUIDE.md Section 7 (lines 1054-1101)

from typing import Tuple
from django.core.cache import cache
from uuid import UUID


# Configuration
MAX_QUEUE_DEPTH = 10_000  # Maximum Celery queue depth before backpressure


class BackpressureManager:
    """
    Monitor queue health and enforce limits
    
    Provides backpressure mechanisms to prevent system overload:
    1. Queue depth monitoring (Celery reserved tasks)
    2. Tenant-scoped circuit breaker (feature flag)
    3. Global ingestion toggle
    
    When queue depth exceeds MAX_QUEUE_DEPTH:
    - Return 503 Service Unavailable
    - Include Retry-After header with estimate
    - Log warning with queue metrics
    """
    
    @staticmethod
    def check_queue_health() -> Tuple[bool, int, int]:
        """
        Check Celery queue health
        
        Returns:
            Tuple of (healthy, queue_depth, retry_after_seconds)
            - healthy: True if queue depth < MAX_QUEUE_DEPTH
            - queue_depth: Current number of reserved tasks
            - retry_after_seconds: Suggested retry delay (0 if healthy)
        
        Example:
            healthy, depth, retry_after = BackpressureManager.check_queue_health()
            if not healthy:
                return Response(
                    {'error': 'SERVICE_UNAVAILABLE', 'queue_depth': depth},
                    status=503,
                    headers={'Retry-After': str(retry_after)}
                )
        """
        try:
            from celery import current_app
            
            # Inspect Celery workers
            inspect = current_app.control.inspect()
            reserved = inspect.reserved()
            
            if not reserved:
                # No workers available or empty queue
                return True, 0, 0
            
            # Calculate total queue depth across all workers
            queue_depth = sum(len(tasks) for tasks in reserved.values())
            
            if queue_depth >= MAX_QUEUE_DEPTH:
                # Queue is full - apply backpressure
                # Estimate: ~0.1 seconds per task, convert to minutes, round up
                retry_after = int((queue_depth * 0.1 / 60) * 60)  # Round to nearest minute
                retry_after = max(60, retry_after)  # At least 1 minute
                
                return False, queue_depth, retry_after
            
            # Queue is healthy
            return True, queue_depth, 0
        
        except Exception as e:
            # If we can't check queue health, assume healthy (fail open)
            # Log the error but don't block requests
            import logging
            logger = logging.getLogger(__name__)
            logger.warning(f"Failed to check queue health: {e}")
            return True, 0, 0
    
    @staticmethod
    def is_ingestion_enabled(tenant_id: UUID) -> bool:
        """
        Check if ingestion is enabled for tenant
        
        Checks two feature flags:
        1. Global flag: global:ingest_enabled
        2. Tenant flag: tenant:{tenant_id}:ingest_enabled
        
        Both must be true (or not set) for ingestion to be enabled.
        
        Args:
            tenant_id: Tenant UUID
        
        Returns:
            True if ingestion is enabled, False otherwise
        
        Example:
            if not BackpressureManager.is_ingestion_enabled(tenant_id):
                return Response(
                    {'error': 'INGESTION_DISABLED', 'tenant_id': str(tenant_id)},
                    status=503
                )
        
        Usage (to disable):
            # Disable globally
            cache.set('global:ingest_enabled', 'false', timeout=None)
            
            # Disable for specific tenant
            cache.set(f'tenant:{tenant_id}:ingest_enabled', 'false', timeout=3600)
        """
        try:
            # Check global flag
            global_flag = cache.get('global:ingest_enabled')
            if global_flag == 'false':
                return False
            
            # Check tenant flag
            tenant_flag = cache.get(f'tenant:{tenant_id}:ingest_enabled')
            if tenant_flag == 'false':
                return False
            
            # Default: enabled
            return True
        
        except Exception as e:
            # If we can't check flags, assume enabled (fail open)
            import logging
            logger = logging.getLogger(__name__)
            logger.warning(f"Failed to check ingestion flags: {e}")
            return True
    
    @staticmethod
    def disable_ingestion_for_tenant(tenant_id: UUID, reason: str, duration_seconds: int = 3600):
        """
        Disable ingestion for a specific tenant (circuit breaker)
        
        Args:
            tenant_id: Tenant UUID
            reason: Reason for disabling (for logging/audit)
            duration_seconds: How long to disable (default: 1 hour)
        
        Example:
            BackpressureManager.disable_ingestion_for_tenant(
                tenant_id,
                reason="Queue overload - too many requests",
                duration_seconds=1800  # 30 minutes
            )
        """
        import logging
        logger = logging.getLogger(__name__)
        
        cache.set(
            f'tenant:{tenant_id}:ingest_enabled',
            'false',
            timeout=duration_seconds
        )
        
        logger.warning(
            f"Disabled ingestion for tenant {tenant_id} for {duration_seconds}s: {reason}"
        )
    
    @staticmethod
    def enable_ingestion_for_tenant(tenant_id: UUID):
        """
        Re-enable ingestion for a specific tenant
        
        Args:
            tenant_id: Tenant UUID
        
        Example:
            BackpressureManager.enable_ingestion_for_tenant(tenant_id)
        """
        import logging
        logger = logging.getLogger(__name__)
        
        cache.delete(f'tenant:{tenant_id}:ingest_enabled')
        
        logger.info(f"Re-enabled ingestion for tenant {tenant_id}")
    
    @staticmethod
    def get_queue_metrics() -> dict:
        """
        Get queue metrics for monitoring
        
        Returns:
            Dict with:
                - queue_depth: Current queue depth
                - max_queue_depth: Configured maximum
                - utilization_percent: Queue utilization %
                - healthy: Boolean health status
        
        Example (for metrics endpoint):
            metrics = BackpressureManager.get_queue_metrics()
            prometheus_client.Gauge('pioneer_queue_depth').set(metrics['queue_depth'])
        """
        healthy, queue_depth, _ = BackpressureManager.check_queue_health()
        
        utilization_percent = (queue_depth / MAX_QUEUE_DEPTH) * 100 if MAX_QUEUE_DEPTH > 0 else 0
        
        return {
            'queue_depth': queue_depth,
            'max_queue_depth': MAX_QUEUE_DEPTH,
            'utilization_percent': round(utilization_percent, 2),
            'healthy': healthy
        }

