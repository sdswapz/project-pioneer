# Project Pioneer API Documentation Links

Pioneer exposes APIs for ingestion, search, evidence retrieval, and exports. Use these references when integrating other services.

## Core References
- **OpenAPI UI**: `https://pioneer.<env>.gosentrix.io/api/docs/`
- **Static OpenAPI JSON**: `https://pioneer.<env>.gosentrix.io/api/schema/`
- **Postman Collection**: `/docs/postman/Pioneer.postman_collection.json`
- **Ingestion Spec**: `docs/SEMANTIC_IMPLEMENTATION_COMPLETE.md#ingestion-api`
- **Ontology Export Contract**: `docs/PR6_PRODUCTION_ROLLOUT_COMPLETE.md#ontology-export-payloads`

## Key Endpoints
| Domain | Endpoint | Purpose | Notes |
| --- | --- | --- | --- |
| Ingestion | `POST /ingest/webhook/hermes` | Accept Core Records from Hermes | HMAC `X-Hermes-Signature` required |
| Ingestion | `GET /ingest/jobs/{id}` | Retrieve job status | Returns dedupe decisions + evidence pointers |
| Findings | `GET /api/v1/findings` | Query normalized findings | Filter by `tenant_id`, `tool`, `severity` |
| Findings | `GET /api/v1/findings/{id}` | Detail view including evidence URIs | Requires internal token scope `findings:read` |
| Evidence | `GET /api/v1/evidence/{hash}` | Stream evidence artifact | Signed URL with 15 min TTL |
| Ontology Export | `POST /api/v1/exports/magellan` | Push ontology facts batch | Idempotency key: `hermes-sync-{uuid}` |
| Health | `/health/live`, `/health/ready`, `/health/pipeline` | Application, DB, worker checks | `pipeline` ensures Celery + Redis |
| Metrics | `/metrics` | Prometheus endpoint | Includes dedupe hit rate, pipeline latency |

## Environment Matrix
| Environment | Base URL | Notes |
| --- | --- | --- |
| Development | `https://pioneer.dev.gosentrix.io` | Backed by shared Postgres; telemetry sampling relaxed |
| Staging | `https://pioneer.stg.gosentrix.io` | Full pipeline, synthetic data; used for load tests |
| Production | `https://pioneer.gosentrix.io` | Customer data; strict rate limits and audit logging |

## SDKs & Utilities
- **Python Client**: `pip install gosentrix-pioneer` (`sdk/python`)
- **Go Client**: `go get github.com/gosentrix/pioneer-sdk`
- **CLI**: `./scripts/pioneerctl.sh` (wraps ingestion + export APIs)

## Change Management
- Major API changes require ADR approval (`docs/architecture/ADR-007-ingestion-contract.md`)
- Publish changelog in `docs/PR6_PRODUCTION_ROLLOUT_COMPLETE.md#changelog`
- Notify downstream consumers (Hermes, Voyager, Magellan) via Slack `#flyby-release`
