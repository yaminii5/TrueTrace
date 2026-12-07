# ProductEnsure Monorepo Commands (Native Local Dev First; Docker reserved for Phase 9)

.PHONY: help backend-lint backend-typecheck backend-test backend-dev celery-worker celery-beat frontend-dev migrate seed-demo docker-up docker-down

PYTHON := backend/.venv/Scripts/python.exe
ifeq ($(wildcard $(PYTHON)),)
	PYTHON := python
endif

help:
	@echo "Available targets:"
	@echo "  backend-dev        Run FastAPI dev server on 127.0.0.1:8000"
	@echo "  frontend-dev       Run React/Vite dev server on localhost:5173"
	@echo "  backend-lint       Run Ruff linter on backend"
	@echo "  backend-typecheck  Run mypy --strict on backend/src"
	@echo "  backend-test       Run pytest suite"
	@echo "  migrate            Run Alembic upgrade head (Phase 1+)"
	@echo "  seed-demo          Run database seed script (Phase 1+)"
	@echo "  docker-up          Start full container stack via infra/docker-compose.yml (Phase 9)"
	@echo "  docker-down        Stop container stack (Phase 9)"

backend-dev:
	cd backend && ../$(PYTHON) -m uvicorn productensure.main:app --reload --host 127.0.0.1 --port 8000

celery-worker:
	cd backend && ../$(PYTHON) -m celery -A productensure.workers.celery_app:celery_app worker --loglevel=info --pool=solo

celery-beat:
	cd backend && ../$(PYTHON) -m celery -A productensure.workers.celery_app:celery_app beat --loglevel=info

frontend-dev:
	cd frontend && npm run dev

backend-lint:
	cd backend && ../$(PYTHON) -m ruff check src tests

backend-typecheck:
	cd backend && ../$(PYTHON) -m mypy --strict src

backend-test:
	cd backend && ../$(PYTHON) -m pytest

migrate:
	cd backend && ../$(PYTHON) -m alembic upgrade head

seed-demo:
	cd backend && ../$(PYTHON) -m scripts.seed --demo

docker-up:
	docker compose -f infra/docker-compose.yml up -d

docker-down:
	docker compose -f infra/docker-compose.yml down
