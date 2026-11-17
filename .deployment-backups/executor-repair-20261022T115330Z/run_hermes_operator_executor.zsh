#!/bin/zsh
# Hermes operator-action executor runner (Smedley).
# Prefer an already-mounted HAL share (/Volumes/n8n_Share) before attempting
# a remount to ~/Mounts/HAL (keychain remount often fails).
set -euo pipefail
export PATH="/usr/bin:/bin:/usr/sbin:/sbin:/Users/rick/.local/bin:/opt/homebrew/bin:$PATH"
ROOT="/Users/rick/Library/Application Support/Codex/kanban"
LOG="$ROOT/hermes-operator-executor.log"
PY="/Users/rick/.hermes/hermes-agent/venv/bin/python"
EXEC="$ROOT/hermes_operator_executor.py"
SINCE_FILE="$ROOT/operator-executor-since.txt"
MOUNT_POINT="/Users/rick/Mounts/HAL"
DASH_CANDIDATES=(
  "/Volumes/n8n_Share/Dashboard"
  "$MOUNT_POINT/Dashboard"
  "$MOUNT_POINT/n8n_Share/Dashboard"
)

ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }

ensure_hal_mount() {
  # Already mounted at Finder/Volumes path — do not remount.
  if [[ -d /Volumes/n8n_Share/Dashboard/data/kanban ]]; then
    echo "$(ts) using existing /Volumes/n8n_Share HAL dashboard" >>"$LOG"
    return 0
  fi
  if mount | grep -q " on ${MOUNT_POINT} "; then
    return 0
  fi
  # HAL Windows account is "Porch Critter" (not Plato rick). Finder/NetAuth is reliable;
  # mount_smbfs against Keychain often fails for this account after reboot.
  if /Users/rick/bin/hal-smb-mount.sh >>"$LOG" 2>&1; then
    if [[ -d /Volumes/n8n_Share/Dashboard/data/kanban ]] || mount | grep -q " on ${MOUNT_POINT} "; then
      echo "$(ts) mounted HAL n8n_Share (Porch Critter)" >>"$LOG"
      return 0
    fi
  fi
  echo "$(ts) WARN HAL dashboard share not mounted; skipping pass" >>"$LOG"
  return 1
}

resolve_dashboard() {
  local c
  for c in "${DASH_CANDIDATES[@]}"; do
    if [[ -d "$c/data/kanban" ]]; then
      print -r -- "$c"
      return 0
    fi
  done
  if [[ -n "${HAL_DASHBOARD_ROOT:-}" && -d "${HAL_DASHBOARD_ROOT}/data/kanban" ]]; then
    print -r -- "$HAL_DASHBOARD_ROOT"
    return 0
  fi
  return 1
}

[[ -f "$SINCE_FILE" ]] || { echo "missing since watermark: $SINCE_FILE" >>"$LOG"; exit 0; }
SINCE="$(cat "$SINCE_FILE" | tr -d "\r\n")"

ensure_hal_mount || exit 0
DASH="$(resolve_dashboard)" || {
  echo "$(ts) WARN dashboard root not found under HAL mount; skipping" >>"$LOG"
  exit 0
}

echo "$(ts) executor pass dashboard=$DASH since=$SINCE" >>"$LOG"
"$PY" "$EXEC" --dashboard-root "$DASH" --local --once --since "$SINCE" >>"$LOG" 2>&1 || {
  rc=$?
  echo "$(ts) executor exit=$rc (failed requests left pending)" >>"$LOG"
  exit 0
}
