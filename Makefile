.PHONY: run-api run-worker run-beat migrate test fmt all clean

run-api:
	uvicorn pioneer_service.asgi:application --reload --port 8030

run-worker:
	celery -A pioneer_service worker -l INFO -Q ingestion,export

run-beat:
	celery -A pioneer_service beat -l INFO

migrate:
	python manage.py makemigrations
	python manage.py migrate
	@echo "Applying RLS policies..."
	@if [ -f sql/enable_rls.sql ]; then \
		psql $(DATABASE_URL) -f sql/enable_rls.sql || echo "RLS script not found or failed"; \
	fi

test:
	pytest tests/ -v --cov=ingestion --cov=evidence --cov=middleware --cov-report=html

fmt:
	ruff check --fix .
	black .

clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete
	find . -type d -name "*.egg-info" -exec rm -rf {} + 2>/dev/null || true
	rm -rf htmlcov .coverage .pytest_cache

all: fmt test migrate

