.PHONY: run migrate makemigrations shell format lint check test test-features test-race coverage coverage-api process_ai snapshots company-snapshots station-snapshots restart stop backup backup-log backup-log-tail backup-cron-log

-include .env

SERVICE_NAME ?= petromaster-staging
WORKER_SERVICE_NAME ?= $(SERVICE_NAME)-celery
# The worker is optional (only needed with USE_CELERY=true); manage it with the
# API only once its unit is installed (see deploy/celery-worker.service).
# Where cron writes the backup script's output; override in .env or on the
# command line, e.g. make backup-log BACKUP_LOG=/path/to/backup_db.log
BACKUP_LOG ?= /opt/petromaster/production/logs/backup_db.log
SERVICES = $(SERVICE_NAME) $(if $(filter loaded,$(shell systemctl show -p LoadState --value $(WORKER_SERVICE_NAME) 2>/dev/null)),$(WORKER_SERVICE_NAME))

run:
	python3 manage.py runserver

# Runs the background tasks queued when USE_CELERY=true.
worker:
	python3 -m celery -A config worker --loglevel=info

migrate:
	python3 manage.py migrate

makemigrations:
	python3 manage.py makemigrations

shell:
	python3 manage.py shell

format:
	python3 -m isort .
	python3 -m black .

lint:
	python3 -m flake8

# Same tools without writing anything; fails if a file needs formatting (CI).
check:
	python3 -m isort --check-only --diff .
	python3 -m black --check --diff .
	python3 -m flake8

test:
	python3 -m pytest

# End-to-end business scenarios only (tests/features, `feature` marker).
test-features:
	python3 -m pytest -m feature

# Race-condition tests (tests/race, `race` marker): two requests hitting the
# same balance at once. They need real row locks, which SQLite lacks, so they
# run on a throwaway PostgreSQL container that is removed afterwards.
RACE_DB_PORT ?= 55432
RACE_DB_CONTAINER ?= petromaster-race-pg

test-race:
	docker run -d --rm --name $(RACE_DB_CONTAINER) -e POSTGRES_PASSWORD=postgres \
		-p 127.0.0.1:$(RACE_DB_PORT):5432 postgres:16-alpine >/dev/null
	@until docker exec $(RACE_DB_CONTAINER) pg_isready -h 127.0.0.1 -U postgres -q; do sleep 1; done
	RACE_DB_PORT=$(RACE_DB_PORT) DJANGO_SETTINGS_MODULE=config.settings_test_pg \
		python3 -m pytest -m race tests/race; \
	status=$$?; docker stop $(RACE_DB_CONTAINER) >/dev/null; exit $$status

# Run the whole suite and report code coverage (config in pyproject.toml).
# Writes a term summary plus an htmlcov/ report; fails under 80%.
coverage:
	python3 -m pytest --cov --cov-report=term-missing --cov-report=html --cov-fail-under=80

# The API layer (views, serializers, permissions, filters and the shared
# helpers they use) must stay fully covered, statements and branches.
API_COVERAGE_INCLUDE = apps/*/api/*,apps/*/v1/*,apps/shared/*,apps/stations/filters.py,configrations/*

coverage-api:
	python3 -m pytest --cov --cov-report=
	python3 -m coverage report --include="$(API_COVERAGE_INCLUDE)" --show-missing --skip-covered --fail-under=100

limit ?= 1

ifeq (process_ai,$(firstword $(MAKECMDGOALS)))
  PROCESS_AI_ARGS := $(wordlist 2,$(words $(MAKECMDGOALS)),$(MAKECMDGOALS))
  ifneq ($(PROCESS_AI_ARGS),)
    limit = $(PROCESS_AI_ARGS)
    $(eval $(PROCESS_AI_ARGS):;@:)
  endif
endif

process_ai:
	python3 manage.py process_ai_operations $(limit)

# Store a balance snapshot of every company and every station. Extra flags:
#   make snapshots SNAPSHOT_ARGS="--batch-size 10 --pause 0.5"
SNAPSHOT_ARGS ?=

snapshots: company-snapshots station-snapshots

company-snapshots:
	python3 manage.py generate_company_snapshots $(SNAPSHOT_ARGS)

station-snapshots:
	python3 manage.py generate_station_snapshots $(SNAPSHOT_ARGS)

# pg_dump the DB_* database from .env into backups/.
backup:
	bash scripts/backup_db.sh

# Follow the backup log live (Ctrl+C to stop).
backup-log:
	tail -f $(BACKUP_LOG)

# Last lines of the backup log; make backup-log-tail lines=100
lines ?= 50
backup-log-tail:
	tail -n $(lines) $(BACKUP_LOG)

# Today's cron runs of the backup job, to check cron is starting it.
backup-cron-log:
	journalctl -u cron --since today | grep backup_db

restart:
	sudo systemctl restart $(SERVICES)
	sudo systemctl --no-pager --full status $(SERVICES)

stop:
	sudo systemctl stop $(SERVICES)
	sudo systemctl --no-pager --full status $(SERVICES)