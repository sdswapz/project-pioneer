# Project PIONEER - Evidence Views
# Reference: docs/IMPLEMENTATION_GUIDE.md Section 16, Enhancement 2 (lines 2447-2529)

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from drf_spectacular.utils import extend_schema
from django.utils import timezone
from django.core.cache import cache
import logging

logger = logging.getLogger(__name__)


@extend_schema(
    tags=['PIONEER / Evidence'],
    summary='Retrieve encrypted code snippet',
    description='Retrieve code snippet with audit logging. Rate limited to 60 req/min per user.',
    responses={200: dict, 403: dict, 404: dict, 429: dict}
)
class SnippetRetrievalView(APIView):
    """
    Retrieve encrypted code snippets
    
    GET /evidence/snippet/<snippet_ref>?raw=false
    
    Rate Limits:
    - 60 requests per minute per user
    - 10 requests per minute per snippet_ref (prevent hotspot abuse)
    
    Audit: EVERY retrieval logged with actor, tenant, snippet_ref
    
    Permissions:
    - snippet:read scope required
    - raw=true requires security_admin role
    """
    permission_classes = [IsAuthenticated]
    throttle_scope = 'snippet_retrieval'  # Defined in settings as 60/min
    
    def get(self, request, snippet_ref):
        # Check permissions
        if not hasattr(request.user, 'features') or 'snippet:read' not in request.user.features:
            return Response({
                'error': {
                    'code': 'RBAC_DENIED',
                    'message': 'Feature snippet:read required'
                }
            }, status=status.HTTP_403_FORBIDDEN)
        
        # Extract parameters
        raw_mode = request.query_params.get('raw', 'false').lower() == 'true'
        tenant_id = request.user.tenant_id if hasattr(request.user, 'tenant_id') else None
        
        # Check raw mode permissions
        if raw_mode:
            user_role = request.user.permissions.get('role', '') if hasattr(request.user, 'permissions') else ''
            if user_role not in ['security_admin', 'security_engineer']:
                return Response({
                    'error': {
                        'code': 'RBAC_DENIED',
                        'message': 'security_admin or security_engineer role required for raw mode'
                    }
                }, status=status.HTTP_403_FORBIDDEN)
        
        # Per-snippet rate limiting (10 req/min)
        rate_limit_key = f'snippet_rate:{snippet_ref}'
        current_count = cache.get(rate_limit_key, 0)
        
        if current_count >= 10:
            return Response({
                'error': {
                    'code': 'RATE_LIMITED',
                    'message': f'Snippet {snippet_ref} accessed too frequently (max 10/min)'
                },
                'request_id': str(request.headers.get('X-Request-ID', ''))
            }, status=status.HTTP_429_TOO_MANY_REQUESTS)
        
        # Increment counter
        cache.set(rate_limit_key, current_count + 1, timeout=60)
        
        try:
            # Retrieve snippet from S3
            from storage.s3_client import EvidenceStorage
            storage = EvidenceStorage()
            
            snippet_blob = storage.retrieve_snippet(
                snippet_ref=snippet_ref,
                tenant_id=tenant_id
            )
            
            # Apply masking based on permissions
            if raw_mode:
                # Minimal masking for admins
                from ingestion.masking import SnippetMasker
                masked_snippet = SnippetMasker.mask_snippet(snippet_blob, allow_debug=True)
                redaction_level = 'minimal'
            else:
                # Full masking for regular users
                from ingestion.masking import SnippetMasker
                masked_snippet = SnippetMasker.mask_snippet(snippet_blob, allow_debug=False)
                redaction_level = 'full'
            
            # MANDATORY: Audit EVERY snippet access
            logger.warning(
                'Snippet accessed',
                extra={
                    'event_type': 'evidence.snippet_accessed',
                    'actor_id': str(request.user.id) if hasattr(request.user, 'id') else None,
                    'actor_email': request.user.email if hasattr(request.user, 'email') else None,
                    'tenant_id': str(tenant_id) if tenant_id else None,
                    'snippet_ref': snippet_ref,
                    'raw_mode': raw_mode,
                    'redaction_level': redaction_level,
                    'ip_address': request.META.get('REMOTE_ADDR'),
                    'user_agent': request.META.get('HTTP_USER_AGENT'),
                    'access_timestamp': timezone.now().isoformat()
                }
            )
            
            return Response({
                'snippet_ref': snippet_ref,
                'snippet': masked_snippet,
                'redaction_level': redaction_level,
                'accessed_by': request.user.email if hasattr(request.user, 'email') else 'unknown',
                'accessed_at': timezone.now().isoformat()
            })
        
        except FileNotFoundError:
            return Response({
                'error': {
                    'code': 'NOT_FOUND',
                    'message': f'Snippet {snippet_ref} not found'
                }
            }, status=status.HTTP_404_NOT_FOUND)
        
        except Exception as e:
            logger.error(
                f"Failed to retrieve snippet {snippet_ref}: {e}",
                extra={'snippet_ref': snippet_ref, 'tenant_id': str(tenant_id) if tenant_id else None}
            )
            return Response({
                'error': {
                    'code': 'INTERNAL_ERROR',
                    'message': 'Failed to retrieve snippet'
                }
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

