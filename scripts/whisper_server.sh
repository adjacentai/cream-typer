#!/bin/bash
# whisper-server lifecycle for Cream Typer.
#
# The Makefile drives this; you can also call it directly or point launchd at it.
# Everything comes from env with defaults that match the Makefile:
#
#   WHISPER_DIR     vendor/whisper.cpp                    WHISPER_HOST  127.0.0.1
#   WHISPER_SERVER  $WHISPER_DIR/build/bin/whisper-server WHISPER_PORT  8080
#   WHISPER_MODEL   $WHISPER_DIR/models/ggml-large-v3-turbo-q5_0.bin
#   WHISPER_LANG    en (fallback only — the app always sends `language`)
#   WHISPER_ARGS    extra server flags, e.g. "--threads 8"
#   RUN_DIR         .run   (pidfile + log)
#   KEEP_WHISPER    1 → `release` leaves the server running
#
# Commands:
#   run                 foreground, exec — for `make whisper` and launchd
#   start               background; pidfile + log; no-op if the port is already served
#   stop                stop the server on $WHISPER_PORT (pidfile first, lsof fallback)
#   restart             stop + start + wait
#   status              print state; exit 0 iff something is listening
#   wait [SECONDS]      block until the server answers HTTP (default 90)
#   ensure              start if needed + wait; remembers that WE started it
#   release             stop only what `ensure` started (skipped when KEEP_WHISPER=1)
#   logs                tail the log
#   install-service     launchd agent: starts at login, restarts if it dies
#   uninstall-service   remove the agent
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Relative paths (as exported by the Makefile) are taken from the CWD, which
# under `make` is the project root. Everything is normalized to absolute so the
# launchd plist and log lines are unambiguous.
abs() { case "$1" in /*) printf '%s\n' "$1" ;; *) printf '%s/%s\n' "$PWD" "$1" ;; esac; }

WHISPER_DIR="$(abs "${WHISPER_DIR:-$ROOT/vendor/whisper.cpp}")"
WHISPER_SERVER="$(abs "${WHISPER_SERVER:-$WHISPER_DIR/build/bin/whisper-server}")"
WHISPER_MODEL="$(abs "${WHISPER_MODEL:-$WHISPER_DIR/models/ggml-large-v3-turbo-q5_0.bin}")"
WHISPER_HOST="${WHISPER_HOST:-127.0.0.1}"
WHISPER_PORT="${WHISPER_PORT:-8080}"
WHISPER_LANG="${WHISPER_LANG:-en}"
WHISPER_ARGS="${WHISPER_ARGS:-}"
RUN_DIR="$(abs "${RUN_DIR:-$ROOT/.run}")"
KEEP_WHISPER="${KEEP_WHISPER:-0}"

PID_FILE="$RUN_DIR/whisper.pid"
LOG_FILE="$RUN_DIR/whisper.log"
OWNED_FILE="$RUN_DIR/whisper.owned"   # exists ⇒ `ensure` started this server, `release` may stop it
URL="http://$WHISPER_HOST:$WHISPER_PORT"

LABEL="com.necl.cream-typer.whisper"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

# ── helpers ──────────────────────────────────────────────────────────────────
say() { printf '%s\n' "$*"; }
die() { printf '❌ %s\n' "$*" >&2; exit 1; }

# PID of whatever listens on our port (empty if nothing does).
listen_pid() { lsof -nP -iTCP:"$WHISPER_PORT" -sTCP:LISTEN -t 2>/dev/null | head -n 1 || true; }
# Any HTTP answer counts — the server only opens the socket after the model is loaded.
answers()    { curl -s -m 2 -o /dev/null "$URL/"; }
alive()      { kill -0 "$1" 2>/dev/null; }
pidfile_pid(){ if [ -f "$PID_FILE" ]; then cat "$PID_FILE" 2>/dev/null || true; fi; }
comm_of()    { ps -o comm= -p "$1" 2>/dev/null | sed 's#.*/##'; }

require_build() {
    [ -x "$WHISPER_SERVER" ] || die "whisper-server not built: $WHISPER_SERVER   →  make whisper-build"
    [ -f "$WHISPER_MODEL" ]  || die "model missing: $WHISPER_MODEL   →  make whisper-model"
}

server_argv() {
    # shellcheck disable=SC2086  # WHISPER_ARGS is meant to word-split
    SERVER_ARGV=("$WHISPER_SERVER" --model "$WHISPER_MODEL" --host "$WHISPER_HOST" --port "$WHISPER_PORT"
                 --language "$WHISPER_LANG" $WHISPER_ARGS)
}

# exec "$@" in its own session. Ctrl+C in the launching terminal sends SIGINT to
# the *foreground process group*; whisper-server installs its own SIGINT handler,
# so merely ignoring the signal before exec isn't enough — it must not be in
# that group at all. macOS has no setsid(1); python3 is a project requirement.
detach_exec() {
    if command -v python3 >/dev/null 2>&1; then
        exec python3 -c 'import os, sys; os.setsid(); os.execvp(sys.argv[1], sys.argv[1:])' "$@"
    elif command -v perl >/dev/null 2>&1; then
        exec perl -e 'use POSIX; POSIX::setsid(); exec @ARGV or die' -- "$@"
    fi
    exec "$@"
}

# ── commands ─────────────────────────────────────────────────────────────────
cmd_run() {
    require_build
    server_argv
    exec "${SERVER_ARGV[@]}"
}

cmd_start() {
    local pid; pid="$(listen_pid)"
    if [ -n "$pid" ]; then
        say "● $(comm_of "$pid") already listening on $WHISPER_HOST:$WHISPER_PORT (pid $pid) — not starting another"
        return 0
    fi
    require_build
    mkdir -p "$RUN_DIR"
    rm -f "$PID_FILE"
    say "▶ starting whisper-server on $WHISPER_HOST:$WHISPER_PORT   (log: $LOG_FILE)"
    server_argv
    ( detach_exec "${SERVER_ARGV[@]}" ) </dev/null >"$LOG_FILE" 2>&1 &
    echo $! >"$PID_FILE"
}

cmd_wait() {
    local timeout="${1:-90}" pid i=0
    pid="$(pidfile_pid)"
    if answers; then say "● whisper-server ready on $WHISPER_HOST:$WHISPER_PORT"; return 0; fi
    printf '⏳ loading model'
    until answers; do
        if [ -n "$pid" ] && ! alive "$pid"; then
            printf '\n'
            say "❌ whisper-server exited during startup. Last log lines ($LOG_FILE):"
            tail -n 15 "$LOG_FILE" 2>/dev/null | sed 's/^/   │ /'
            rm -f "$PID_FILE" "$OWNED_FILE"
            return 1
        fi
        i=$((i + 1))
        if [ "$i" -ge "$((timeout * 2))" ]; then
            printf '\n'
            die "whisper-server still not answering after ${timeout}s   →  make logs"
        fi
        printf '.'
        sleep 0.5
    done
    printf ' ready (%ss)\n' "$((i / 2))"
}

cmd_stop() {
    local pid; pid="$(pidfile_pid)"
    if [ -z "$pid" ] || ! alive "$pid"; then pid="$(listen_pid)"; fi
    if [ -z "$pid" ]; then
        say "○ whisper-server is not running on $WHISPER_HOST:$WHISPER_PORT"
        rm -f "$PID_FILE" "$OWNED_FILE"
        return 0
    fi
    case "$(comm_of "$pid")" in
        *whisper-server*) ;;
        *) die "pid $pid on port $WHISPER_PORT is '$(comm_of "$pid")', not whisper-server — refusing to kill it" ;;
    esac
    if [ -f "$PLIST" ] && launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then
        say "ℹ️  whisper-server is managed by launchd and will be restarted — use: make service-uninstall"
    fi
    say "■ stopping whisper-server (pid $pid)"
    kill -TERM "$pid" 2>/dev/null || true
    local i=0
    while alive "$pid" && [ "$i" -lt 50 ]; do sleep 0.1; i=$((i + 1)); done
    if alive "$pid"; then
        say "   still alive after 5s — sending KILL"
        kill -KILL "$pid" 2>/dev/null || true
    fi
    rm -f "$PID_FILE" "$OWNED_FILE"
}

cmd_status() {
    local pid; pid="$(listen_pid)"
    if [ -z "$pid" ]; then
        say "○ whisper-server not running on $WHISPER_HOST:$WHISPER_PORT"
        return 1
    fi
    local how=""
    if [ -f "$OWNED_FILE" ]; then how="  · started by make, stops with the app"
    elif [ -f "$PLIST" ] && launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then how="  · launchd agent"
    elif [ -f "$PID_FILE" ] && [ "$(pidfile_pid)" = "$pid" ]; then how="  · background (make whisper-start)"
    fi
    say "● $(comm_of "$pid") listening on $WHISPER_HOST:$WHISPER_PORT (pid $pid)$how"
    local model; model="$(ps -o command= -p "$pid" 2>/dev/null | sed -n 's/.*--model \([^ ]*\).*/\1/p')"
    [ -n "$model" ] && say "   model: $model"
    return 0
}

cmd_ensure() {
    if [ -n "$(listen_pid)" ]; then
        rm -f "$OWNED_FILE"     # somebody else's server — never stop it on release
        cmd_wait
        return 0
    fi
    cmd_start
    mkdir -p "$RUN_DIR"; touch "$OWNED_FILE"
    cmd_wait
}

cmd_release() {
    [ -f "$OWNED_FILE" ] || return 0
    if [ "$KEEP_WHISPER" = "1" ]; then
        rm -f "$OWNED_FILE"
        say "● whisper-server left running (KEEP_WHISPER=1)   →  make whisper-stop"
        return 0
    fi
    cmd_stop
}

cmd_logs() {
    local files=()
    for f in "$LOG_FILE" "$RUN_DIR/whisper.launchd.log"; do [ -f "$f" ] && files+=("$f"); done
    [ "${#files[@]}" -gt 0 ] || die "no logs yet in $RUN_DIR"
    exec tail -n 50 -F "${files[@]}"
}

xml() { printf '%s' "$1" | sed 's/&/\&amp;/g; s/</\&lt;/g; s/>/\&gt;/g'; }

cmd_install_service() {
    require_build
    mkdir -p "$(dirname "$PLIST")" "$RUN_DIR"
    if [ -n "$(listen_pid)" ] && ! launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then
        say "ℹ️  a whisper-server is already on the port — stopping it so launchd can own it"
        cmd_stop
    fi
    cat >"$PLIST" <<PLIST_EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>            <string>$LABEL</string>
    <key>ProgramArguments</key>
    <array>
        <string>$(xml "$ROOT/scripts/whisper_server.sh")</string>
        <string>run</string>
    </array>
    <key>EnvironmentVariables</key>
    <dict>
        <key>WHISPER_SERVER</key> <string>$(xml "$WHISPER_SERVER")</string>
        <key>WHISPER_MODEL</key>  <string>$(xml "$WHISPER_MODEL")</string>
        <key>WHISPER_HOST</key>   <string>$WHISPER_HOST</string>
        <key>WHISPER_PORT</key>   <string>$WHISPER_PORT</string>
        <key>WHISPER_LANG</key>   <string>$WHISPER_LANG</string>
        <key>WHISPER_ARGS</key>   <string>$(xml "$WHISPER_ARGS")</string>
    </dict>
    <key>WorkingDirectory</key>  <string>$(xml "$ROOT")</string>
    <key>StandardOutPath</key>   <string>$(xml "$RUN_DIR/whisper.launchd.log")</string>
    <key>StandardErrorPath</key> <string>$(xml "$RUN_DIR/whisper.launchd.log")</string>
    <key>RunAtLoad</key>         <true/>
    <key>KeepAlive</key>         <true/>
    <key>ProcessType</key>       <string>Interactive</string>
</dict>
</plist>
PLIST_EOF
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    say "✅ launchd agent installed: $PLIST"
    say "   whisper-server now starts at login and comes back if it dies. `make` will just find it running."
    cmd_wait
}

cmd_uninstall_service() {
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"
    say "✅ launchd agent removed"
}

usage() {
    sed -n '2,/^set -euo/p' "${BASH_SOURCE[0]}" | sed '$d' | sed 's/^# \{0,1\}//'
    exit 2
}

case "${1:-status}" in
    run)               cmd_run ;;
    start)             cmd_start ;;
    stop)              cmd_stop ;;
    restart)           cmd_stop; cmd_start; cmd_wait ;;
    status)            cmd_status ;;
    wait)              cmd_wait "${2:-90}" ;;
    ensure)            cmd_ensure ;;
    release)           cmd_release ;;
    logs)              cmd_logs ;;
    install-service)   cmd_install_service ;;
    uninstall-service) cmd_uninstall_service ;;
    -h|--help|help)    usage ;;
    *)                 say "unknown command: $1"; usage ;;
esac
