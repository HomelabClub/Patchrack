#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Kevin Villarreal (Homelab Club)
#
# patchrack-veeam: lets Patchrack read and manage Veeam Agent for Linux on this machine.
# Installed as /usr/local/sbin/patchrack-veeam by Patchrack's setup command.
#
#   patchrack-veeam version
#   patchrack-veeam snapshot         everything Patchrack shows: agent, jobs, schedules,
#                                    repositories, backups and sessions
#   patchrack-veeam sessions         only the session list (Patchrack's frequent poll)
#   patchrack-veeam points BACKUPID  restore points of one backup
#   patchrack-veeam log SESSIONID    the log of one session
#   patchrack-veeam sinfo SESSIONID  the state of one session
#   patchrack-veeam vc               runs one veeamconfig command; its arguments come on
#                                    stdin, separated by NUL characters. Only the commands
#                                    listed in ALLOWED are run.
#   patchrack-veeam mount POINTID    mounts a restore point at /mnt/patchrack-restore
#   patchrack-veeam unmount          unmounts it again
#   patchrack-veeam browse [PATH]    lists one folder inside the mounted restore point
#   patchrack-veeam restore          copies files out of the mounted restore point; on stdin,
#                                    NUL-separated pairs: source (inside the mount), target
#
# Restoring never deletes anything: a file that already exists at the target is kept,
# renamed with a ~1~, ~2~ ... ending (cp --backup=numbered).
HELPER_VERSION=1

: "${PATCHRACK_VEEAMCONFIG:=veeamconfig}"
: "${PATCHRACK_STATE_DIR:=/var/lib/patchrack}"
: "${PATCHRACK_MOUNT_DIR:=/mnt/patchrack-restore}"
VC="$PATCHRACK_VEEAMCONFIG"
MOUNT_STATE="$PATCHRACK_STATE_DIR/veeam-mount.state"
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export LC_ALL=C

say() { printf '%s\n' "$*"; }
section() { printf '@@@ %s\n' "$*"; }
need_root() { [ "$(id -u)" -eq 0 ] || { say "Run this as root."; exit 1; }; }
vc() { timeout 120 "$VC" "$@" 2>&1; }
installed() { command -v "$VC" >/dev/null 2>&1; }

# ---- reading ---------------------------------------------------------------------------
pkg_line() {   # installed and newest available version of a Veeam package
  local p="$1" have cand
  have="$(dpkg-query -W -f='${Status} ${Version}' "$p" 2>/dev/null | awk '$3=="installed"{print $4}')"
  [ -n "$have" ] || return 0
  cand="$(apt-cache policy "$p" 2>/dev/null | awk '/Candidate:/{print $2; exit}')"
  say "pkg=$p $have ${cand:-$have}"
}

info_section() {
  section INFO
  say "helper=$HELPER_VERSION"
  say "tz=$(date +%z)"
  say "now=$(date +%s)"
  say "hostname=$(hostname)"
  if ! installed; then say "installed=0"; return 1; fi
  say "installed=1"
  say "service=$(systemctl is-active veeamservice 2>/dev/null || echo unknown)"
  local p
  for p in veeam veeam-nosnap veeamsnap blksnap veeam-libs; do pkg_line "$p"; done
  if grep -rqs 'repository.veeam.com' /etc/apt/sources.list /etc/apt/sources.list.d/; then
    say "aptrepo=1"
  else
    say "aptrepo=0"
  fi
  [ -f "$MOUNT_STATE" ] && sed 's/^/mount_/' "$MOUNT_STATE"
  return 0
}

snapshot() {
  need_root
  info_section || return 0
  section VERSION; vc version
  section LICENSE; vc license show
  section MODE; vc mode info
  section JOBS; local jobs; jobs="$(vc job list)"; say "$jobs"
  local id
  for id in $(grep -oE '\{[0-9a-fA-F-]{36}\}' <<<"$jobs" | tr -d '{}' | sort -u); do
    section "JOBINFO $id"; vc job info --id "$id"
    section "SCHEDULE $id"; vc schedule show --jobid "$id"
  done
  section REPOS; vc repository list
  section BACKUPS; vc backup list
  section SESSIONS; vc session list
}

sessions() {
  need_root
  info_section || return 0
  section SESSIONS; vc session list
}

valid_id() { [[ "$1" =~ ^\{?[0-9a-fA-F-]{36}\}?$ ]] || { say "Invalid ID: $1"; exit 2; }; }

# ---- changing ----------------------------------------------------------------------------
# veeamconfig commands Patchrack may run (first two words)
ALLOWED=(job:create job:edit job:delete job:start schedule:set schedule:enable schedule:disable
         repository:create repository:delete repository:rescan session:stop backup:delete)

check_script() {   # a pre/post-job script runs as root: it must be root's own file
  local f="$1"
  [ -f "$f" ] || { say "Script not found on this machine: $f"; exit 2; }
  [ "$(stat -c %u "$f")" = 0 ] || { say "Script must be owned by root: $f"; exit 2; }
  case "$(stat -c %A "$f")" in
    ?????w????|????????w?) say "Script must not be writable by other users: $f"; exit 2 ;;
  esac
}

vc_cmd() {
  need_root
  installed || { say "Veeam Agent isn't installed."; exit 3; }
  local -a args=()
  mapfile -d '' -t args
  [ "${#args[@]}" -ge 2 ] || { say "No command given."; exit 2; }
  local ok=0 cmd
  for cmd in "${ALLOWED[@]}"; do [ "$cmd" = "${args[0]}:${args[1]}" ] && ok=1; done
  [ "$ok" = 1 ] || { say "Not allowed: veeamconfig ${args[0]} ${args[1]}"; exit 2; }
  local i
  for ((i = 2; i < ${#args[@]}; i++)); do
    case "${args[$i]}" in
      --prejob|--postjob|--prefreeze|--postthaw) check_script "${args[$((i + 1))]%% *}" ;;
    esac
  done
  timeout 900 "$VC" "${args[@]}" 2>&1
}

# ---- file-level restore --------------------------------------------------------------------
mount_point() {
  need_root
  local point="$1" out sid
  valid_id "$point"
  if [ -f "$MOUNT_STATE" ]; then say "A restore point is already mounted. Unmount it first."; exit 4; fi
  mkdir -p "$PATCHRACK_MOUNT_DIR" "$PATCHRACK_STATE_DIR"
  if [ -n "$(ls -A "$PATCHRACK_MOUNT_DIR" 2>/dev/null)" ]; then
    say "$PATCHRACK_MOUNT_DIR isn't empty. Unmount or empty it first."; exit 4
  fi
  out="$(vc point mount --id "${point//[\{\}]/}" --mountdir "$PATCHRACK_MOUNT_DIR")"
  say "$out"
  sid="$(grep -oE 'Session ID: \[?\{[0-9a-fA-F-]{36}\}' <<<"$out" | grep -oE '[0-9a-fA-F-]{36}' | head -n1)"
  [ -n "$sid" ] || exit 5
  printf '%s\n' "session=$sid" "point=${point//[\{\}]/}" "dir=$PATCHRACK_MOUNT_DIR" "started=$(date +%s)" > "$MOUNT_STATE"
  chmod 644 "$MOUNT_STATE"
  say "mounted=$PATCHRACK_MOUNT_DIR"
}

unmount_point() {
  need_root
  [ -f "$MOUNT_STATE" ] || { say "Nothing is mounted."; return 0; }
  local sid
  sid="$(sed -n 's/^session=//p' "$MOUNT_STATE")"
  vc session stop --id "$sid"
  if mountpoint -q "$PATCHRACK_MOUNT_DIR" 2>/dev/null; then umount "$PATCHRACK_MOUNT_DIR" 2>/dev/null || true; fi
  rm -f "$MOUNT_STATE"
  say "unmounted"
}

inside_mount() {   # prints the resolved path if it lies inside the mount, else fails
  local p
  p="$(realpath -m -- "$PATCHRACK_MOUNT_DIR/${1#/}")"
  case "$p" in "$PATCHRACK_MOUNT_DIR"|"$PATCHRACK_MOUNT_DIR"/*) say "$p" ;; *) return 1 ;; esac
}

browse() {
  need_root
  [ -f "$MOUNT_STATE" ] || { say "Nothing is mounted."; exit 4; }
  local dir
  dir="$(inside_mount "${1:-/}")" || { say "That path is outside the restore point."; exit 2; }
  [ -d "$dir" ] || { say "Not a folder: ${1:-/}"; exit 2; }
  # type, size, modified, name - one per line
  find "$dir" -mindepth 1 -maxdepth 1 -printf '%y\t%s\t%T@\t%f\n' 2>/dev/null | sort -t$'\t' -k1,1 -k4,4 | head -n 5000
}

restore() {
  need_root
  [ -f "$MOUNT_STATE" ] || { say "Nothing is mounted."; exit 4; }
  local -a items=()
  mapfile -d '' -t items
  [ $(( ${#items[@]} % 2 )) -eq 0 ] && [ "${#items[@]}" -gt 0 ] || { say "Give source and target pairs."; exit 2; }
  local i src dst failed=0
  for ((i = 0; i < ${#items[@]}; i += 2)); do
    src="$(inside_mount "${items[$i]}")" || { say "FAILED ${items[$i]}: outside the restore point"; failed=1; continue; }
    dst="${items[$((i + 1))]}"
    case "$dst" in
      /*) ;;
      *) say "FAILED $dst: the target must be a full path"; failed=1; continue ;;
    esac
    case "$(realpath -m -- "$dst")" in
      "$PATCHRACK_MOUNT_DIR"|"$PATCHRACK_MOUNT_DIR"/*) say "FAILED $dst: can't restore into the restore point"; failed=1; continue ;;
    esac
    [ -e "$src" ] || { say "FAILED ${items[$i]}: not found in the restore point"; failed=1; continue; }
    mkdir -p "$(dirname -- "$dst")"
    local ok=0
    if [ -d "$src" ]; then
      mkdir -p "$dst" && cp -a --backup=numbered -- "$src/." "$dst/" && ok=1
    else
      cp -a --backup=numbered -- "$src" "$dst" && ok=1
    fi
    if [ "$ok" = 1 ]; then say "OK $dst"; else say "FAILED $dst"; failed=1; fi
  done
  return $failed
}

main() {
  case "${1:-}" in
    version)  say "patchrack-veeam $HELPER_VERSION" ;;
    snapshot) snapshot ;;
    sessions) sessions ;;
    points)   need_root; valid_id "${2:-}"; vc point list --backupid "${2//[\{\}]/}" ;;
    log)      need_root; valid_id "${2:-}"; vc session log --id "${2//[\{\}]/}" | tail -n 3000 ;;
    sinfo)    need_root; valid_id "${2:-}"; vc session info --id "${2//[\{\}]/}" ;;
    vc)       vc_cmd ;;
    mount)    mount_point "${2:-}" ;;
    unmount)  unmount_point ;;
    browse)   browse "${2:-/}" ;;
    restore)  restore ;;
    *)        sed -n '5,26p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
  esac
}

# Only run when executed, so the functions can be tested on their own
if [ "${BASH_SOURCE[0]}" = "$0" ]; then main "$@"; fi
