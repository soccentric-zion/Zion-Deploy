# Zion-Deploy - build, test and package.   `make help` lists the targets.
#
#   make            build the standalone app for THIS operating system (dist/)
#   make check      lint + tests
#   make demo       run from source against a built-in simulated target (no hardware)

PY    ?= python3
VENV  ?= .venv
APP   := ZionDeploy

# Windows (Git Bash / MSYS) uses Scripts/.
ifeq ($(OS),Windows_NT)
  BIN := $(VENV)/Scripts
else
  BIN := $(VENV)/bin
endif
PYTHON := $(BIN)/python

.DEFAULT_GOAL := build
.PHONY: help build venv lint test check run demo package clean distclean

help:            ## show this help
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | sed -E 's/:.*## /\t/' | column -t -s "$$(printf '\t')"

build: package   ## build the standalone app for this OS into dist/

venv: $(VENV)/.installed   ## create the virtualenv and install the app + dev tools
$(VENV)/.installed: pyproject.toml
	$(PY) -m venv $(VENV)
	$(PYTHON) -m pip install --upgrade pip
	$(PYTHON) -m pip install -e ".[dev]"
	@touch $@

lint: venv       ## ruff + pyflakes (undefined names in Qt event overrides crash the app)
	$(PYTHON) -m ruff check src tests
	$(PYTHON) -m pyflakes src tests

test: venv       ## unit, fake-target integration and headless UI tests
	$(PYTHON) -m pytest

check: lint test ## lint + tests

run: venv        ## run from source against a real target
	$(PYTHON) -m zion_deploy

demo: venv       ## run from source against a built-in simulated target
	$(PYTHON) -m zion_deploy --demo

# PyInstaller builds for the OS it runs on: run `make package` on macOS, Windows (Git Bash) and Linux.
package: venv    ## standalone app (dist/ZionDeploy/ or ZionDeploy.app)
	$(PYTHON) -m PyInstaller --noconfirm --clean --windowed --name $(APP) \
	  --paths src --collect-submodules zion_deploy --hidden-import serial.tools.list_ports \
	  packaging/entry.py
	@echo "Built: dist/"

clean:           ## remove build output
	rm -rf build dist *.spec

distclean: clean ## also remove the virtualenv
	rm -rf $(VENV) .pytest_cache .ruff_cache

# Host prerequisites. Never uses sudo: Docker must already be installed and
# the current user must be in the docker group. Everything else (buildx,
# emulation, toolchains) is fetched through Docker into $$HOME.
.PHONY: setup docker-install
setup: docker-install ## Prepare host: Docker access, buildx, emulation (no sudo)
	@docker buildx version >/dev/null 2>&1 || { \
		echo "Installing docker buildx plugin into $$HOME/.docker/cli-plugins..."; \
		mkdir -p "$$HOME/.docker/cli-plugins" && \
		c=$$(docker create docker/buildx-bin /buildx) && \
		docker cp "$$c:/buildx" "$$HOME/.docker/cli-plugins/docker-buildx" && \
		docker rm "$$c" >/dev/null; }
	@echo "Host is ready."

docker-install: ## Verify Docker is installed and usable without sudo
	@command -v docker >/dev/null 2>&1 || { echo "ERROR: Docker is not installed. Ask an admin to install it and add $$(id -un) to the docker group."; exit 1; }
	@docker info >/dev/null 2>&1 || { echo "ERROR: cannot reach the Docker daemon as $$(id -un). Add this user to the docker group."; exit 1; }

# Containerised build/test/lint (no host Python packages, no sudo).
.PHONY: ci-image docker-build docker-test docker-lint
ci-image: docker-install ## Build the CI container (docker/ci.Dockerfile)
	@docker image inspect zion-deploy-ci >/dev/null 2>&1 || docker build -t zion-deploy-ci -f docker/ci.Dockerfile docker

docker-build: ci-image ## Run make build inside the CI container
	docker run --rm -u $$(id -u):$$(id -g) -e HOME=/tmp -e USER=ci -e LOGNAME=ci -e QT_QPA_PLATFORM=offscreen -v $(CURDIR):$(CURDIR) -w $(CURDIR) zion-deploy-ci make build

docker-test: ci-image ## Run make test inside the CI container
	docker run --rm -u $$(id -u):$$(id -g) -e HOME=/tmp -e USER=ci -e LOGNAME=ci -e QT_QPA_PLATFORM=offscreen -v $(CURDIR):$(CURDIR) -w $(CURDIR) zion-deploy-ci make test

docker-lint: ci-image ## Run make lint inside the CI container
	docker run --rm -u $$(id -u):$$(id -g) -e HOME=/tmp -e USER=ci -e LOGNAME=ci -e QT_QPA_PLATFORM=offscreen -v $(CURDIR):$(CURDIR) -w $(CURDIR) zion-deploy-ci make lint

# Standard fleet target: run the same stages as .basecamp.yml locally.
.PHONY: ci
ci: ## Run the Basecamp pipeline stages locally (setup, build, test, lint)
	@./bootstrap.sh
