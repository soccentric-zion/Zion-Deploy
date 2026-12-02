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
