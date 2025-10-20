# Project PIONEER - Ingestion URLs (Stub)
# TODO: Full implementation in Phase 4

from django.urls import path

from ingestion.views import (
    BatchDetailView,
    BatchListView,
    IngestionWebhookView,
    PreviewView,
    ReplayDLQView,
    TenantIngestToggleView,
)

urlpatterns = [
    path("webhook/hermes/", IngestionWebhookView.as_view(), name="webhook-hermes"),
    path("batches/", BatchListView.as_view(), name="batch-list"),
    path("batches/<uuid:id>/", BatchDetailView.as_view(), name="batch-detail"),
    path("previews/<uuid:pk>/", PreviewView.as_view(), name="preview"),
    path("admin/replay-dlq/", ReplayDLQView.as_view(), name="replay-dlq"),
    path("admin/tenant/ingest-toggle/", TenantIngestToggleView.as_view(), name="ingest-toggle"),
]
