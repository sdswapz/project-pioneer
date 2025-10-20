# Project Pioneer Troubleshooting Guide

Pioneer ingests normalized findings, performs deduplication, and forwards ontology facts to Magellan. Use this guide to diagnose ingestion, processing, and export issues.

## 1. Quick Checks
- API health: `curl -sS https://pioneer.<env>.gosentrix.io/health/ready`
- Worker status: `kubectl get pods -l app=pioneer-worker`
- Queue depth: `python manage.py queue_depth --queues ingest,semantic,export`
- Database connectivity: `psql $DATABASE_URL -c "select 1"`

## 2. Common Issues
| Symptom | Likely Cause | Resolution | Observability |
| --- | --- | --- | --- |
| `401 Unauthorized` from ingestion endpoint | Internal token missing/expired | Refresh via Cassini token exchange and include `X-Internal-Context` | Cassini access logs, Pioneer audit trail |
| Duplicate findings created | Cache eviction or dedupe key change | Rebuild dedupe cache: `python manage.py rebuild_dedupe_index` | Grafana `Pioneer - Dedup Hit Rate` |
| Export to Magellan fails (422) | Ontology schema drift | Re-run `python manage.py validate_ontology_payloads` and sync schema | Check Magellan API logs (`/var/log/magellan/api.log`) |
| Semantic enrichment timeout | Vector service unreachable | Verify `embeddings-service` pod, restart if crashed | Prometheus `semantic_latency_seconds` |
| Evidence attachments missing | S3 permission issue | Validate IAM role (`pioneer-evidence-writer`) and re-sync | CloudTrail events, `pioneer_service.log` |

## 3. Diagnostics
- **Management Commands**
  - `python manage.py inspect_ingest --id <core_record_id>`
  - `python manage.py replay_pipeline --sync-id <uuid>`
  - `python manage.py check_rate_limits`
- **Logs**
  - App logs: `logs/pioneer_service.log`
  - Pipeline: `logs/pipeline/*.log`
  - Workers: `logs/celery/worker.log`
- **Database Checks**
  - `SELECT count(*) FROM ingestion_corecord WHERE status='error';`
  - `SELECT * FROM metrics_dedupe ORDER BY created_at DESC LIMIT 20;`

## 4. Emergency Actions
- Pause ingestion: `python manage.py set_pipeline_mode --mode=paused`
- Drain queue after fix: `python manage.py resume_pipeline && python manage.py trigger_catchup`
- For Magellan export backlog, run `python manage.py export_batch --size 500 --priority high`

## 5. Escalation
- Notify data platform on-call if:
  - Magellan export backlog > 30 minutes
  - Dedup hit rate drops below 80% for >15 minutes
  - Evidence storage failure spans multiple tenants
- Capture findings in incident ticket and update status in Slack `#flyby-incident`.
