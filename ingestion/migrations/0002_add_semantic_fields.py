# Generated migration for semantic + contextual intelligence
# Reference: Semantic + Contextual Intelligence Plan, PR #2

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('ingestion', '0001_initial'),
    ]

    operations = [
        # Add semantic metadata fields to CoreRecord
        migrations.AddField(
            model_name='corerecord',
            name='embedding_hash',
            field=models.CharField(max_length=32, blank=True, db_index=True,
                                   help_text='SHA256 hash of embedding (first 32 chars)'),
        ),
        migrations.AddField(
            model_name='corerecord',
            name='embedding_version',
            field=models.CharField(max_length=64, blank=True,
                                   help_text='Model version: st/all-MiniLM-L6-v2@sha256:...'),
        ),
        migrations.AddField(
            model_name='corerecord',
            name='text_fingerprint',
            field=models.CharField(max_length=64, blank=True, db_index=True,
                                   help_text='SHA256 of normalized text (for idempotent embedding generation)'),
        ),
        migrations.AddField(
            model_name='corerecord',
            name='embedding_source',
            field=models.CharField(max_length=32, default='pioneer',
                                   help_text='Source of embedding generation'),
        ),
        migrations.AddField(
            model_name='corerecord',
            name='semantic_pipeline_version',
            field=models.CharField(max_length=16, default='sem:v1.0.0',
                                   help_text='Semantic pipeline version'),
        ),
        migrations.AddField(
            model_name='corerecord',
            name='similarity_cluster_id',
            field=models.UUIDField(null=True, blank=True, db_index=True,
                                   help_text='Link to FindingCluster (if part of semantic cluster)'),
        ),
        
        # Add contextual dimension fields
        migrations.AddField(
            model_name='corerecord',
            name='context_env',
            field=models.CharField(max_length=32, blank=True,
                                   help_text='Environment: dev/staging/prod'),
        ),
        migrations.AddField(
            model_name='corerecord',
            name='context_criticality',
            field=models.IntegerField(default=3,
                                      help_text='Asset criticality from Magellan (1-5)'),
        ),
        migrations.AddField(
            model_name='corerecord',
            name='context_business_unit',
            field=models.CharField(max_length=128, blank=True,
                                   help_text='Business unit from CMDB'),
        ),
        migrations.AddField(
            model_name='corerecord',
            name='context_compliance_frameworks',
            field=models.JSONField(default=list,
                                   help_text='Compliance frameworks: [SOC2, ISO27001, PCI]'),
        ),
        migrations.AddField(
            model_name='corerecord',
            name='context_enriched_at',
            field=models.DateTimeField(null=True, blank=True,
                                       help_text='When context was last enriched'),
        ),
        
        # Add indexes for semantic queries
        migrations.AddIndex(
            model_name='corerecord',
            index=models.Index(fields=['embedding_hash'], name='core_record_emb_hash_idx'),
        ),
        migrations.AddIndex(
            model_name='corerecord',
            index=models.Index(fields=['text_fingerprint'], name='core_record_text_fp_idx'),
        ),
        migrations.AddIndex(
            model_name='corerecord',
            index=models.Index(fields=['similarity_cluster_id'], name='core_record_cluster_idx'),
        ),
        migrations.AddIndex(
            model_name='corerecord',
            index=models.Index(fields=['context_env', 'context_criticality'], name='core_record_context_idx'),
        ),
    ]

