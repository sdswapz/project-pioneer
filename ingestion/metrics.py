# Project PIONEER - Prometheus Metrics
# Reference: Semantic + Contextual Intelligence Plan

from prometheus_client import Counter, Histogram, Gauge, Info

# ===========================
# Core Ingestion Metrics
# ===========================

batches_total = Counter(
    'pioneer_batches_total',
    'Total ingestion batches',
    ['source', 'status']
)

items_received_total = Counter(
    'pioneer_items_received_total',
    'Total items received',
    ['category']
)

items_accepted_total = Counter(
    'pioneer_items_accepted_total',
    'Total items accepted',
    ['category']
)

items_rejected_total = Counter(
    'pioneer_items_rejected_total',
    'Total items rejected',
    ['category', 'reason']
)

# ===========================
# Idempotency Metrics
# ===========================

idempotency_dupes_total = Counter(
    'pioneer_idempotency_dupes_total',
    'Exact replays (cached responses)',
    ['tenant_id']
)

idempotency_conflicts_total = Counter(
    'pioneer_idempotency_conflicts_total',
    'Idempotency conflicts (409)',
    ['tenant_id']
)

# ===========================
# Processing Latency
# ===========================

ingest_latency_seconds = Histogram(
    'pioneer_ingest_latency_seconds',
    'Ingestion latency',
    ['category']
)

preview_latency_seconds = Histogram(
    'pioneer_preview_latency_seconds',
    'Preview generation latency'
)

preview_bytes_total = Counter(
    'pioneer_preview_bytes_total',
    'Total preview bytes generated'
)

# ===========================
# Export Metrics
# ===========================

export_total = Counter(
    'pioneer_export_total',
    'Export attempts to Magellan',
    ['destination', 'status']
)

export_retry_total = Counter(
    'pioneer_export_retry_total',
    'Export retries',
    ['reason']
)

export_latency_seconds = Histogram(
    'pioneer_export_latency_seconds',
    'Export latency to Magellan'
)

# ===========================
# Queue Metrics
# ===========================

queue_depth = Gauge(
    'pioneer_queue_depth',
    'Current queue depth',
    ['queue_name']
)

# ===========================
# PII Metrics
# ===========================

pii_budget_current = Gauge(
    'pioneer_pii_budget_current',
    'Current PII field count',
    ['tenant_id']
)

pii_budget_limit = Gauge(
    'pioneer_pii_budget_limit',
    'PII budget limit',
    ['tenant_id']
)

# ===========================
# DLQ Metrics
# ===========================

dlq_items_total = Gauge(
    'pioneer_dlq_items_total',
    'Dead-letter queue items',
    ['status']
)

# ===========================
# SEMANTIC INTELLIGENCE METRICS
# ===========================

# Embedding generation
embedding_generation_total = Counter(
    'pioneer_embedding_generation_total',
    'Embedding generation attempts',
    ['status']  # success, cached, error
)

embedding_cache_hit_ratio = Gauge(
    'pioneer_embedding_cache_hit_ratio',
    'Embedding cache hit ratio (0.0-1.0)'
)

semantic_inputs_bytes_total = Counter(
    'pioneer_semantic_inputs_bytes_total',
    'Total bytes processed for embeddings',
    ['tenant_id']
)

semantic_input_rejects_total = Counter(
    'pioneer_semantic_input_rejects_total',
    'Inputs rejected (too large after masking)',
    ['tenant_id', 'reason']
)

# Semantic deduplication
semantic_dedup_matches_total = Counter(
    'pioneer_semantic_dedup_matches_total',
    'Semantic deduplication matches'
)

items_canonical_total = Counter(
    'pioneer_items_canonical_total',
    'Canonical findings created'
)

# Correlation
semantic_correlation_edges_total = Counter(
    'pioneer_semantic_correlation_edges_total',
    'Semantic correlation edges created'
)

# Vector search
vector_query_latency_ms = Histogram(
    'pioneer_vector_query_latency_ms',
    'Vector query latency in milliseconds'
)

# Cosine guardrail
cosine_guardrail_corrections_total = Counter(
    'pioneer_cosine_guardrail_corrections_total',
    'HNSW vs exact cosine corrections'
)

# Context enrichment
context_enrichment_sources = Counter(
    'pioneer_context_enrichment_sources',
    'Context enrichment by source',
    ['source']  # magellan, hermes, cmdb, git
)

contextual_risk_adjustments = Counter(
    'pioneer_contextual_risk_adjustments',
    'Risk score adjustments from context',
    ['direction']  # up, down
)

# Cluster health
cluster_observation_count = Gauge(
    'pioneer_cluster_observation_count',
    'Observations per cluster',
    ['cluster_id']
)

# Analyst activity
analyst_overrides_total = Counter(
    'pioneer_analyst_overrides_total',
    'Analyst override decisions',
    ['action']  # split, merge
)

analyst_merge_accept_rate = Gauge(
    'pioneer_analyst_merge_accept_rate',
    'Analyst merge acceptance rate (precision proxy)',
    ['tenant_id']
)

analyst_merge_reject_rate = Gauge(
    'pioneer_analyst_merge_reject_rate',
    'Analyst merge rejection rate',
    ['tenant_id']
)

# False positives
false_merge_total = Counter(
    'pioneer_false_merge_total',
    'False merges detected (from analyst corrections)'
)

# Backfill
embedding_jobs_backlog = Gauge(
    'pioneer_embedding_jobs_backlog',
    'Embedding generation jobs in backlog'
)

# Vector index health
vector_index_state = Gauge(
    'pioneer_vector_index_state',
    'Vector index state',
    ['state']  # ONLINE, POPULATING, FAILED, unknown
)

# Throughput
embeddings_per_minute = Gauge(
    'pioneer_embeddings_per_minute',
    'Embedding generation throughput'
)

bytes_embedded_per_minute = Gauge(
    'pioneer_bytes_embedded_per_minute',
    'Bytes processed for embeddings per minute'
)

vector_queries_per_minute = Gauge(
    'pioneer_vector_queries_per_minute',
    'Vector search queries per minute'
)

# Exact cosine step
exact_cosine_step_latency_ms = Histogram(
    'pioneer_exact_cosine_step_latency_ms',
    'Exact cosine recomputation latency'
)

# Convergence metric (recall proxy)
semantic_to_deterministic_convergence = Gauge(
    'pioneer_semantic_to_deterministic_convergence',
    'Percent of semantic suggestions that later match deterministically',
    ['tenant_id']
)

# Model info
semantic_model_info = Info(
    'pioneer_semantic_model',
    'Semantic model information'
)
