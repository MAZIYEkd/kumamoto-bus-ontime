# make local SNAPSHOTS=folder [TIMETABLES=folder] [STORE=data] [PORT=8000]
SNAPSHOTS ?= snapshots
TIMETABLES ?=
STORE ?= data
PORT ?= 8000

.PHONY: local check web package

# The whole system on a folder of collected snapshots, without an AWS account.
local: .venv web/dist/index.html
	.venv/bin/busontime local $(SNAPSHOTS) --store $(STORE) --port $(PORT) \
		$(if $(TIMETABLES),--timetables $(TIMETABLES))

check: .venv web/dist/index.html
	.venv/bin/ruff check .
	.venv/bin/ruff format --check .
	.venv/bin/pytest
	npm --prefix web run check
	npm --prefix web test
	terraform -chdir=infra fmt -check -recursive

web: web/dist/index.html

package:
	scripts/package.sh

.venv: pyproject.toml uv.lock
	uv sync --frozen
	@touch .venv

web/node_modules: web/package-lock.json
	npm --prefix web ci
	@touch web/node_modules

web/dist/index.html: web/node_modules $(shell find web/src -type f) web/build.mjs
	npm --prefix web run build
