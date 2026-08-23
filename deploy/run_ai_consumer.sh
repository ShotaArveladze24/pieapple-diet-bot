#!/bin/sh
# Runs the AI queue consumer once: hands ai_queue/CONSUMER_PROMPT.md to the Claude Code
# CLI in non-interactive print mode (billed to the logged-in Claude Pro subscription,
# not a metered API key) and lets it process pending files under data/ai_queue/ per
# ai_queue/SPEC.md. Scheduled every minute by pieapple-ai-consumer.timer - see
# CONFIGURATION.md for setup.
#
# CLAUDE_BIN is the absolute path to the claude CLI. systemd services don't source
# ~/.bashrc/~/.profile, and even a login shell (bash -lc) typically no-ops ~/.bashrc for
# non-interactive shells (the standard Debian ~/.bashrc bails out on `case $- in *i*)`),
# so a PATH entry set up there - e.g. by nvm, or an npm global prefix under $HOME like
# ~/.npm-global/bin - is invisible here no matter how it's invoked. Resolving by full
# path instead sidesteps PATH/shell-startup-file behavior entirely. Override by setting
# CLAUDE_BIN in the environment (or via Environment= in the systemd unit) if claude
# lives somewhere else on your system - find it with `which claude` over SSH.
set -eu
cd "$(dirname "$0")/.."
CLAUDE_BIN="${CLAUDE_BIN:-$HOME/.npm-global/bin/claude}"

# Requests with no response yet are what this run is about to process (per
# CONSUMER_PROMPT.md's own definition of "pending") - remembered up front so the
# run's total token usage can be spread evenly across them afterward (see
# deploy/apply_token_usage.py and ai_queue/SPEC.md's tokens_used field).
pending_ids=""
if [ -d data/ai_queue/requests ]; then
    for f in data/ai_queue/requests/*.json; do
        [ -e "$f" ] || continue
        id=$(basename "$f" .json)
        [ -e "data/ai_queue/responses/$id.json" ] && continue
        pending_ids="$pending_ids $id"
    done
fi

# --output-format json is what exposes token usage for this invocation - captured to
# a temp file rather than a shell argument to avoid any quoting/escaping risk.
tmpfile=$(mktemp)
trap 'rm -f "$tmpfile"' EXIT
"$CLAUDE_BIN" -p --output-format json "$(cat ai_queue/CONSUMER_PROMPT.md)" > "$tmpfile"
cat "$tmpfile"

if [ -n "$pending_ids" ]; then
    # Deliberately unquoted - word-splitting is safe here, ids are always
    # timestamp_hexhex with no special characters.
    python3 deploy/apply_token_usage.py "$tmpfile" $pending_ids
fi
