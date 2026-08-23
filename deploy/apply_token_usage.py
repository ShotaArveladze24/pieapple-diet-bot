"""Patches a best-effort tokens_used estimate into each response file written during
the AI consumer's most recent run (see ai_queue/SPEC.md's `tokens_used` field).

claude -p --output-format json reports one aggregate token usage figure for the
WHOLE invocation, even though a single run can service several queued requests at
once (per ai_queue/CONSUMER_PROMPT.md). There's no way to attribute cost to one
specific request without invoking claude once per request file - an explicitly
rejected tradeoff (see git history) in favor of this simpler approximation: divide
the run's total evenly across however many request files were pending when it
started. A batch mixing one big extract_plan PDF and a small scan_recipe would
charge both the same average share - a known, accepted limitation, not a bug.

Called from run_ai_consumer.sh as:
    python3 deploy/apply_token_usage.py <path to claude's --output-format json output> <pending id> [<pending id> ...]

Must never exit nonzero: run_ai_consumer.sh has `set -eu`, and by the time this runs
the actual queue processing has already succeeded, so a token-tracking hiccup here
must not mark the whole systemd run as failed.
"""

import json
import sys


def main() -> None:
    try:
        output_path, pending_ids = sys.argv[1], sys.argv[2:]
        if not pending_ids:
            return

        with open(output_path, encoding="utf-8") as f:
            data = json.load(f)

        usage = data.get("usage") or {}
        total = usage.get("input_tokens", 0) + usage.get("output_tokens", 0)
        if not total:
            return

        per_request = total // len(pending_ids)
        for request_id in pending_ids:
            response_path = f"data/ai_queue/responses/{request_id}.json"
            try:
                with open(response_path, encoding="utf-8") as f:
                    response = json.load(f)
                response["tokens_used"] = per_request
                with open(response_path, "w", encoding="utf-8") as f:
                    json.dump(response, f, ensure_ascii=False, indent=2)
            except Exception as exc:
                print(f"Could not patch {response_path}: {exc}", file=sys.stderr)
    except Exception as exc:
        print(f"apply_token_usage failed: {exc}", file=sys.stderr)


if __name__ == "__main__":
    main()
