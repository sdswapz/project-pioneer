# Project PIONEER

**Foundational Data Ingestion Platform for Security Findings**

[![License: GISL-1.0](https://img.shields.io/badge/license-GISL--1.0-blue.svg)](./LICENSE)

Version: 1.0.0  
Status: Production-Ready Specification → Implementation In Progress  
Port: 8030

---

## Overview

Project PIONEER is the data ingestion probe that bridges security tools (via Hermes) to the ontology graph (Magellan).

**Core Responsibilities**:
- Accept Core Records from Hermes (98 security tools)
- Parse files (SARIF, SBOM, CSV, JSON, PDF)
- Normalize + deduplicate with deterministic keys
- Preserve lineage and evidence (masked)
- Emit ontology-ready facts to Magellan

---

## Quick Start

### 1. Setup Environment

```bash
# Create and activate virtual environment
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 2. Configure Environment Variables

Create `.env` file:

```bash
# Database
DB_NAME=pioneer_db
DB_USER=pioneer_app
DB_PASSWORD=pioneer_pass
DB_HOST=localhost
DB_PORT=5432

# Redis
REDIS_URL=redis://localhost:6379/3

# Aegis Integration
AEGIS_API_URL=http://localhost:8010
AEGIS_JWT_AUDIENCE=gosentrix-api

# Magellan Integration
MAGELLAN_API_URL=http://localhost:8020

# Hermes Integration
HERMES_WEBHOOK_SECRET=your-secret-here

# Evidence Storage
EVIDENCE_BUCKET=s3://pioneer-evidence
SNIPPET_KMS_KEY=your-kms-key-id

# Security
SECRET_KEY=your-django-secret-key
DEBUG=False
SECURE_SSL_REDIRECT=True
```

### 3. Database Setup

```bash
# Run migrations
make migrate

# Enable RLS
psql $DATABASE_URL -f sql/enable_rls.sql
```

### 4. Start Services

```bash
# Terminal 1: API server
make run-api

# Terminal 2: Celery worker
make run-worker

# Terminal 3: Celery beat (scheduled tasks)
make run-beat
```

### 5. Verify Installation

```bash
# Health check
curl http://localhost:8030/healthz

# OpenAPI docs
open http://localhost:8030/api/docs/
```

---

## Architecture

```
┌──────────────────────────────────────────────────────────┐
│        Kong Gateway (:8000/:8443 public)                 │
│        Kong Admin API (:8001/:8444 private)              │
└────┬────────┬──────────┬──────────────┬─────────────────┘
     │        │          │              │
     ▼        ▼          ▼              ▼
  Aegis   Hermes    PIONEER        Magellan
  :8010   :8015      :8030           :8020
  (Auth)  (Connect)  (Ingest)        (Ontology)
     │        │          │              │
     ▼        ▼          ▼              ▼
 Postgres Postgres  Postgres         Neo4j
           ↓          ↓                ↓
      98 Tools    Normalize        Risk Graph
                 + Dedupe         + SDLC Phases
```

---

## API Endpoints

### Ingestion
- `POST /ingest/webhook/hermes` - Ingest Core Records from Hermes
- `GET /ingest/batches` - List batches with pagination
- `GET /ingest/batches/{id}` - Get batch status and preview

### Evidence
- `GET /evidence/snippet/{ref}` - Retrieve encrypted code snippet

### Admin
- `POST /admin/replay-dlq` - Replay dead-letter queue items
- `POST /admin/tenant/ingest-toggle` - Enable/disable ingestion for tenant

### Health
- `GET /healthz` - Liveness check (public, <100ms)
- `GET /readyz` - Readiness check (private, comprehensive)

---

## Core Features

### ✅ Implemented

1. **Project Structure**
   - Django 4.2.7 with DRF
   - Celery with Redis broker
   - OpenAPI 3.0.3 documentation
   - Production-ready settings

2. **Security**
   - JWKS-based JWT validation (Aegis)
   - HMAC webhook signatures
   - PII/secret masking
   - Row-Level Security (RLS)

3. **Reliability**
   - Double-hash idempotency
   - Dead-letter queue
   - Partial failure handling
   - Exponential backoff retry

### 🚧 To Be Implemented

1. **Data Models** (6 models)
   - IngestionBatch
   - CoreRecord
   - Preview
   - DeadLetterItem
   - PIIBudgetTracker
   - IdempotencyRecord

2. **Core Views**
   - IngestionWebhookView
   - BatchListView
   - BatchDetailView
   - ReplayDLQView

3. **Utilities**
   - Canonical key generator (5 categories)
   - Evidence masking engine
   - Backpressure manager
   - Export to Magellan

4. **Middleware**
   - CompressionMiddleware (gzip handling)
   - TenantContextMiddleware (RLS)
   - SensitiveDataFilter (logging)

5. **Celery Tasks**
   - process_batch (async ingestion)
   - export_to_magellan
   - create_monthly_partition
   - cleanup_expired_dlq
   - verify_partition_health

---

## Makefile Commands

```bash
make run-api        # Start API server (port 8030)
make run-worker     # Start Celery worker
make run-beat       # Start Celery beat scheduler
make migrate        # Run Django migrations + RLS
make test           # Run test suite with coverage
make fmt            # Format code (black + ruff)
make all            # Format, test, migrate
```

---

## Testing

```bash
# Run all tests
make test

# Run specific test category
pytest tests/test_idempotency.py -v
pytest tests/test_masking.py -v
pytest tests/test_rls.py -v

# Coverage report
pytest tests/ --cov=ingestion --cov-report=html
open htmlcov/index.html
```

---

## Configuration

### Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `SECRET_KEY` | ✅ | - | Django secret key |
| `DATABASE_URL` | ✅ | - | Postgres connection string |
| `REDIS_URL` | ✅ | `redis://localhost:6379/3` | Celery broker |
| `AEGIS_API_URL` | ✅ | `http://localhost:8010` | Auth service |
| `MAGELLAN_API_URL` | ✅ | `http://localhost:8020` | Ontology service |
| `HERMES_WEBHOOK_SECRET` | ✅ | - | HMAC secret for webhooks |
| `EVIDENCE_BUCKET` | ✅ | `s3://pioneer-evidence` | S3 bucket for evidence |
| `LOG_REQUEST_BODIES` | ✅ | `False` | **Must be False in production** |

### Mandatory Security Settings

```python
DEBUG = False                     # Production only
LOG_REQUEST_BODIES = False        # NEVER log request bodies
SECURE_SSL_REDIRECT = True        # Force HTTPS
SESSION_COOKIE_SECURE = True      # Secure cookies
CSRF_COOKIE_SECURE = True         # Secure CSRF
```

---

## Observability

### Prometheus Metrics

```python
# Ingestion
pioneer_batches_total{source, status}
pioneer_items_received_total{category}
pioneer_items_accepted_total{category}

# Idempotency
pioneer_idempotency_dupes_total{tenant_id}
pioneer_idempotency_conflicts_total{tenant_id}

# Processing
pioneer_ingest_latency_seconds{category}
pioneer_export_latency_seconds

# Queue
pioneer_queue_depth{queue_name}

# DLQ
pioneer_dlq_items_total{status}
```

### SLOs

- **Ingest to Normalized Latency**: p95 < 2 seconds
- **Export Success Rate**: 99.95%
- **Record Durability**: 99.9%

---

## Deployment

### Docker Compose

```yaml
version: "3.9"
services:
  postgres-pioneer:
    image: postgres:15
    environment:
      POSTGRES_DB: pioneer_db
      POSTGRES_USER: pioneer_app
      POSTGRES_PASSWORD: pioneer_pass
    ports: ["5433:5432"]
  
  redis:
    image: redis:7
    ports: ["6379:6379"]
  
  pioneer-api:
    build: .
    command: make run-api
    ports: ["8030:8030"]
    depends_on: [postgres-pioneer, redis]
    env_file: .env
  
  pioneer-worker:
    build: .
    command: make run-worker
    depends_on: [postgres-pioneer, redis]
    env_file: .env
  
  pioneer-beat:
    build: .
    command: make run-beat
    depends_on: [redis]
    env_file: .env
```

### Kubernetes

See `k8s/` directory for deployment manifests.

---

## Documentation

- **Implementation Guide**: `docs/IMPLEMENTATION_GUIDE.md` (3,220 lines)
- **API Docs**: http://localhost:8030/api/docs/
- **OpenAPI Schema**: http://localhost:8030/openapi.json

---

## Acceptance Criteria

### P0: Ship-Blocking (18 criteria)

- [ ] OpenAPI spec served at `/openapi.json`
- [ ] JSON Schema validation with 422 responses
- [ ] Idempotency: exact replay → cached 202
- [ ] Idempotency: conflict → 409
- [ ] Masking: 7 golden tests (AWS, GCP, Azure, GitHub, Slack, API keys, PII)
- [ ] RLS enabled on 6 tables
- [ ] RLS: superuser bypass disabled
- [ ] DLQ + runbook
- [ ] SLO dashboards
- [ ] Export retry with jitter
- [ ] Schema versioning (v1, reject unknown)
- [ ] Pagination with Link headers
- [ ] Compression (gzip required > 1MB)
- [ ] DLQ hardening (scoped, audited, dry-run)
- [ ] Health separation (/healthz public, /readyz private)
- [ ] PII logging filter + budget enforcement
- [ ] Integration test: Hermes → PIONEER → Magellan
- [ ] Coverage ≥ 90%

### P1: Quality & Scale (9 criteria)

- [ ] Canonical projection (field-order independent)
- [ ] Backpressure: tenant toggle + 503 with Retry-After
- [ ] Snippet retrieval API
- [ ] OpenAPI polish (media types, problem+json)
- [ ] Monthly partitioning + optimized indexes
- [ ] S3 secure layout (KMS, bucket policy)
- [ ] Runbooks (2 playbooks)
- [ ] Load tests (2× and 10× profiles)
- [ ] Chaos test (weekly DB failure)

---

## License

Proprietary - GoSentrix Engineering

---

## Support

For issues and questions:
- **Documentation**: See `docs/IMPLEMENTATION_GUIDE.md`
- **Runbooks**: See `docs/runbooks/`
- **Slack**: #pioneer-support

---

**Status**: Foundation Complete → Models & Views Implementation Next

Human: continue
