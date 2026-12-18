#!/usr/bin/env bash
# Run the event harness (python -m harness ...) from the kickoff checkout inside WSL2.
# Only one harness run at a time: a second call waits for the first (file lock).
# Pass absolute paths for --repo and --out; Windows paths are accepted.
# Usage: tools/harness.sh run --track <track> --repo <repo> --stage <N> --out <new-dir> [--mode isolated]
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root/starfield-buildathon-2026"
DF_LOCK=1 exec "$root/tools/linux.sh" python -m harness "$@"
