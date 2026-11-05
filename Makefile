.PHONY: check lint format test build

check: lint
	uv run --no-sync python scripts/check_repository.py
	uv run --no-sync ruff format --check src tests scripts examples

lint:
	uv run --no-sync ruff check src tests scripts examples

format:
	uv run --no-sync ruff format src tests scripts examples

test:
	uv run --no-sync pytest -q -ra

build:
	uv build
	uv run --no-sync python scripts/check_distribution.py dist
