# ─────────────────────────────────────────────────────────────────────────────
#  Cream Typer
#
#    make            ← the one command. Brings whisper-server up if it isn't,
#                      launches the app. Quit the app (tray → Quit, or Ctrl+C)
#                      and the server it started goes down with it.
#    make run-tiny   the app on TinyASR: text at the cursor while you speak, network blocked
#    make setup      first-time install (venv + deps + whisper.cpp + model)
#    make help       everything else
#
#  Keep the model warm between app restarts:   KEEP_WHISPER=1 make
#  …or always, across reboots (launchd):       make service-install
# ─────────────────────────────────────────────────────────────────────────────
SHELL := /bin/bash
.DEFAULT_GOAL := run

# ── Config — override via env or `make VAR=value` ───────────────────────────
WHISPER_DIR        ?= vendor/whisper.cpp
WHISPER_REPO       ?= https://github.com/ggerganov/whisper.cpp.git
WHISPER_SERVER     ?= $(WHISPER_DIR)/build/bin/whisper-server
WHISPER_MODEL_NAME ?= large-v3-turbo-q5_0
WHISPER_MODEL      ?= $(WHISPER_DIR)/models/ggml-$(WHISPER_MODEL_NAME).bin
WHISPER_HOST       ?= 127.0.0.1
WHISPER_PORT       ?= 8080
WHISPER_LANG       ?= en
WHISPER_ARGS       ?=
KEEP_WHISPER       ?= 0
RUN_DIR            ?= .run
TINY_DIR            = vendor/tiny
# Pinned to the versions this app was tested with.
TINY_COMMIT        ?= 82df8aaa266baacd80f54f80459028dd24e55b31
TINY_HF            ?= https://huggingface.co/TelegramMessenger/TinyASR/resolve/0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239/models
TINY_FILES          = $(TINY_DIR)/build/libtinyasr.dylib $(addprefix $(TINY_DIR)/models/,en-ru-uk.tzf silero_vad.onnx tinypar.tpar)
APP_CMD            ?= python -m cream_typer

# The lifecycle script and the app both read these from the environment, so a
# `make WHISPER_PORT=9000` moves the server *and* the client together.
export WHISPER_DIR WHISPER_SERVER WHISPER_MODEL WHISPER_HOST WHISPER_PORT WHISPER_LANG WHISPER_ARGS KEEP_WHISPER RUN_DIR

PY = . venv/bin/activate &&
WS = scripts/whisper_server.sh
# Two copies would both react to Caps Lock.
NOT_RUNNING = ! pgrep -f '(^|/)[Pp]ython[0-9.]* -m cream_typer$$|/bin/cream-typer$$' >/dev/null \
	|| { echo "❌ Cream Typer is already running — quit it first (tray → Quit)"; exit 1; }

.PHONY: run run-whisper run-tiny app whisper whisper-start whisper-stop whisper-restart status logs doctor help \
        service-install service-uninstall setup install venv whisper-build whisper-model \
        lint fmt test clean distclean _venv

##@ Daily use
run: _venv ## Start whisper-server if needed, then the app; quitting the app stops the server (default)
	@$(WS) ensure
	@trap '$(WS) release' EXIT; $(PY) $(APP_CMD)

run-whisper: _venv ## The app on whisper.cpp (same as `make`, refuses to start a second copy)
	@$(NOT_RUNNING)
	@$(MAKE) -s run

run-tiny: _venv $(TINY_FILES) ## The app on TinyASR (ru/en/uk): text at the cursor while you speak, network blocked
	@$(NOT_RUNNING)
	@$(PY) CREAM_TYPER_ENGINE=tiny sandbox-exec -f scripts/no-network.sb $(APP_CMD)

app: _venv ## The app only — assumes whisper-server is already up
	@$(PY) $(APP_CMD)

whisper: ## whisper-server in the foreground (Ctrl+C stops it)
	@$(WS) run

whisper-start: ## whisper-server in the background; stays up until whisper-stop
	@$(WS) start && $(WS) wait

whisper-stop: ## Stop the background whisper-server
	@$(WS) stop

whisper-restart: ## Restart the background whisper-server
	@$(WS) restart

status: ## What's running right now?
	@$(WS) status || true
	@pgrep -f '(^|/)python[0-9.]* -m cream_typer$$|/bin/cream-typer$$' >/dev/null \
		&& echo "● cream_typer app running (pid $$(pgrep -f '(^|/)python[0-9.]* -m cream_typer$$|/bin/cream-typer$$' | head -n 1))" \
		|| echo "○ cream_typer app not running"

logs: ## Tail the whisper-server log
	@$(WS) logs

doctor: ## Check tools, venv, whisper build, model, and what's running
	@printf '%-10s %s\n' "python3:" "$$(command -v python3 >/dev/null && python3 --version || echo '❌ missing')"
	@printf '%-10s %s\n' "cmake:"   "$$(command -v cmake || echo '❌ missing → brew install cmake')"
	@printf '%-10s %s\n' "git:"     "$$(command -v git   || echo '❌ missing')"
	@printf '%-10s %s\n' "venv:"    "$$(test -x venv/bin/python && echo '✓ venv/' || echo '❌ missing → make setup')"
	@printf '%-10s %s\n' "package:" "$$(venv/bin/python -c 'import cream_typer as c; print("✓ cream_typer", c.__version__)' 2>/dev/null || echo '❌ not installed → make install')"
	@printf '%-10s %s\n' "server:"  "$$(test -x '$(WHISPER_SERVER)' && echo '✓ $(WHISPER_SERVER)' || echo '❌ missing → make whisper-build')"
	@printf '%-10s %s\n' "model:"   "$$(test -f '$(WHISPER_MODEL)'  && echo '✓ $(WHISPER_MODEL)'  || echo '❌ missing → make whisper-model')"
	@$(MAKE) -s status
	@echo ""
	@echo "macOS permissions (System Settings → Privacy & Security) — grant them to your terminal app:"
	@echo "  Input Monitoring (Caps Lock)  ·  Microphone  ·  Accessibility (Cmd+V)"

##@ Always-on (optional)
service-install: ## launchd agent — whisper-server starts at login and restarts if it dies
	@$(WS) install-service

service-uninstall: ## Remove the launchd agent
	@$(WS) uninstall-service

##@ Install
setup: install whisper-build whisper-model ## First-time install: venv + deps + whisper.cpp + model
	@echo ""
	@echo "✅ Done. From now on, just:   make"

venv:
	@test -d venv || python3 -m venv venv

install: venv ## Editable install with macOS- and dev-extras
	$(PY) pip install -q --upgrade pip
	$(PY) pip install -q -e '.[macos,dev]'

whisper-build: $(WHISPER_SERVER) ## Clone + build whisper.cpp (Metal on Apple Silicon)

$(WHISPER_SERVER):
	@if [ ! -d "$(WHISPER_DIR)/.git" ]; then \
		echo "📥 Cloning whisper.cpp into $(WHISPER_DIR)…"; \
		mkdir -p $(dir $(WHISPER_DIR)); \
		git clone --depth 1 $(WHISPER_REPO) $(WHISPER_DIR); \
	fi
	@echo "🔨 Building whisper.cpp (Metal is enabled automatically on Apple Silicon)…"
	cmake -B $(WHISPER_DIR)/build -S $(WHISPER_DIR) -DWHISPER_BUILD_SERVER=ON -DCMAKE_BUILD_TYPE=Release
	cmake --build $(WHISPER_DIR)/build --target whisper-server -j

whisper-model: $(WHISPER_MODEL) ## Download the ggml model (~550 MB)

$(WHISPER_MODEL):
	@if [ ! -d "$(WHISPER_DIR)" ]; then \
		echo "❌ Clone whisper.cpp first: make whisper-build"; exit 1; \
	fi
	@echo "📥 Downloading model $(WHISPER_MODEL_NAME) (~550 MB)…"
	cd $(WHISPER_DIR) && bash ./models/download-ggml-model.sh $(WHISPER_MODEL_NAME)

# TinyASR (Apache-2.0) is fetched and built on first `make run-tiny`, never committed.
# A new TINY_COMMIT means a new stamp file, hence a rebuild.
TINY_STAMP = $(TINY_DIR)/build/source-$(TINY_COMMIT)

$(TINY_STAMP):
	@command -v cargo >/dev/null || { echo "❌ Rust is missing → https://rustup.rs"; exit 1; }
	@echo "📥 Fetching TinyASR $(TINY_COMMIT)…"
	@mkdir -p $(@D) && git init -q $(TINY_DIR)/tinyasr
	@# the repo also carries ~1 GB of models we do not use
	cd $(TINY_DIR)/tinyasr && git sparse-checkout set --no-cone '/*' '!/models/' \
		&& git fetch -q --depth 1 --filter=blob:none https://github.com/dkaraush/tinyasr.git $(TINY_COMMIT) \
		&& git checkout -q FETCH_HEAD
	@rm -f $(@D)/source-* && touch $@

# Built aside and moved: overwriting the library in place would crash a running app.
$(TINY_DIR)/build/libtinyasr.dylib: $(TINY_STAMP)
	cd $(TINY_DIR)/tinyasr && cargo build --release --features c-api
	clang -dynamiclib -Wl,-all_load $(TINY_DIR)/tinyasr/target/release/libtinyasr.a -install_name libtinyasr.dylib -o $@.new
	@mv -f $@.new $@

$(TINY_DIR)/models/%:
	@mkdir -p $(@D)
	curl -fL -o $@.gz $(TINY_HF)/$*.gz && gunzip -f $@.gz

##@ Quality
lint: ## ruff check + format check
	$(PY) ruff check .
	$(PY) ruff format --check .

fmt: ## ruff format + autofix
	$(PY) ruff format .
	$(PY) ruff check --fix .

test: ## pytest
	$(PY) pytest

##@ Cleanup
clean: ## Remove caches and build artifacts
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .pytest_cache -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .ruff_cache -exec rm -rf {} + 2>/dev/null || true
	rm -rf build dist *.egg-info src/*.egg-info $(RUN_DIR)

distclean: clean ## Wipe everything, including venv and whisper.cpp
	rm -rf venv $(WHISPER_DIR)

help: ## Show this help
	@echo "Cream Typer — voice typing, locally on Apple Silicon.   Usage: make [target] [VAR=value]"
	@awk 'BEGIN{FS=":.*##"} /^##@/{printf "\n\033[1m%s\033[0m\n", substr($$0,5)} /^[a-zA-Z0-9_-]+:.*##/{printf "  \033[36m%-18s\033[0m %s\n",$$1,$$2}' $(MAKEFILE_LIST)
	@echo ""
	@echo "Variables:  WHISPER_PORT=$(WHISPER_PORT)  WHISPER_LANG=$(WHISPER_LANG)  WHISPER_MODEL_NAME=$(WHISPER_MODEL_NAME)  KEEP_WHISPER=$(KEEP_WHISPER)"
	@echo "            WHISPER_ARGS='--threads 8'  WHISPER_DIR=~/code/whisper.cpp  (all overridable)"

# ── internal ────────────────────────────────────────────────────────────────
_venv:
	@test -x venv/bin/python || { echo "❌ No venv yet — first-time install:   make setup"; exit 1; }
