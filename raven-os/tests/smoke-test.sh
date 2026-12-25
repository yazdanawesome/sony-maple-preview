#!/bin/sh
set -eu
BIN="./build/raven-supervisor"
CFG="$(mktemp)"; OUT="$(mktemp)"; PID=""
cleanup(){ [ -z "$PID" ] || { kill -TERM "$PID" 2>/dev/null || true; wait "$PID" 2>/dev/null || true; }; rm -f "$CFG" "$OUT"; }
trap cleanup EXIT INT TERM
printf 'smoke|sleep 1|0|0\n' > "$CFG"
"$BIN" "$CFG" >"$OUT" 2>&1 & PID=$!
sleep 2
kill -TERM "$PID"; wait "$PID"; PID=""
grep -q 'Raven userspace supervisor 0.3 starting' "$OUT"
grep -q 'started pid=' "$OUT"
grep -q 'shutdown complete' "$OUT"
echo 'PASS: supervisor start/monitor/shutdown smoke test'
