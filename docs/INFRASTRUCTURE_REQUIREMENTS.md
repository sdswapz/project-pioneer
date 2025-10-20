# Project Pioneer Infrastructure Requirements

Pioneer is a Django + Celery platform responsible for ingesting security findings, deduplicating signals, and exporting ontology facts. This document captures infrastructure needs for production.

## 1. Application Tier
- **Runtime**: Python 3.10, Django 4.2, Celery 5.3, DRF
- **Deployments**:
  - API pods (`pioneer-api`): min 3 replicas, 750m CPU / 1.5 GiB RAM
  - Worker pods (`pioneer-worker`): min 4 replicas, 1 CPU / 2 GiB RAM (autoscale on queue depth)
  - Scheduler (`pioneer-beat`): 1 replica, 250m CPU / 512 MiB RAM
- **Container Image**: `ghcr.io/gosentrix/pioneer:<tag>`
- **Secrets**: Stored in Vault (`secret/pioneer/<env>`) and injected via CSI driver

## 2. Data Storage
- **PostgreSQL 13+** (Aurora or self-managed)
  - Multi-AZ with 300 GB storage (auto scalability)
  - PITR with 7-day retention
  - Partitioned tables for findings (`tenant_id` hash partition recommended)
- **Redis 6.2** for Celery broker, dedupe cache, idempotency keys
  - 3-node cluster (1 primary, 2 replicas), `maxmemory-policy allkeys-lru`
- **Object Storage**: Evidence bucket `gosentrix-pioneer-evidence-<env>` with SSE-KMS and lifecycle rules
- **Vector Store**: Managed Milvus/OpenSearch cluster for embeddings (`semantic_index`), 3 nodes, 16 GiB RAM each

## 3. Messaging / Streaming
- **Kafka** topics:
  - `pioneer.ontology.facts` (outbound to Magellan)
  - `pioneer.audit.events`
- Optional **SQS** queue for DLQ of failed exports (`pioneer-export-dlq`)

## 4. Observability
- **Metrics**: Prometheus scrape `/metrics`; dashboards `Pioneer - Pipeline Health`, `Pioneer - Dedup`
- **Logs**: Fluent Bit → Loki/ELK, stored for 30 days minimum (`logs/pioneer_service.log`, `logs/pipeline/*.log`)
- **Tracing**: OpenTelemetry instrumented; service name `pioneer-service`

## 5. Networking
- Ingress via Cassini route `/api/pioneer/*` (requires internal JWT scope `pioneer.*`)
- Outbound allowlist: Hermes, Magellan, object storage, embedding service
- Private link to Magellan GraphQL endpoint for export confirmation
- TLS enforced (LetsEncrypt/ACM certificates) + mTLS for internal service-to-service calls

## 6. CI/CD
- GitHub Actions pipeline `.github/workflows/pioneer-deploy.yml`
  1. Unit tests (`pytest`)
  2. Integration suite (Hermes contract tests)
  3. Static analysis (`ruff`, `bandit`)
  4. Build/push container
  5. ArgoCD sync
- Feature toggles via LaunchDarkly project `pioneer-pipeline`

## 7. Compliance & Security
- Evidence encryption at rest (KMS CMK) and in transit (signed URLs)
- Quarterly ingestion penetration testing
- Access logging maintained for SOC 2; logs shipped to SIEM
- Background jobs run under least-privilege IAM roles (`pioneer-worker-role`)

Review this document after any major architecture change.
