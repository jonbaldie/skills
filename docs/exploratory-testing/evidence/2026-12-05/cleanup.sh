#!/bin/bash
set -u
SCRATCH="${1:?}"
{
  echo "cleanup start $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "scratch=$SCRATCH"
  if [[ -f "$SCRATCH/resources.txt" ]]; then
    echo "--- registered resources ---"
    cat "$SCRATCH/resources.txt"
  else
    echo "no resources.txt"
  fi
  # No browsers, servers, containers, or background PIDs are expected.
  # Remove only scratch-owned process records if any were registered.
  if [[ -f "$SCRATCH/pids.txt" ]]; then
    while read -r pid; do
      [[ -z "$pid" ]] && continue
      if kill -0 "$pid" 2>/dev/null; then
        echo "stopping pid $pid"
        kill "$pid" 2>/dev/null || true
        sleep 0.2
        kill -9 "$pid" 2>/dev/null || true
      else
        echo "pid $pid already gone"
      fi
    done < "$SCRATCH/pids.txt"
  fi
  echo "cleanup commands recorded; scratch retained until publish copy"
  echo "cleanup end $(date -u +%Y-%m-%dT%H:%M:%SZ)"
} >> "$SCRATCH/logs/cleanup.log"
