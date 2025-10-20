# Project PIONEER - Django Settings
# Production-Ready Configuration

import os
import sys
from pathlib import Path
from decouple import config

# Build paths
BASE_DIR = Path(__file__).resolve().parent.parent

# MANDATORY SECURITY SETTINGS
SECRET_KEY = config('SECRET_KEY', default='django-insecure-dev-key-change-in-production')
DEBUG = config('DEBUG', default=False, cast=bool)
ALLOWED_HOSTS = config('ALLOWED_HOSTS', default='localhost,127.0.0.1', cast=lambda v: [s.strip() for s in v.split(',')])
if 'testserver' not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append('testserver')

# Application definition
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    
    # Third-party
    'rest_framework',
    'drf_spectacular',
    'django_filters',
    
    # Local apps
    'ingestion',
    'evidence',
]

# MANDATORY MIDDLEWARE ORDER
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'middleware.compression.CompressionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'middleware.tenant_context.TenantContextMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'pioneer_service.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'pioneer_service.wsgi.application'

# Database
# For quick development, use SQLite (no PostgreSQL needed)
# For production, set USE_SQLITE=False in environment
USE_SQLITE = config('USE_SQLITE', default='True', cast=bool)

if USE_SQLITE or 'test' in sys.argv:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }
    # Using SQLite for development
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': config('DB_NAME', default='pioneer_db'),
            'USER': config('DB_USER', default='pioneer_app'),
            'PASSWORD': config('DB_PASSWORD', default='pioneer_pass'),
            'HOST': config('DB_HOST', default='localhost'),
            'PORT': config('DB_PORT', default='5432'),
        }
    }

if 'test' in sys.argv:
    DATABASES['default']['NAME'] = BASE_DIR / 'test_db.sqlite3'
    SECURE_SSL_REDIRECT = False
    MIDDLEWARE = [mw for mw in MIDDLEWARE if mw != 'django.middleware.security.SecurityMiddleware']

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# Internationalization
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

# Static files
STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'

# Default primary key
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

APPEND_SLASH = False

# REST Framework
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'ingestion.authentication.AegisJWTAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
    'DEFAULT_THROTTLE_CLASSES': [
        'rest_framework.throttling.ScopedRateThrottle',
    ],
    'DEFAULT_RENDERER_CLASSES': [
        'rest_framework.renderers.JSONRenderer',
    ],
    'DEFAULT_PARSER_CLASSES': [
        'rest_framework.parsers.JSONParser',
    ],
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 50,
    'DEFAULT_THROTTLE_RATES': {
        'snippet_retrieval': '60/min',     # Per-user limit
        'dlq_replay': '5/hour',            # DLQ replay rate limit
        'anon': '100/hour',                # Anonymous requests
        'user': '6000/hour',               # Authenticated users
    },
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
}

# OpenAPI / Swagger
SPECTACULAR_SETTINGS = {
    'TITLE': 'Project PIONEER API',
    'DESCRIPTION': 'Foundational data ingestion platform for security findings',
    'VERSION': '1.0.0',
    'SERVE_INCLUDE_SCHEMA': False,
    'COMPONENT_SPLIT_REQUEST': True,
    'SCHEMA_PATH_PREFIX': r'/ingest',
    'TAGS': [
        {'name': 'PIONEER / Ingestion', 'description': 'Core Record ingestion from Hermes'},
        {'name': 'PIONEER / Batches', 'description': 'Batch status and management'},
        {'name': 'PIONEER / Evidence', 'description': 'Snippet retrieval'},
        {'name': 'PIONEER / Admin', 'description': 'Admin operations (DLQ replay)'},
        {'name': 'PIONEER / Health', 'description': 'Health checks'},
    ],
}

# Celery Configuration
CELERY_BROKER_URL = config('REDIS_URL', default='redis://localhost:6379/3')
CELERY_RESULT_BACKEND = config('REDIS_URL', default='redis://localhost:6379/3')
CELERY_TASK_SERIALIZER = 'json'
CELERY_RESULT_SERIALIZER = 'json'
CELERY_ACCEPT_CONTENT = ['json']
CELERY_TIMEZONE = 'UTC'
CELERY_TASK_TRACK_STARTED = True
CELERY_TASK_TIME_LIMIT = 30 * 60  # 30 minutes

# Aegis Integration
AEGIS_API_URL = config('AEGIS_API_URL', default='http://localhost:8010')
AEGIS_JWT_AUDIENCE = config('AEGIS_JWT_AUDIENCE', default='gosentrix-api')
AEGIS_JWKS_URL = f"{AEGIS_API_URL}/api/v1/auth/.well-known/jwks.json"

# Magellan Integration
MAGELLAN_API_URL = config('MAGELLAN_API_URL', default='http://localhost:8020')

# Hermes Integration
HERMES_WEBHOOK_SECRET = config('HERMES_WEBHOOK_SECRET', default='dev-secret-change-in-production')

# Evidence Storage
EVIDENCE_BUCKET = config('EVIDENCE_BUCKET', default='s3://pioneer-evidence')
SNIPPET_KMS_KEY = config('SNIPPET_KMS_KEY', default='')

# PII & Security
DEFAULT_PII_BUDGET = 100_000  # 100K PII fields per tenant per month

# CRITICAL SETTINGS (MANDATORY)
LOG_REQUEST_BODIES = False        # MUST be False in production
SECURE_SSL_REDIRECT = config('SECURE_SSL_REDIRECT', default=True, cast=bool)
SESSION_COOKIE_SECURE = True      # Secure cookies
CSRF_COOKIE_SECURE = True         # Secure CSRF
SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'

# Logging Configuration
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '{levelname} {asctime} {module} {message}',
            'style': '{',
        },
        'simple': {
            'format': '{levelname} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            # 'filters': ['sensitive_data'],  # TODO: Add in Phase 2
            'formatter': 'verbose',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': 'INFO',
    },
    'loggers': {
        'django': {
            'handlers': ['console'],
            'level': 'INFO',
            'propagate': False,
        },
        'ingestion': {
            'handlers': ['console'],
            'level': 'INFO',
            'propagate': False,
        },
    },
}

# Schema Version
SCHEMA_VERSION = 'v1'
SUPPORTED_SCHEMA_VERSIONS = ['v1']

# Compression
COMPRESSION_THRESHOLD = 1 * 1024 * 1024  # 1 MB
MAX_UNCOMPRESSED = 50 * 1024 * 1024      # 50 MB

# Queue Configuration
MAX_QUEUE_DEPTH = 10_000
MAX_BATCH_SIZE = 10_000
MAX_BATCH_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB

# Retention Policies
DLQ_RETENTION_DAYS = 7
IDEMPOTENCY_RETENTION_DAYS = 30
ARTIFACT_RETENTION_DAYS = 365
