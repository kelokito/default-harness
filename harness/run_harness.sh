#!/usr/bin/env bash
# Headless driver for the agent harness. It refuses to start until the setup
# check passes (project.toml, the objective, the governance files, the hooks,
# the sandbox) -- see harness/README.md, "Arming".
#
# One cycle is: a manager session (Opus) picks one job and writes its brief;
# the driver runs that job (a fresh worker session, or a fixed referee
# command); it records the job's diff, cost and events; the project's tests
# must still pass. Every session starts empty, so harness/board/, the playbook
# and the work items are the only memory. Jobs run one at a time, on purpose:
# a serial record is easy to audit.
#
# Nothing here names a project's tools or folders. The team and the commands
# come from harness/project.toml, and every session is shaped by
# harness/governance/, both through harness/tools/harness_ctl.py:
#   tools.toml   -> --allowedTools / --disallowedTools, and --mcp-config with --strict-mcp-config
#   limits.toml  -> --model, --effort, --max-turns, --max-budget-usd, the sandbox
#                   (--settings), a wall-clock timeout and a memory cap
# and every session gets the manager's brief plus its permissions, limits and
# the person's rulings in its prompt, so it reads the brief instead of the repo.
#
# Nothing is committed. The driver records each job's changes in
# harness/board/changes/<job>.diff through a private index (GIT_INDEX_FILE +
# git write-tree): no commit, no branch move, your staging area untouched.
#
# Usage, from the repo root, on a branch named harness/<something>
# (driver.branch_prefix in project.toml):
#   harness/run_harness.sh --check   # validate the setup and start nothing
#   harness/run_harness.sh           # up to 10 cycles
#   harness/run_harness.sh 3         # at most 3 cycles
#
# Exit codes: 0 cycles done | 1 error | 20 a human gate is open |
# 21 objective met, a person decides | 22 budget spent | 23 nothing ready |
# 24 a daily quota is spent | 30 setup not ready
#
# Requires: claude, git, python3 >= 3.11, timeout, and driver.requires from
# project.toml; for the sandbox on Linux, bubblewrap and socat; for memory
# caps, systemd-run --user.

set -uo pipefail
cd "$(dirname "$0")/.."

CTL=(python3 harness/tools/harness_ctl.py)
LOG_DIR="harness/logs"
SESSION_DIR="$LOG_DIR/session"

check_setup() {
  local ok=0 cmd f
  for cmd in claude git python3 timeout; do
    command -v "$cmd" >/dev/null || { echo "missing on PATH: $cmd" >&2; ok=1; }
  done
  for cmd in bwrap socat; do   # Claude Code's Linux sandbox; it refuses to start without them
    command -v "$cmd" >/dev/null || { echo "missing on PATH: $cmd (sandbox)" >&2; ok=1; }
  done
  command -v systemd-run >/dev/null \
    || echo "warning: no systemd-run; sessions will run without a memory cap" >&2
  # The helper and both hooks need tomllib, so nothing below can run without it.
  if ! python3 -c 'import tomllib' 2>/dev/null; then
    echo "python3 is older than 3.11 (no tomllib); put a newer one first on PATH, e.g." >&2
    echo '  PATH="$(dirname "$(uv python find 3.12)"):$PATH" harness/run_harness.sh --check' >&2
    return 1
  fi
  "${CTL[@]}" validate >&2 || ok=1
  while read -r cmd; do
    [[ -z "$cmd" ]] || command -v "$cmd" >/dev/null \
      || { echo "missing on PATH: $cmd (driver.requires)" >&2; ok=1; }
  done < <("${CTL[@]}" config driver.requires)
  for f in harness/prompts/manager.md harness/prompts/job.md; do
    [[ -f "$f" ]] || { echo "missing $f" >&2; ok=1; }
  done
  for f in harness_guard.py commit_gate.py; do
    grep -q "$f" .claude/settings.json 2>/dev/null \
      || { echo "hook $f is not registered in .claude/settings.json" >&2; ok=1; }
  done
  return $ok
}

if [[ "${1:-}" == "--check" ]]; then
  if check_setup; then echo "harness setup OK"; exit 0; fi
  echo "harness setup is not ready (see above)" >&2; exit 30
fi
check_setup || { echo "setup not ready; run harness/run_harness.sh --check" >&2; exit 30; }
if [[ -f harness/board/HUMAN.md ]]; then
  echo "a human gate is open: read harness/board/HUMAN.md, act on it, then delete it" >&2
  exit 20
fi
branch="$(git rev-parse --abbrev-ref HEAD)"
prefix="$("${CTL[@]}" config driver.branch_prefix)"
if [[ "$branch" != "$prefix"* ]]; then
  echo "run the harness on a branch named $prefix<name>, not '$branch'" >&2
  exit 1
fi

MAX_CYCLES="${1:-10}"
mkdir -p "$LOG_DIR" "$SESSION_DIR" harness/board/handoffs harness/board/changes harness/board/briefs
mapfile -t ROLES < <("${CTL[@]}" roles)
export HARNESS_ACTIVE=1   # arms .claude/hooks/harness_guard.py; disarms approvals in commit_gate.py

# A private index for per-job snapshots; the real index is never touched.
SNAP_INDEX="$LOG_DIR/.snapshot-index"
rm -f "$SNAP_INDEX"
GIT_INDEX_FILE="$SNAP_INDEX" git read-tree HEAD
snapshot() {
  GIT_INDEX_FILE="$SNAP_INDEX" git add -A -- . >/dev/null 2>&1
  GIT_INDEX_FILE="$SNAP_INDEX" git write-tree
}

stamp() { date -u +%Y%m%dT%H%M%SZ; }
now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

is_worker() {
  local r
  [[ "$1" == harness-manager ]] && return 1
  for r in "${ROLES[@]}"; do [[ "$r" == "$1" ]] && return 0; done
  return 1
}

# Tell the person, through every channel notify.toml lists for this event.
notify() {   # notify <event> <text> [job]
  "${CTL[@]}" event "$1" "$2" "${3:-}"
  "${CTL[@]}" scan
  "${CTL[@]}" notify
}

stop() {     # stop <exit-code> <event> <text>: notify, then exit
  notify "$2" "$3"
  echo "$3" >&2
  exit "$1"
}

open_gate() {   # the driver's own way to stop and ask a person
  printf '# Human gate: %s\n\n%s\n' "$1" "$2" > harness/board/HUMAN.md
  stop 20 human_gate "human gate opened: $1 (harness/board/HUMAN.md)"
}

# run_session <role> <job> <prompt> <log>: one fresh, limited, sandboxed session.
run_session() {
  local role="$1" job="$2" prompt="$3" log="$4" tools disallowed flags q
  "${CTL[@]}" quota "$role"; q=$?
  [[ $q -eq 4 ]] && stop 24 quota "the daily session or money cap is spent; resume tomorrow"
  [[ $q -eq 3 ]] && return 3          # this role is at its quota; the manager must pick another
  mapfile -t tools < <("${CTL[@]}" tools "$role")
  mapfile -t disallowed < <("${CTL[@]}" disallowed "$role")
  mapfile -t flags < <("${CTL[@]}" flags)
  "${CTL[@]}" settings "$role" "$SESSION_DIR/$job-$role-settings.json"
  "${CTL[@]}" mcp "$role" "$SESSION_DIR/$job-$role-mcp.json"
  local model effort turns usd minutes mem
  model="$("${CTL[@]}" get "$role" model)"
  effort="$("${CTL[@]}" get "$role" effort)"
  turns="$("${CTL[@]}" get "$role" max_turns)"
  usd="$("${CTL[@]}" get "$role" max_usd_per_session)"
  minutes="$("${CTL[@]}" get "$role" timeout_minutes)"
  mem="$("${CTL[@]}" get "$role" memory_mb)"

  local cmd=(claude -p "$prompt"
    --model "$model" --effort "$effort"
    --max-turns "$turns" --max-budget-usd "$usd"
    --allowedTools "${tools[@]}"
    --settings "$SESSION_DIR/$job-$role-settings.json"
    --mcp-config "$SESSION_DIR/$job-$role-mcp.json" --strict-mcp-config
    --permission-mode acceptEdits
    --output-format json "${flags[@]}")
  [[ ${#disallowed[@]} -gt 0 ]] && cmd+=(--disallowedTools "${disallowed[@]}")

  local wrap=(timeout --kill-after=30s "${minutes}m")
  if command -v systemd-run >/dev/null; then
    wrap=(systemd-run --user --scope --quiet -p "MemoryMax=${mem}M" -p MemorySwapMax=0 "${wrap[@]}")
  fi
  HARNESS_ROLE="$role" HARNESS_JOB="$job" "${wrap[@]}" "${cmd[@]}" > "$log"
  local rc=$?
  "${CTL[@]}" record "$role" "$job" "$log"
  [[ $rc -eq 124 || $rc -eq 137 ]] && "${CTL[@]}" event session_limit "$role $job stopped by the time or memory limit (exit $rc)" "$job"
  return $rc
}

# The project's own status command, if it has one (6 = not configured: carry on).
harness_state() {
  local rc
  "${CTL[@]}" run status > "$LOG_DIR/status.txt" 2>&1; rc=$?
  [[ $rc -eq 6 ]] && rc=0
  echo "$rc"
}

refused=0
for ((i = 1; i <= MAX_CYCLES; i++)); do
  state="$(harness_state)"
  case "$state" in
    0) ;;
    20) stop 20 human_gate "a human gate is open: harness/board/HUMAN.md" ;;
    21) cat "$LOG_DIR/status.txt"; stop 21 objective_met "objective met; you decide what happens next" ;;
    22) cat "$LOG_DIR/status.txt"; stop 22 run_finished "budget spent" ;;
    23) cat "$LOG_DIR/status.txt"; stop 23 run_finished "nothing left to do" ;;
    *)  stop 1 run_finished "the status command failed (exit $state); see $LOG_DIR/status.txt" ;;
  esac

  # 1. The manager picks one job and writes its brief and the dispatch line.
  rm -f harness/board/dispatch
  last="$(cat harness/board/last-run.txt 2>/dev/null || echo none)"
  prompt="$(sed -e "s|{{NOW}}|$(now)|g" -e "s|{{LAST_RUN}}|$last|g" harness/prompts/manager.md)"
  prompt+=$'\n\n## Usage today (sessions/quota, spend), from harness_ctl.py usage\n'"$("${CTL[@]}" usage)"
  echo "[$(stamp)] cycle $i: manager"
  run_session harness-manager manager "$prompt" "$LOG_DIR/manager-$(stamp).json"
  [[ $? -eq 3 ]] && stop 24 quota "the manager's daily quota is spent; resume tomorrow"
  "${CTL[@]}" scan; "${CTL[@]}" notify        # new questions and improvement proposals reach you now

  [[ -f harness/board/HUMAN.md ]] && stop 20 human_gate "the manager opened a human gate: harness/board/HUMAN.md"
  [[ -s harness/board/dispatch ]] || stop 23 run_finished "the manager dispatched nothing"

  # 2. Validate the dispatch line. A model wrote it, so nothing in it is ever
  #    run as a command: it only selects one of the fixed branches below.
  read -r job kind role item < harness/board/dispatch
  [[ "$job" =~ ^J-[0-9]{4}$ ]] || stop 1 run_finished "bad job id in dispatch: '$job'"
  [[ "$kind" =~ ^[a-z-]+$ ]] || stop 1 run_finished "bad kind in dispatch: '$kind'"
  [[ "${item:--}" =~ ^(w-[0-9]{3}-[a-z0-9-]+|-)$ ]] || stop 1 run_finished "bad work item: '$item'"

  log="$LOG_DIR/$job-$(stamp)"
  before="$(snapshot)"
  echo "[$(stamp)] cycle $i: $job $kind as $role ${item:-}"
  if [[ "$role" == referee ]]; then
    "${CTL[@]}" referee "$kind" "${item:--}" > "$log.txt" 2>&1; rc=$?
    [[ $rc -eq 6 ]] && stop 1 run_finished "no referee command for kind '$kind' in project.toml"
  elif is_worker "$role"; then
    # 3. The worker gets its brief in the prompt: the manager's context
    #    plus its permissions, limits and the person's rulings.
    if ! brief="$("${CTL[@]}" brief "$job" "$role" "$kind")"; then
      echo "$job $kind $role ${item:--} refused=no-brief" > harness/board/last-run.txt
      refused=$((refused + 1)); [[ $refused -ge 2 ]] && stop 1 run_finished "two refusals in a row; stopping"
      continue
    fi
    prompt="$(sed -e "s|{{ROLE}}|$role|g" -e "s|{{JOB_ID}}|$job|g" -e "s|{{NOW}}|$(now)|g" \
      harness/prompts/job.md)"$'\n\n'"$brief"
    run_session "$role" "$job" "$prompt" "$log.json"; rc=$?
    if [[ $rc -eq 3 ]]; then
      echo "$job $kind $role ${item:--} refused=quota" > harness/board/last-run.txt
      refused=$((refused + 1)); [[ $refused -ge 2 ]] && stop 24 quota "two quota refusals in a row; stopping"
      continue
    fi
  else
    stop 1 run_finished "unknown role in dispatch: '$role'"
  fi
  refused=0
  after="$(snapshot)"
  git diff --no-color --stat --patch "$before" "$after" > "harness/board/changes/$job.diff"
  echo "$job $kind $role ${item:--} exit=$rc log=$log diff=harness/board/changes/$job.diff" \
    > harness/board/last-run.txt
  "${CTL[@]}" scan; "${CTL[@]}" notify

  # 4. Whatever the job changed, the project's tests must still pass before the
  #    next job builds on it. A red suite is a person's problem, not the next agent's.
  if ! "${CTL[@]}" run test > "$log-tests.txt" 2>&1; then
    notify tests_failed "tests failed after $job; see $log-tests.txt" "$job"
    open_gate "tests failed after $job" "See $log-tests.txt. Fix or revert, then delete this file."
  fi
done

stop 0 run_finished "reached $MAX_CYCLES cycles this run; nothing was committed"
