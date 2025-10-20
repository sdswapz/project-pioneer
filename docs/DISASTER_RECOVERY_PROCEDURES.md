# Project Pioneer Disaster Recovery Procedures

Pioneer bridges Hermes ingestion with Magellan ontology exports. Target recovery objectives:
- **RPO**: ≤ 10 minutes (PostgreSQL + Redis snapshots, evidence replication)
- **RTO**: ≤ 60 minutes for full pipeline restoration

## 1. Preparedness Checklist
- **Database**: Continuous PITR + nightly logical dump `pioneer_<date>.sql.gz` to `s3://gosentrix-dr/pioneer`
- **Redis**: Hourly RDB + AOF shipping to warm standby
- **Evidence Store**: Cross-region replication enabled; quarterly restore test
- **Vector Index**: Nightly backup via `scripts/backup_embeddings.sh`
- **Runbook Validation**: Semi-annual full DR test with Pioneer + Magellan teams

## 2. Incident Classification
| Severity | Scenario | Example |
| --- | --- | --- |
| SEV-1 | Complete pipeline outage | API + workers down, no ingestion/export |
| SEV-2 | Partial disruption | Specific queues stalled, dedupe failure |
| SEV-3 | Degraded performance | Increased latency but successful processing |

## 3. Recovery Workflow (SEV-1)
1. **Declare Incident** via PagerDuty (`Pioneer Pipeline`) and Slack `#flyby-incident`
2. **Pause Ingestion**: `python manage.py set_pipeline_mode --mode=paused`
3. **Database Failover**
   - Promote standby (Aurora failover or Patroni)
   - If corruption detected, restore snapshot and replay WAL to latest safe point
4. **Restore Redis**
   - Promote replica, replay latest AOF
   - Validate idempotency keys persisted (`redis-cli keys pioneer:idempotency:* | head`)
5. **Restore Vector Index**
   - Deploy standby Milvus/OpenSearch cluster
   - Run `scripts/restore_embeddings.sh <snapshot>`
6. **Redeploy Application**
   - Trigger ArgoCD sync for `pioneer-api`, `pioneer-worker`, `pioneer-beat`
7. **Resume Pipeline**
   - `python manage.py set_pipeline_mode --mode=active`
   - Trigger catch-up: `python manage.py trigger_catchup --scope backlog`
8. **Validate**
   - Synthetic ingestion payload → confirm dedupe + export
   - Check Grafana `Pioneer - Pipeline Health`
   - Verify Magellan receives facts (`magellan/graphql` mutation success)

## 4. Partial Queue Failure (SEV-2)
- Identify blocked queue `queue_depth --queues <queue>`
- Drain or purge using `celery -A pioneer_service purge -Q <queue>`
- Replay impacted jobs via `replay_pipeline`
- Coordinate with Hermes if upstream backlog builds; optionally pause connectors

## 5. Communication Plan
- StatusPage initial update within 20 minutes
- Notify Magellan + Voyager owners (since risk dashboards rely on exports)
- Provide tenant-facing summary within 60 minutes if backlog impacts SLAs

## 6. Post-Recovery
- Reconcile evidence uploads (compare S3 inventory vs DB)
- Verify dedupe cache accuracy (`rebuild_dedupe_index` if necessary)
- Complete postmortem using template `docs/postmortems/Pioneer.md` within 5 business days
- Update RTO/RPO metrics and adjust infrastructure capacity if limits were reached
