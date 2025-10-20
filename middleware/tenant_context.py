# Project PIONEER - Tenant Context Middleware
# Reference: docs/IMPLEMENTATION_GUIDE.md Section 3 (lines 713-745)

from django.db import connection


class TenantContextMiddleware:
    """
    Set PostgreSQL session variable for Row-Level Security (RLS)
    
    Extracts tenant_id from:
    1. Authenticated user (request.user.tenant_id)
    2. X-Tenant-ID header (fallback)
    
    Sets: app.current_tenant_id = <uuid>
    
    This enables RLS policies to filter by tenant automatically.
    All queries will only see rows where tenant_id matches.
    
    Reference: IMPLEMENTATION_GUIDE.md Section 3
    """
    
    def __init__(self, get_response):
        self.get_response = get_response
    
    def __call__(self, request):
        tenant_id = None
        
        # Extract from authenticated user (preferred)
        if hasattr(request, 'user') and hasattr(request.user, 'tenant_id'):
            tenant_id = request.user.tenant_id
        
        # Fallback to header
        elif 'X-Tenant-ID' in request.headers:
            tenant_id = request.headers['X-Tenant-ID']
        
        # Set database session variable for RLS
        if tenant_id:
            with connection.cursor() as cursor:
                # Check if we're using PostgreSQL or SQLite
                if connection.vendor == 'postgresql':
                    # SET LOCAL (transaction-scoped, auto-resets after transaction)
                    cursor.execute(
                        "SET LOCAL app.current_tenant_id = %s",
                        [str(tenant_id)]
                    )
                elif connection.vendor == 'sqlite':
                    # For SQLite, we'll use a pragma or just store in request
                    # SQLite doesn't support session variables, so we'll handle this differently
                    pass  # Will be handled by application logic
        
        # Store tenant_id in request for application use
        request.tenant_id = tenant_id
        
        # Process request
        response = self.get_response(request)
        
        return response
