# Project PIONEER - URL Configuration

from django.contrib import admin
from django.urls import path, include
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from ingestion.views import HealthCheckView, ReadinessCheckView

urlpatterns = [
    # Admin
    path('admin/', admin.site.urls),
    
    # Health checks
    path('healthz', HealthCheckView.as_view(), name='health-check'),
    path('readyz', ReadinessCheckView.as_view(), name='readiness-check'),
    
    # OpenAPI schema
    path('openapi.json', SpectacularAPIView.as_view(), name='schema'),
    path('api/docs/', SpectacularSwaggerView.as_view(url_name='schema'), name='swagger-ui'),
    
    # Ingestion endpoints
    path('ingest/', include('ingestion.urls')),
    
    # Evidence endpoints
    path('evidence/', include('evidence.urls')),
]

