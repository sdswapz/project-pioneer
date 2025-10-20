# Project PIONEER - Celery Configuration

import os
from celery import Celery
from celery.schedules import crontab

# Set default Django settings
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'pioneer_service.settings')

app = Celery('pioneer')

# Load config from Django settings
app.config_from_object('django.conf:settings', namespace='CELERY')

# Auto-discover tasks from all installed apps
app.autodiscover_tasks()

# Celery Beat Schedule (Periodic Tasks)
app.conf.beat_schedule = {
    # Create next month's partition
    'create-monthly-partition': {
        'task': 'ingestion.tasks.create_monthly_partition',
        'schedule': crontab(day_of_month=1, hour=0, minute=0),  # 1st of month at midnight
    },
    
    # Cleanup old DLQ items (7-day retention)
    'cleanup-expired-dlq': {
        'task': 'ingestion.tasks.cleanup_expired_dlq',
        'schedule': crontab(hour=2, minute=0),  # Daily at 2 AM
    },
    
    # Cleanup old idempotency records (30-day retention)
    'cleanup-old-idempotency': {
        'task': 'ingestion.tasks.cleanup_old_idempotency',
        'schedule': crontab(day_of_week=0, hour=3, minute=0),  # Weekly Sunday 3 AM
    },
    
    # Check partition health
    'verify-partition-health': {
        'task': 'ingestion.tasks.verify_partition_health',
        'schedule': crontab(hour='*/6'),  # Every 6 hours
    },
}

@app.task(bind=True, ignore_result=True)
def debug_task(self):
    print(f'Request: {self.request!r}')

