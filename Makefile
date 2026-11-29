# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

SHELL=/bin/bash

.DEFAULT_GOAL := default

.PHONY: \
	help default clean build dist-embed test test-js test-py kill \
	publish-npm publish-pypi pydoc typedoc docs \
	examples examples\:prod examples-local agent agent-node agent-node-local agent-node-dist agent-notebook agent-document dev-notebook dev-document jupyter-server agent-serve \
	docker-build docker-push docker-release agent-runtime-docker-build agent-runtime-docker-push agent-runtime-docker-release node-agent-artifact-build node-agent-docker-build agent-node-docker-build agent-node-docker-push agent-node-docker-start agent-node-docker-stop agent-node-docker-logs \
	agents list-specs specs specs-clone specs-generate specs-format \
	specs-sandbox-variants specs-manifests specs-manifests-check specs-ui-frontend-tools \
	agent-full agent-simple agent-data-acquisition agent-financial agent-demo agent-example-nocodemode

AGENTSPECS_REPO ?= https://github.com/datalayer/agentspecs.git
AGENTSPECS_DIR ?= agentspecs
AGENTSPECS_BRANCH ?= feat/apps-next

AGENT_SERVE_ID ?= data-acquisition
AGENT_SERVE_NAME ?= dla-1
AGENT_SERVE_PROTOCOL ?= vercel-ai

DOCKER_IMAGE ?= datalayer/agent-node
AGENT_RUNTIME_IMAGE ?= datalayer/agent-runtime
DOCKER_TAG ?= latest
DOCKER_PLATFORM ?=

# ─── Examples URL configuration ───────────────────────────────────────────
# These variables mirror the env vars consumed by `datalayer-core`
# (see `datalayer_core/utils/urls.py`), so the Python agent-runtimes server
# and any code that uses `DatalayerURLs.from_environment(...)` pick them up
# automatically.
#
# `make examples`        → local-first dev mode (local agent-runtimes + local
#                          jupyter-server). No remote URLs are injected.
# `make examples:prod`   → explicit remote mode using DATALAYER_* defaults.
# `make example-local`   → local Plane stack started via `plane local`. All
#                          requests (http + ws) target local servers. Ports
#                          match `services/plane/datalayer_plane/sbin/local.sh`.
#                          Override any individual URL on the command line.

# Production defaults (see DEFAULT_DATALAYER_* in datalayer_core/utils/urls.py).
# One URL per service; they share the same production host by default.
DATALAYER_DEFAULT_URL      ?= https://core1.datalayer.run
DATALAYER_IAM_URL          ?= $(DATALAYER_DEFAULT_URL)
DATALAYER_RUNTIMES_URL     ?= https://run1.datalayer.run
DATALAYER_AGENT_RUNTIMES_URL ?= $(DATALAYER_RUNTIMES_URL)
DATALAYER_SPACER_URL       ?= $(DATALAYER_DEFAULT_URL)
DATALAYER_LIBRARY_URL      ?= $(DATALAYER_DEFAULT_URL)
DATALAYER_MANAGER_URL      ?= $(DATALAYER_DEFAULT_URL)
DATALAYER_AI_AGENTS_URL    ?= https://run1.datalayer.run
DATALAYER_AI_INFERENCE_URL ?= https://run1.datalayer.run
DATALAYER_MCP_SERVER_URL ?= https://run1.datalayer.run/mcp
# DATALAYER_OTEL_URL is the *export* endpoint (where runtimes/agents SEND
# telemetry). DATALAYER_OTEL_IN_URL is the *consume* endpoint (where the UI
# READS telemetry from). They usually match, but differ for local dev: when
# runtimes run in the cloud they export to prod, so the local UI must consume
# from prod too. Defaults to DATALAYER_OTEL_URL when unset.
DATALAYER_OTEL_URL         ?= $(DATALAYER_DEFAULT_URL)
DATALAYER_OTEL_IN_URL      ?= $(DATALAYER_OTEL_URL)
DATALAYER_GROWTH_URL       ?= $(DATALAYER_DEFAULT_URL)
DATALAYER_SUCCESS_URL      ?= $(DATALAYER_DEFAULT_URL)
DATALAYER_STATUS_URL       ?= $(DATALAYER_DEFAULT_URL)
DATALAYER_SUPPORT_URL      ?= $(DATALAYER_DEFAULT_URL)

# Local Plane ports (see services/plane/datalayer_plane/sbin/local.sh).
PLANE_LOCAL_IAM_URL          ?= http://localhost:9700
PLANE_LOCAL_RUNTIMES_URL     ?= http://localhost:9500
# Agent APIs (/api/v1/agents) are served by the local agent-runtimes dev
# server started by `npm run examples`, not by Plane runtimes (9500).
PLANE_LOCAL_AGENT_RUNTIMES_URL ?= http://localhost:8765
PLANE_LOCAL_SPACER_URL       ?= http://localhost:9900
PLANE_LOCAL_LIBRARY_URL      ?= http://localhost:9800
PLANE_LOCAL_MANAGER_URL      ?= http://localhost:2100
PLANE_LOCAL_AI_AGENTS_URL    ?= http://localhost:4400
PLANE_LOCAL_AI_INFERENCE_URL ?= http://localhost:4450
PLANE_LOCAL_MCP_SERVER_URL ?= http://localhost:4404/mcp
PLANE_LOCAL_GROWTH_URL       ?= http://localhost:6660
PLANE_LOCAL_SUCCESS_URL      ?= http://localhost:3300
PLANE_LOCAL_STATUS_URL       ?= http://localhost:4785
PLANE_LOCAL_SUPPORT_URL      ?= http://localhost:2200
# Plane local has no single umbrella URL; we point RUN_URL at IAM by convention.
PLANE_LOCAL_RUN_URL          ?= $(PLANE_LOCAL_IAM_URL)
PLANE_LOCAL_OTEL_URL         ?= http://localhost:7800
# Consume telemetry from PROD in local dev: cloud runtimes export to prod, so
# the local UI must READ metrics/traces from prod (localhost:7800 has no data).
PLANE_LOCAL_OTEL_IN_URL      ?= https://core1.datalayer.run
PLANE_LOCAL_JUPYTER_SERVER_URL ?= http://localhost:8686/api/jupyter-server

# Env var block exported to both Python (agent-runtimes server) and Vite UI.
EXAMPLES_PROD_ENV = \
	DATALAYER_IAM_URL=$(DATALAYER_IAM_URL) \
	DATALAYER_RUNTIMES_URL=$(DATALAYER_RUNTIMES_URL) \
	DATALAYER_AGENT_RUNTIMES_URL=$(DATALAYER_AGENT_RUNTIMES_URL) \
	DATALAYER_SPACER_URL=$(DATALAYER_SPACER_URL) \
	DATALAYER_LIBRARY_URL=$(DATALAYER_LIBRARY_URL) \
	DATALAYER_MANAGER_URL=$(DATALAYER_MANAGER_URL) \
	DATALAYER_AI_AGENTS_URL=$(DATALAYER_AI_AGENTS_URL) \
	DATALAYER_AI_INFERENCE_URL=$(DATALAYER_AI_INFERENCE_URL) \
	DATALAYER_MCP_SERVER_URL=$(DATALAYER_MCP_SERVER_URL) \
	DATALAYER_OTEL_URL=$(DATALAYER_OTEL_URL) \
	DATALAYER_OTEL_IN_URL=$(DATALAYER_OTEL_IN_URL) \
	DATALAYER_GROWTH_URL=$(DATALAYER_GROWTH_URL) \
	DATALAYER_SUCCESS_URL=$(DATALAYER_SUCCESS_URL) \
	DATALAYER_STATUS_URL=$(DATALAYER_STATUS_URL) \
	DATALAYER_SUPPORT_URL=$(DATALAYER_SUPPORT_URL) \
	VITE_DATALAYER_IAM_URL=$(DATALAYER_IAM_URL) \
	VITE_DATALAYER_RUNTIMES_URL=$(DATALAYER_RUNTIMES_URL) \
	VITE_DATALAYER_SPACER_URL=$(DATALAYER_SPACER_URL) \
	VITE_DATALAYER_AI_INFERENCE_URL=$(DATALAYER_AI_INFERENCE_URL) \
	VITE_DATALAYER_AGENT_RUNTIMES_URL=$(DATALAYER_AGENT_RUNTIMES_URL) \
	VITE_BASE_URL=$(DATALAYER_AGENT_RUNTIMES_URL) \
	VITE_OTEL_BASE_URL=$(DATALAYER_OTEL_URL) \
	VITE_OTEL_IN_BASE_URL=$(DATALAYER_OTEL_IN_URL)

EXAMPLE_LOCAL_ENV = \
	DATALAYER_IAM_URL=$(PLANE_LOCAL_IAM_URL) \
	DATALAYER_RUNTIMES_URL=$(PLANE_LOCAL_RUNTIMES_URL) \
	DATALAYER_AGENT_RUNTIMES_URL=$(PLANE_LOCAL_AGENT_RUNTIMES_URL) \
	DATALAYER_SPACER_URL=$(PLANE_LOCAL_SPACER_URL) \
	DATALAYER_LIBRARY_URL=$(PLANE_LOCAL_LIBRARY_URL) \
	DATALAYER_MANAGER_URL=$(PLANE_LOCAL_MANAGER_URL) \
	DATALAYER_AI_AGENTS_URL=$(PLANE_LOCAL_AI_AGENTS_URL) \
	DATALAYER_AI_INFERENCE_URL=$(PLANE_LOCAL_AI_INFERENCE_URL) \
	DATALAYER_MCP_SERVER_URL=$(PLANE_LOCAL_MCP_SERVER_URL) \
	DATALAYER_OTEL_URL=$(PLANE_LOCAL_OTEL_URL) \
	DATALAYER_OTEL_IN_URL=$(PLANE_LOCAL_OTEL_IN_URL) \
	DATALAYER_GROWTH_URL=$(PLANE_LOCAL_GROWTH_URL) \
	DATALAYER_SUCCESS_URL=$(PLANE_LOCAL_SUCCESS_URL) \
	DATALAYER_STATUS_URL=$(PLANE_LOCAL_STATUS_URL) \
	DATALAYER_SUPPORT_URL=$(PLANE_LOCAL_SUPPORT_URL) \
	VITE_DATALAYER_IAM_URL=$(PLANE_LOCAL_IAM_URL) \
	VITE_DATALAYER_RUNTIMES_URL=$(PLANE_LOCAL_RUNTIMES_URL) \
	VITE_DATALAYER_SPACER_URL=$(PLANE_LOCAL_SPACER_URL) \
	VITE_DATALAYER_LIBRARY_URL=$(PLANE_LOCAL_LIBRARY_URL) \
	VITE_DATALAYER_AI_AGENTS_URL=$(PLANE_LOCAL_AI_AGENTS_URL) \
	VITE_DATALAYER_AI_INFERENCE_URL=$(PLANE_LOCAL_AI_INFERENCE_URL) \
	VITE_DATALAYER_MCP_SERVER_URL=$(PLANE_LOCAL_MCP_SERVER_URL) \
	VITE_DATALAYER_GROWTH_URL=$(PLANE_LOCAL_GROWTH_URL) \
	VITE_DATALAYER_SUCCESS_URL=$(PLANE_LOCAL_SUCCESS_URL) \
	VITE_DATALAYER_SUPPORT_URL=$(PLANE_LOCAL_SUPPORT_URL) \
	VITE_DATALAYER_AGENT_RUNTIMES_URL=$(PLANE_LOCAL_AGENT_RUNTIMES_URL) \
	VITE_JUPYTER_SERVER_URL=$(PLANE_LOCAL_JUPYTER_SERVER_URL) \
	VITE_BASE_URL=$(PLANE_LOCAL_AGENT_RUNTIMES_URL) \
	VITE_OTEL_BASE_URL=$(PLANE_LOCAL_OTEL_URL) \
	VITE_OTEL_IN_BASE_URL=$(PLANE_LOCAL_OTEL_IN_URL)

# Local-first defaults used by `make examples`.
# Keep agent routes pointed to the locally launched agent-runtimes server,
# regardless of any DATALAYER_* environment variables exported in the shell.
# The planes are the ones @datalayer/core ships as defaults: IAM on the control
# plane, runtimes and inference on the runtimes plane. Inference was pinned
# to prod1 here after it moved to r1, and every in-page agent failed to reach it.
EXAMPLES_LOCAL_ENV = \
	VITE_DATALAYER_IAM_URL=https://core1.datalayer.run \
	VITE_DATALAYER_RUNTIMES_URL=https://run1.datalayer.run \
	VITE_DATALAYER_AI_INFERENCE_URL=https://run1.datalayer.run \
	DATALAYER_AGENT_RUNTIMES_URL=http://localhost:8765 \
	VITE_DATALAYER_AGENT_RUNTIMES_URL=http://localhost:8765 \
	VITE_BASE_URL=http://localhost:8765 \
	VITE_BASE_URL_NO_CODEMODE=http://localhost:8765 \
	VITE_BASE_URL_CODEMODE=http://localhost:8766

BEDROCK_ENV = \
	AWS_ACCESS_KEY_ID=$${DATALAYER_BEDROCK_AWS_ACCESS_KEY_ID:-$${AWS_ACCESS_KEY_ID}} \
	AWS_SECRET_ACCESS_KEY=$${DATALAYER_BEDROCK_AWS_SECRET_ACCESS_KEY:-$${AWS_SECRET_ACCESS_KEY}} \
	AWS_DEFAULT_REGION=$${DATALAYER_BEDROCK_AWS_DEFAULT_REGION:-$${AWS_DEFAULT_REGION}}

RUFF_TARGETS = \
	agent_runtimes/specs/voices.py \
	agent_runtimes/specs/scenes.py \
	agent_runtimes/specs/agents/ \
	agent_runtimes/specs/teams/ \
	agent_runtimes/specs/skills.py \
	agent_runtimes/specs/backend_tools.py \
	agent_runtimes/specs/frontend_tools.py \
	agent_runtimes/specs/envvars.py \
	agent_runtimes/specs/ui.py \
	agent_runtimes/specs/ui_renderers.py \
	agent_runtimes/specs/runtime_engines.py \
	agent_runtimes/specs/protocols.py \
	agent_runtimes/specs/frames.py \
	agent_runtimes/specs/cogs.py \
	agent_runtimes/specs/harnesses.py \
	agent_runtimes/specs/session_files.py \
	agent_runtimes/specs/policies.py \
	agent_runtimes/specs/standards.py \
	agent_runtimes/specs/guards.py \
	agent_runtimes/specs/gates.py \
	agent_runtimes/specs/tracks.py \
	agent_runtimes/specs/ops.py \
	agent_runtimes/specs/apps.py \
	agent_runtimes/specs/actions.py \
	agent_runtimes/specs/models.py \
	agent_runtimes/specs/model_providers.py \
	agent_runtimes/specs/memory.py \
	agent_runtimes/specs/decisions.py \
	agent_runtimes/specs/strategies.py \
	agent_runtimes/specs/benchmarks.py \
	agent_runtimes/specs/evals.py \
	agent_runtimes/specs/triggers.py \
	agent_runtimes/specs/outputs.py \
	agent_runtimes/specs/notifications.py \
	agent_runtimes/specs/battles.py \
	agent_runtimes/specs/stages.py \
	agent_runtimes/specs/identities.py \
	agent_runtimes/mcp/catalog_mcp_servers.py \
	agent_runtimes/mcp/__init__.py

# ─── Colored step banners ─────────────────────────────────────────────────
# Used by `make specs` (and related targets) to make each generation step
# visible in long logs.
CYAN   := \033[1;36m
GREEN  := \033[1;32m
YELLOW := \033[1;33m
BOLD   := \033[1m
RESET  := \033[0m

# Usage: $(call step,Title)
define step
	@printf '\n$(CYAN)━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━$(RESET)\n'
	@printf '$(CYAN)▶ $(BOLD)%s$(RESET)\n' "$(1)"
	@printf '$(CYAN)━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━$(RESET)\n'
endef

help: ## display this help
	@awk 'BEGIN {FS = ":.*##"; printf "\nUsage:\n  make \033[36m<target>\033[0m\n"} /^[a-zA-Z_-]+:.*?##/ { printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2 } /^##@/ { printf "\n\033[1m%s\033[0m\n", substr($$0, 5) } ' $(MAKEFILE_LIST)

default: help ## default target is help

clean: ## clean
	npm run clean

build: ## build
	npm run build

build-embed: dist-embed ## build-embed

build-lib: ## build-lib
	npm run build:lib

dist-embed: ## dist-embed – build the embed bundle (dist-embed/) from this tree, replacing any there; nothing is taken from npm
	node scripts/dist-embed.mjs --force

test: test-js test-py ## run tests

test-js: ## run js tests
	npm test

test-py: ## run python tests
	python -m pytest

kill:
	npm run kill


publish-npm: clean build-lib ## publish-npm
	npm publish
	echo open https://www.npmjs.com/package/@datalayer/agent-runtimes

publish-pypi: clean build # publish the pypi package
	git clean -fdx -e dist -e agent_runtimes/static/dist && \
		python -m build --sdist --wheel --outdir python-dist
	@exec echo
	@exec echo twine upload ./python-dist/*
	@exec echo
	@exec echo https://pypi.org/project/agent-runtimes/#history


pydoc: # pydoc
	rm -fr docs/docs/python_api
	python -m pydoc_markdown.main
	echo -e "label: Python API\nposition: 4" > docs/docs/python_api/_category_.yml

typedoc: # typedoc
	npm run typedoc
	echo -e "label: TypeScript API\nposition: 5" > docs/docs/typescript_api/_category_.yml

docs: pydoc typedoc ## build the api docs and serve the docs
	cd docs && npm run start

start: ## start – local-first (local agent-runtimes + local jupyter-server)
	$(BEDROCK_ENV) \
	$(EXAMPLES_LOCAL_ENV) \
		npm run examples

examples: ## examples – local-first (local agent-runtimes + local jupyter-server)
	$(BEDROCK_ENV) \
	$(EXAMPLES_LOCAL_ENV) \
		npm run examples

examples\:prod: ## examples – dev server pointed at core1.datalayer.run (and run1.datalayer.run for datalayer-runtimes)
	$(BEDROCK_ENV) \
	$(EXAMPLES_PROD_ENV) \
		npm run examples

examples-local: ## examples-local – dev server with all requests (http + ws) pointed at local `plane local` servers (override per-service URLs via PLANE_LOCAL_*_URL)
	$(BEDROCK_ENV) \
	$(EXAMPLE_LOCAL_ENV) \
		npm run examples:codemode

agent: # agent - open agent.html with vite dev server
	$(BEDROCK_ENV) npm run start:agent

agent-node: ## agent-node – develop Agent Node UI + local server (Vite HMR + Python), prod backend
	$(BEDROCK_ENV) \
	DATALAYER_AI_INFERENCE_URL=$(PLANE_LOCAL_AI_INFERENCE_URL) \
	VITE_DATALAYER_AI_INFERENCE_URL=$(PLANE_LOCAL_AI_INFERENCE_URL) \
	AGENT_RUNTIMES_NODE=true \
	AGENT_RUNTIMES_INFERENCE_PROVIDER_OVERRIDE=$${AGENT_RUNTIMES_INFERENCE_PROVIDER_OVERRIDE:-datalayer} \
		npm run start:agent-node

agent-node-local: ## agent-node-local – Agent Node dev (Vite HMR + Python) against local `plane local` services (PLANE_LOCAL_*_URL defaults)
	$(BEDROCK_ENV) \
	$(EXAMPLE_LOCAL_ENV) \
	AGENT_RUNTIMES_NODE=true \
	AGENT_RUNTIMES_INFERENCE_PROVIDER_OVERRIDE=$${AGENT_RUNTIMES_INFERENCE_PROVIDER_OVERRIDE:-datalayer} \
		npm run start:agent-node

agent-node-dist: ## agent-node-dist – run a real Agent Node (Python server + built UI, no Vite) against `plane local` services; registers to runtimes ($(PLANE_LOCAL_RUNTIMES_URL)) with heartbeat/health, then evicted when stopped
	@if [ ! -d dist ] && [ ! -d agent_runtimes/static/dist ]; then \
		echo "No built frontend found — running 'npm run build' first (one-time)..."; \
		$(MAKE) build; \
	fi
	@echo ""
	@echo "Starting local Agent Node at http://localhost:8765"
	@echo "Registering to local runtimes: $(PLANE_LOCAL_RUNTIMES_URL)"
	@echo "Prerequisite: run 'plane local' in another terminal so IAM ($(PLANE_LOCAL_IAM_URL)) and runtimes ($(PLANE_LOCAL_RUNTIMES_URL)) are up."
	@echo "Stop with Ctrl-C — the node stops sending health and is evicted from the runtimes registry."
	@echo ""
	$(BEDROCK_ENV) \
	$(EXAMPLE_LOCAL_ENV) \
	AGENT_RUNTIMES_NODE=true \
	AGENT_RUNTIMES_INFERENCE_PROVIDER_OVERRIDE=$${AGENT_RUNTIMES_INFERENCE_PROVIDER_OVERRIDE:-datalayer} \
		python -m agent_runtimes serve --node --host 0.0.0.0 --port 8765 --log-level info

agent-notebook: # agent-notebook - open agent-notebook.html with vite dev server
	$(BEDROCK_ENV) npm run start:agent-notebook

agent-document: # agent-document - open agent-document.html with vite dev server
	$(BEDROCK_ENV) npm run start:agent-document

dev-notebook: ## dev-notebook – /notebook UI in DEV mode (agent-runtimes server + jupyter-server + vite serving agent-notebook.html)
	$(BEDROCK_ENV) npm run start:agent-notebook

dev-document: ## dev-document – /document UI in DEV mode (agent-runtimes server + jupyter-server + vite serving agent-document.html)
	$(BEDROCK_ENV) npm run start:agent-document

jupyter-server: # jupyter-server
	npm run jupyter:start

agent-serve: # agent-server
	@$(BEDROCK_ENV) agent-runtimes serve \
	  --agent-id $(AGENT_SERVE_ID) \
	  --agent-name $(AGENT_SERVE_NAME) \
	  --protocol $(AGENT_SERVE_PROTOCOL) \
	  --mcp-servers tavily \
	  --codemode \
	  --skills github,pdf \
	  --no-config-mcp-servers \
	  --host 0.0.0.0 \
	  --port 8765 \
	  --debug

docker-build: ## build Agent Node Docker image (override DOCKER_IMAGE/DOCKER_TAG/DOCKER_PLATFORM)
	docker build $(if $(DOCKER_PLATFORM),--platform $(DOCKER_PLATFORM),) -t $(DOCKER_IMAGE):$(DOCKER_TAG) -f docker/Dockerfile.agent-node .

docker-push: ## push Docker image
	docker push $(DOCKER_IMAGE):$(DOCKER_TAG)

docker-release: docker-build docker-push ## build and push Docker image

agent-runtime-docker-build: ## build Agent Runtime (headless) Docker image (override AGENT_RUNTIME_IMAGE/DOCKER_TAG/DOCKER_PLATFORM)
	docker build $(if $(DOCKER_PLATFORM),--platform $(DOCKER_PLATFORM),) -t $(AGENT_RUNTIME_IMAGE):$(DOCKER_TAG) -f docker/Dockerfile.agent-runtime .

agent-runtime-docker-push: ## push Agent Runtime Docker image
	docker push $(AGENT_RUNTIME_IMAGE):$(DOCKER_TAG)

agent-runtime-docker-release: agent-runtime-docker-build agent-runtime-docker-push ## build and push Agent Runtime Docker image

node-agent-artifact-build: ## build frontend artifacts for agent-node Docker image
	VITE_APP_TARGET=agent-node $(MAKE) build

node-agent-docker-build: node-agent-artifact-build docker-build ## build agent-node Docker image from prebuilt artifacts

agent-node-docker-build: node-agent-docker-build ## alias for node-agent-docker-build

agent-node-docker-push: docker-push ## push Agent Node Docker image (defaults: DOCKER_IMAGE=datalayer/agent-node, DOCKER_TAG=latest)

agent-node-docker-start: ## start Agent Node Docker container detached (persisted until explicit stop); name=agent-node-example
	@docker rm -f agent-node-example >/dev/null 2>&1 || true
	docker run -d --name agent-node-example -p 8765:8765 -e AGENT_RUNTIMES_NODE=true -e AGENT_RUNTIMES_INFERENCE_PROVIDER_OVERRIDE=datalayer $(DOCKER_IMAGE):$(DOCKER_TAG)
	@echo ""
	@echo "Agent Node started. Connect at: http://localhost:8765"
	@echo "Stop with: make agent-node-docker-stop"
	@echo "Logs with: make agent-node-docker-logs"

agent-node-docker-stop: ## force-stop and delete the agent-node-example Docker container
	docker rm -f agent-node-example

agent-node-docker-logs: ## tail logs from the agent-node-example Docker container
	docker logs -f agent-node-example

agents: # agents
	agent-runtimes list-agents \
	  --host 0.0.0.0 \
	  --port 8765

agent-full: # agent-full
	@$(BEDROCK_ENV) \
		agent --eggs --agentspec-id skills-agent

agent-simple: # agent-simple
	@$(BEDROCK_ENV) \
		agent --eggs --agentspec-id chat-agent

agent-demo-codemode: # agent-demo-codemode
	@$(BEDROCK_ENV) \
	GOOGLE_OAUTH_CLIENT_ID=${OPENTEAMS_DEMO_GOOGLE_CLIENT_ID} \
	GOOGLE_OAUTH_CLIENT_SECRET=${OPENTEAMS_DEMO_GOOGLE_CLIENT_SECRET} \
		agent \
		  --suggestions "List files located in the sales-data folder of my Google Drive account (eric@datalayer.io),Aggregate all CSV files located in the sales-data folder of my Google Drive account (eric@datalayer.io) into a single file named sales_21-25.csv and save this aggregated file in the sales-data directory of the echarles/openteams-codemode-demo repository." \
		  --agentspec-id gallery-information-routing

agent-demo-nocodemode: # agent-demo-nocodemode
	@$(BEDROCK_ENV) \
	GOOGLE_OAUTH_CLIENT_ID=${OPENTEAMS_DEMO_GOOGLE_CLIENT_ID} \
	GOOGLE_OAUTH_CLIENT_SECRET=${OPENTEAMS_DEMO_GOOGLE_CLIENT_SECRET} \
		agent \
		--agentspec-id gallery-information-routing \
		--suggestions "List files located in the sales-data folder of my Google Drive account (eric@datalayer.io),Aggregate all CSV files located in the sales-data folder of my Google Drive account (eric@datalayer.io) into a single file named sales_21-25.csv and save this aggregated file in the sales-data directory of the echarles/openteams-codemode-demo repository." \
		--no-codemode

list-specs: # list specs
	agent-runtimes list-specs

specs: specs-clone specs-sandbox-variants specs-generate specs-format ## generate Python and TypeScript code from YAML specifications (agents, teams, scenes, frames, cogs, ops, guards, gates, tracks, battles, stages, identities, applications, MCP servers, skills, envvars)
	# After its prerequisites, not beside them: with make -j the export would read half-written specs.
	$(MAKE) specs-manifests

PLUGIN_MANIFESTS_ARGS = \
	--json-output src/specs/pluginManifests.generated.json \
	--typescript-output src/specs/pluginManifests.generated.ts

specs-manifests: ## export the protocol and harness plugins' Reactor manifests, filled from the generated specs, for the npm package
	$(call step,Exporting the protocol and harness plugin manifests)
	python scripts/codegen/export_plugin_manifests.py $(PLUGIN_MANIFESTS_ARGS)

specs-ui-frontend-tools: ## export the frontend tools each UI plugin contributes (name, description), read from the plugins, into src/specs/uiFrontendTools.generated.ts
	$(call step,Exporting the UI plugins' frontend tools)
	WRITE_UI_FRONTEND_TOOLS=1 npx vitest run src/apps/__tests__/ui-frontend-tools.test.ts

specs-manifests-check: ## fail when the exported plugin manifests are not what the specs give
	python scripts/codegen/export_plugin_manifests.py --check $(PLUGIN_MANIFESTS_ARGS)

specs-sandbox-variants: ## scaffold the Python Runner agent specs, one per supported sandbox variant
	$(call step,Generating the Python Runner agents)
	python scripts/codegen/generate_sandbox_agents.py \
	  --agents-dir $(AGENTSPECS_DIR)/agentspecs/agents

specs-clone: ## clone/update agentspecs repository
	$(call step,Cloning agentspecs repository ($(AGENTSPECS_BRANCH)))
	@if [ ! -d "$(AGENTSPECS_DIR)" ]; then \
		git clone $(AGENTSPECS_REPO) $(AGENTSPECS_DIR); \
	else \
		cd $(AGENTSPECS_DIR) && git fetch origin; \
	fi
	@cd $(AGENTSPECS_DIR) && git checkout $(AGENTSPECS_BRANCH) && git merge --ff-only origin/$(AGENTSPECS_BRANCH)

specs-generate: ## generate all Python and TypeScript specs from YAML
	$(call step,Generating agent specifications)
	python scripts/codegen/generate_agents.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/agents \
	  --python-output agent_runtimes/specs/agents.py \
	  --typescript-output src/specs/agents.ts \
	  --subfolder-structure
	$(call step,Generating team specifications)
	python scripts/codegen/generate_teams.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/teams \
	  --python-output agent_runtimes/specs/teams.py \
	  --typescript-output src/specs/teams.ts \
	  --subfolder-structure
	$(call step,Generating MCP server specifications)
	python scripts/codegen/generate_mcp_servers.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/mcp-servers \
	  --python-output agent_runtimes/mcp/catalog_mcp_servers.py \
	  --typescript-output src/specs/mcpServers.ts
	$(call step,Generating skill specifications)
	python scripts/codegen/generate_skills.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/skills \
	  --python-output agent_runtimes/specs/skills.py \
	  --typescript-output src/specs/skills.ts
	$(call step,Generating backend tool specifications)
	python scripts/codegen/generate_backend_tools.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/backend-tools \
	  --python-output agent_runtimes/specs/backend_tools.py \
	  --typescript-output src/specs/backendTools.ts
	$(call step,Generating frontend tool specifications)
	python scripts/codegen/generate_frontend_tools.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/frontend-tools \
	  --python-output agent_runtimes/specs/frontend_tools.py \
	  --typescript-output src/specs/frontendTools.ts
	$(call step,Generating environment variable specifications)
	python scripts/codegen/generate_envvars.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/env-vars \
	  --python-output agent_runtimes/specs/envvars.py \
	  --typescript-output src/specs/envvars.ts
	$(call step,Generating AI model specifications)
	python scripts/codegen/generate_models.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/models \
	  --python-output agent_runtimes/specs/models.py \
	  --typescript-output src/specs/models.ts
	$(call step,Generating model provider specifications)
	python scripts/codegen/generate_model_providers.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/model-providers \
	  --python-output agent_runtimes/specs/model_providers.py \
	  --typescript-output src/specs/modelProviders.ts
	$(call step,Generating runtime engine specifications)
	python scripts/codegen/generate_runtime_engines.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/runtime-engines \
	  --python-output agent_runtimes/specs/runtime_engines.py \
	  --typescript-output src/specs/runtimeEngines.ts
	$(call step,Generating UI renderer specifications)
	python scripts/codegen/generate_ui_renderers.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/ui-renderers \
	  --python-output agent_runtimes/specs/ui_renderers.py \
	  --typescript-output src/specs/uiRenderers.ts
	$(call step,Generating UI specifications)
	python scripts/codegen/generate_ui.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/ui \
	  --python-output agent_runtimes/specs/ui.py \
	  --typescript-output src/specs/ui.ts
	$(call step,Generating protocol specifications)
	python scripts/codegen/generate_protocols.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/protocols \
	  --python-output agent_runtimes/specs/protocols.py \
	  --typescript-output src/specs/protocols.ts
	$(call step,Generating Frame specifications)
	@if [ -d "$(AGENTSPECS_DIR)/agentspecs/frames" ]; then \
	  python scripts/codegen/generate_frames.py \
	    --specs-dir $(AGENTSPECS_DIR)/agentspecs/frames \
	    --python-output agent_runtimes/specs/frames.py \
	    --typescript-output src/specs/frames.ts; \
	else \
	  echo "Skipping Frame specifications: $(AGENTSPECS_DIR)/agentspecs/frames not found (agentspecs < 0.0.12)"; \
	fi
	$(call step,Generating Cog specifications)
	@if [ -d "$(AGENTSPECS_DIR)/agentspecs/cogs" ]; then \
	  python scripts/codegen/generate_cogs.py \
	    --specs-dir $(AGENTSPECS_DIR)/agentspecs/cogs \
	    --python-output agent_runtimes/specs/cogs.py \
	    --typescript-output src/specs/cogs.ts; \
	else \
	  echo "Skipping Cog specifications: $(AGENTSPECS_DIR)/agentspecs/cogs not found (agentspecs < 0.0.12)"; \
	fi
	$(call step,Generating harness specifications)
	python scripts/codegen/generate_harnesses.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/harnesses \
	  --python-output agent_runtimes/specs/harnesses.py \
	  --typescript-output src/specs/harnesses.ts
	$(call step,Generating session file specifications)
	@if [ -d "$(AGENTSPECS_DIR)/agentspecs/sessions" ]; then \
	  python scripts/codegen/generate_session_files.py \
	    --specs-dir $(AGENTSPECS_DIR)/agentspecs/sessions \
	    --python-output agent_runtimes/specs/session_files.py \
	    --typescript-output src/specs/sessionFiles.ts; \
	else \
	  echo "Skipping session file specifications: $(AGENTSPECS_DIR)/agentspecs/sessions not found (agentspecs < 0.0.119)"; \
	fi
	$(call step,Generating policy specifications)
	python scripts/codegen/generate_policies.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/policies \
	  --python-output agent_runtimes/specs/policies.py \
	  --typescript-output src/specs/policies.ts
	$(call step,Generating standard specifications)
	python scripts/codegen/generate_standards.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/standards \
	  --python-output agent_runtimes/specs/standards.py \
	  --typescript-output src/specs/standards.ts
	$(call step,Generating Guard specifications)
	@if [ -d "$(AGENTSPECS_DIR)/agentspecs/guards" ]; then \
	  python scripts/codegen/generate_ops.py --kind guards \
	    --specs-dir $(AGENTSPECS_DIR)/agentspecs/guards \
	    --python-output agent_runtimes/specs/guards.py \
	    --typescript-output src/specs/guards.ts; \
	else \
	  echo "Skipping Guard specifications: $(AGENTSPECS_DIR)/agentspecs/guards not found (agentspecs < 0.0.14)"; \
	fi
	$(call step,Generating Gate specifications)
	@if [ -d "$(AGENTSPECS_DIR)/agentspecs/gates" ]; then \
	  python scripts/codegen/generate_ops.py --kind gates \
	    --specs-dir $(AGENTSPECS_DIR)/agentspecs/gates \
	    --python-output agent_runtimes/specs/gates.py \
	    --typescript-output src/specs/gates.ts; \
	else \
	  echo "Skipping Gate specifications: $(AGENTSPECS_DIR)/agentspecs/gates not found (agentspecs < 0.0.14)"; \
	fi
	$(call step,Generating Track specifications)
	@if [ -d "$(AGENTSPECS_DIR)/agentspecs/tracks" ]; then \
	  python scripts/codegen/generate_ops.py --kind tracks \
	    --specs-dir $(AGENTSPECS_DIR)/agentspecs/tracks \
	    --python-output agent_runtimes/specs/tracks.py \
	    --typescript-output src/specs/tracks.ts; \
	else \
	  echo "Skipping Track specifications: $(AGENTSPECS_DIR)/agentspecs/tracks not found (agentspecs < 0.0.14)"; \
	fi
	$(call step,Generating Battle specifications)
	@if [ -d "$(AGENTSPECS_DIR)/agentspecs/battles" ]; then \
	  python scripts/codegen/generate_ops.py --kind battles \
	    --specs-dir $(AGENTSPECS_DIR)/agentspecs/battles \
	    --python-output agent_runtimes/specs/battles.py \
	    --typescript-output src/specs/battles.ts; \
	else \
	  echo "Skipping Battle specifications: $(AGENTSPECS_DIR)/agentspecs/battles not found (agentspecs < 0.0.145)"; \
	fi
	$(call step,Generating Stage specifications)
	@if [ -d "$(AGENTSPECS_DIR)/agentspecs/stages" ]; then \
	  python scripts/codegen/generate_ops.py --kind stages \
	    --specs-dir $(AGENTSPECS_DIR)/agentspecs/stages \
	    --python-output agent_runtimes/specs/stages.py \
	    --typescript-output src/specs/stages.ts; \
	else \
	  echo "Skipping Stage specifications: $(AGENTSPECS_DIR)/agentspecs/stages not found (agentspecs < 0.0.149)"; \
	fi
	$(call step,Generating Identity specifications)
	@if [ -d "$(AGENTSPECS_DIR)/agentspecs/identities" ]; then \
	  python scripts/codegen/generate_ops.py --kind identities \
	    --specs-dir $(AGENTSPECS_DIR)/agentspecs/identities \
	    --python-output agent_runtimes/specs/identities.py \
	    --typescript-output src/specs/identities.ts; \
	else \
	  echo "Skipping Identity specifications: $(AGENTSPECS_DIR)/agentspecs/identities not found (agentspecs < 0.0.168)"; \
	fi
	$(call step,Generating Op specifications)
	@if [ -d "$(AGENTSPECS_DIR)/agentspecs/ops" ]; then \
	  python scripts/codegen/generate_ops.py --kind ops \
	    --specs-dir $(AGENTSPECS_DIR)/agentspecs/ops \
	    --python-output agent_runtimes/specs/ops.py \
	    --typescript-output src/specs/ops.ts; \
	else \
	  echo "Skipping Op specifications: $(AGENTSPECS_DIR)/agentspecs/ops not found (agentspecs < 0.0.14)"; \
	fi
	$(call step,Generating application specifications)
	@if [ -d "$(AGENTSPECS_DIR)/agentspecs/apps" ]; then \
	  python scripts/codegen/generate_apps.py \
	    --specs-dir $(AGENTSPECS_DIR)/agentspecs/apps \
	    --python-output agent_runtimes/specs/apps.py \
	    --typescript-output src/specs/apps.ts \
	    --actions-python-output agent_runtimes/specs/actions.py \
	    --actions-typescript-output src/specs/actions.ts; \
	else \
	  echo "Skipping application specifications: $(AGENTSPECS_DIR)/agentspecs/apps not found (agentspecs < 0.0.15)"; \
	fi
	$(call step,Generating scene specifications)
	@if [ -d "$(AGENTSPECS_DIR)/agentspecs/scenes" ]; then \
	  python scripts/codegen/generate_scenes.py \
	    --specs-dir $(AGENTSPECS_DIR)/agentspecs/scenes \
	    --python-output agent_runtimes/specs/scenes.py \
	    --typescript-output src/specs/scenes.ts; \
	else \
	  echo "Skipping scene specifications: $(AGENTSPECS_DIR)/agentspecs/scenes not found (agentspecs < 0.0.61)"; \
	fi
	$(call step,Generating memory specifications)
	python scripts/codegen/generate_memory.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/memory \
	  --python-output agent_runtimes/specs/memory.py \
	  --typescript-output src/specs/memory.ts
	$(call step,Generating decisions specifications)
	python scripts/codegen/generate_decisions.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/decisions \
	  --python-output agent_runtimes/specs/decisions.py \
	  --typescript-output src/specs/decisions.ts
	$(call step,Generating strategy specifications)
	python scripts/codegen/generate_strategies.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/strategies \
	  --python-output agent_runtimes/specs/strategies.py \
	  --typescript-output src/specs/strategies.ts
	$(call step,Generating eval specifications)
	python scripts/codegen/generate_evals.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/evals \
	  --python-output agent_runtimes/specs/evals.py \
	  --typescript-output src/specs/evals.ts
	$(call step,Generating benchmark specifications)
	python scripts/codegen/generate_benchmarks.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/benchmarks \
	  --eval-specs-dir $(AGENTSPECS_DIR)/agentspecs/evals \
	  --python-output agent_runtimes/specs/benchmarks.py \
	  --typescript-output src/specs/benchmarks.ts
	$(call step,Generating event specifications)
	python scripts/codegen/generate_events.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/events \
	  --python-output agent_runtimes/specs/events.py \
	  --typescript-output src/specs/events.ts
	$(call step,Generating trigger specifications)
	python scripts/codegen/generate_triggers.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/triggers \
	  --python-output agent_runtimes/specs/triggers.py \
	  --typescript-output src/specs/triggers.ts
	$(call step,Generating output specifications)
	python scripts/codegen/generate_outputs.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/outputs \
	  --python-output agent_runtimes/specs/outputs.py \
	  --typescript-output src/specs/outputs.ts
	$(call step,Generating notification specifications)
	python scripts/codegen/generate_notifications.py \
	  --specs-dir $(AGENTSPECS_DIR)/agentspecs/notifications \
	  --python-output agent_runtimes/specs/notifications.py \
	  --typescript-output src/specs/notifications.ts
	$(call step,Generating the voice catalogue)
	python scripts/codegen/generate_voices.py \
	  --python-output agent_runtimes/specs/voices.py \
	  --typescript-output src/specs/voices.ts
	$(call step,Post-processing generated Python with ruff)
	ruff check --select I --fix $(RUFF_TARGETS)
	ruff format $(RUFF_TARGETS)
	$(call step,Validating generated Python syntax)
	python -m compileall -q agent_runtimes/specs agent_runtimes/mcp
	@printf '\n$(GREEN)✓ All specifications generated successfully$(RESET)\n'

specs-format: ## format generated specs and refresh MCP catalogs
	$(call step,Formatting generated Python with ruff)
	ruff check --select I --fix $(RUFF_TARGETS)
	ruff format $(RUFF_TARGETS)
	$(call step,Formatting generated TypeScript with prettier)
	npm run format
	$(call step,Refreshing MCP catalog)
	agent-runtimes mcp-servers-catalog
	$(call step,Refreshing MCP config servers)
	agent-runtimes mcp-servers-config
