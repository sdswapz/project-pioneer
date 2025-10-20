# Project PIONEER - Idempotency Service
# Reference: docs/IMPLEMENTATION_GUIDE.md Section 4 (lines 749-791)

import hashlib
import json
from typing import Dict, Any, Optional
from uuid import UUID


class IdempotencyConflictError(Exception):
    """
    Raised when same idempotency key is used with different body
    
    This indicates a client error - they're reusing keys across different requests.
    Should return 409 Conflict with details about the mismatch.
    """
    def __init__(self, existing_hash: str, new_hash: str):
        self.existing_hash = existing_hash
        self.new_hash = new_hash
        super().__init__(
            f"Idempotency key conflict: existing body hash {existing_hash[:16]}... "
            f"vs new {new_hash[:16]}..."
        )


def check_idempotency(
    tenant_id: UUID,
    idempotency_key: str,
    payload: Dict[str, Any]
) -> Optional['IdempotencyRecord']:
    """
    Check idempotency with double-hash validation
    
    Returns:
        - None: New request (proceed with processing)
        - IdempotencyRecord: Exact replay (return cached response)
        - Raises IdempotencyConflictError: Same key, different body (409 Conflict)
    
    Args:
        tenant_id: Tenant UUID
        idempotency_key: User-provided idempotency key (e.g., "hermes-sync-123")
        payload: Request body dict
    
    Raises:
        IdempotencyConflictError: If same key used with different body
    
    Example:
        try:
            existing = check_idempotency(tenant_id, key, payload)
            if existing:
                # Exact replay - return cached response
                return Response(existing.response_body, status=existing.response_status)
            else:
                # New request - proceed with processing
                process_request(payload)
        except IdempotencyConflictError as e:
            return Response({'error': 'IDEMPOTENCY_CONFLICT', ...}, status=409)
    """
    from ingestion.models import IdempotencyRecord
    
    # Generate body hash
    body_hash = generate_body_hash(payload)
    
    # Check for existing record
    existing = IdempotencyRecord.objects.filter(
        tenant_id=tenant_id,
        idempotency_key=idempotency_key
    ).first()
    
    if not existing:
        # New request - proceed with processing
        return None
    
    # Check body hash
    if existing.body_hash != body_hash:
        # Same key, different body - conflict!
        raise IdempotencyConflictError(
            existing_hash=existing.body_hash,
            new_hash=body_hash
        )
    
    # Exact replay - return cached response
    return existing


def generate_body_hash(payload: Dict[str, Any]) -> str:
    """
    Generate canonical JSON hash for idempotency
    
    Creates a deterministic SHA256 hash of the payload by:
    1. Sorting keys alphabetically
    2. Using minimal JSON formatting (no spaces)
    3. UTF-8 encoding
    
    This ensures the same payload always produces the same hash,
    regardless of key order or formatting.
    
    Args:
        payload: Request body dict
    
    Returns:
        SHA256 hex digest (64 characters)
    
    Example:
        >>> generate_body_hash({'b': 2, 'a': 1})
        'a1b2c3d4...'  # Same hash regardless of key order
    """
    # Generate canonical JSON (sorted keys, minimal formatting)
    canonical_json = json.dumps(payload, sort_keys=True, separators=(',', ':'))
    
    # SHA256 hash
    return hashlib.sha256(canonical_json.encode('utf-8')).hexdigest()


def store_idempotency_record(
    tenant_id: UUID,
    idempotency_key: str,
    body_hash: str,
    request_id: UUID,
    response_status: int,
    response_body: Dict[str, Any],
    batch_id: Optional[UUID] = None
) -> 'IdempotencyRecord':
    """
    Store idempotency record with cached response
    
    This allows exact replays to return the cached response immediately
    without reprocessing.
    
    Args:
        tenant_id: Tenant UUID
        idempotency_key: User-provided key
        body_hash: SHA256 of canonical JSON body
        request_id: Request ID for tracing
        response_status: HTTP status code (e.g., 202)
        response_body: Response JSON
        batch_id: Batch ID (if applicable)
    
    Returns:
        Created IdempotencyRecord
    
    Example:
        record = store_idempotency_record(
            tenant_id=tenant_id,
            idempotency_key='hermes-sync-123',
            body_hash=generate_body_hash(payload),
            request_id=request_id,
            response_status=202,
            response_body={'batch_id': str(batch_id), 'status': 'accepted'},
            batch_id=batch_id
        )
    """
    from ingestion.models import IdempotencyRecord
    
    record = IdempotencyRecord.objects.create(
        tenant_id=tenant_id,
        idempotency_key=idempotency_key,
        body_hash=body_hash,
        request_id=request_id,
        response_status=response_status,
        response_body=response_body,
        batch_id=batch_id
    )
    
    return record

