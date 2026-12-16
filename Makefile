SHELL := /bin/bash

.PHONY: install run unit snapshot test

install:
	bash install.sh

run:
	cd telegram-api && bash run.sh

unit:
	cd telegram-api && .venv/bin/python -m pytest -q -m unit

snapshot:
	cd telegram-api && .venv/bin/python -m pytest -q tests/integration/api/test_api_openapi_snapshot.py

test: unit snapshot
