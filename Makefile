.PHONY: help install test test-app test-host test-tools lint fmt build run stop chaos-crash chaos-unhealthy report tf-fmt tf-validate

IMAGE ?= gameday:local
TOKEN ?= local-chaos-token

help: ## list targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-16s %s\n", $$1, $$2}'

install: ## install dev dependencies
	pip install -r app/requirements-dev.txt

test: test-app test-host test-tools ## run every test suite

test-app: ## Flask service unit tests
	cd app && python -m pytest -q

test-host: ## deploy/rollback/watchdog behaviour tests (fake docker)
	python -m pytest -q tests/host

test-tools: ## measurement tooling tests
	python -m pytest -q tests/tools

lint: ## ruff + shellcheck
	cd app && ruff check . && ruff format --check .
	ruff check tools tests
	shellcheck -x -e SC1091 deploy/host/*.sh scripts/*/*.sh

fmt: ## auto-format Python and Terraform
	cd app && ruff format .
	ruff format tools tests
	terraform fmt -recursive infra

build: ## build the runtime image
	docker build -t $(IMAGE) --build-arg APP_VERSION=local app

run: build ## run locally on :8080 with chaos endpoints enabled
	docker rm -f gameday-local >/dev/null 2>&1 || true
	docker run -d --init --name gameday-local --restart unless-stopped -p 8080:8080 \
	  -e CHAOS_ENABLED=true -e CHAOS_TOKEN=$(TOKEN) $(IMAGE)
	@echo "http://localhost:8080/health"

stop: ## stop the local container
	docker rm -f gameday-local

chaos-crash: ## local drill: crash the container and time Docker's restart
	python tools/measure.py watch --url http://localhost:8080 --scenario crash --mode automated \
	  --out results/local-crash-$$(date +%s).json & \
	sleep 1; curl -fsS -X POST -H "X-Chaos-Token: $(TOKEN)" localhost:8080/chaos/crash; wait

chaos-unhealthy: ## local drill: make /health fail (recover with: docker restart gameday-local)
	curl -fsS -X POST -H "X-Chaos-Token: $(TOKEN)" localhost:8080/chaos/unhealthy

report: ## before/after table from results/
	python tools/report.py results/

tf-fmt: ## terraform fmt check
	terraform fmt -check -recursive infra

tf-validate: ## terraform validate (no backend)
	cd infra/terraform && terraform init -backend=false -input=false >/dev/null && terraform validate
	cd infra/bootstrap && terraform init -backend=false -input=false >/dev/null && terraform validate
