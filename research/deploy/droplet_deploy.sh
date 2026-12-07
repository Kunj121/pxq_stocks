#!/bin/bash
# The only command the GitHub Actions deploy key may run on the droplet (installed as /opt/deploy/deploy.sh and
# pinned with command="..." in root's authorized_keys). It reads the request from SSH_ORIGINAL_COMMAND:
#   deploy   <trader|alerter|watchdog> <commit sha>   test that commit, back up, swap the files in, restart
#   rollback <trader|alerter|watchdog>                restore the last backup for that part, restart
#   status                                            services, and the commit each part last deployed
# Code comes from the public GitHub repo, so the droplet needs no GitHub credentials. A deploy that fails its tests
# changes nothing; one whose service does not come back up is rolled back on the spot. Unit files and .env are
# never touched here: those stay a by-hand change.
set -uo pipefail
REPO=https://github.com/Kunj121/pxq_stocks.git
SRC=/opt/deploy/src; BAK=/opt/deploy/backups; LIVE=/opt/sweep-alerts; PY=$LIVE/.venv/bin/python
LOG=/var/log/deploy.log
exec > >(tee -a "$LOG") 2>&1
echo "=== $(date -u +%FT%TZ) request: ${SSH_ORIGINAL_COMMAND:-<none>}"
read -r ACTION TARGET SHA EXTRA <<< "${SSH_ORIGINAL_COMMAND:-}"
files_for() {
  case "$1" in
    trader)   echo "research/quantdata/paper_trader.py execution/slack.py execution/slack_actions.py" ;;
    alerter)  echo "research/quantdata/sweep_alerts.py research/quantdata/client.py research/quantdata/feeds.py research/sweep_events/directional.py" ;;
    watchdog) echo "research/quantdata/sweep_watchdog.sh" ;;
  esac
}
tests_for() {
  case "$1" in
    trader)   echo "research/quantdata/test_paper_trader.py execution/test_slack.py execution/test_slack_actions.py" ;;
    alerter)  echo "research/quantdata/test_sweep_alerts.py research/quantdata/test_client.py" ;;
    watchdog) echo "" ;;
  esac
}
unit_for() { case "$1" in trader) echo sweep-paper ;; alerter) echo sweep-alerts ;; *) echo "" ;; esac; }
restart_and_check() {
  local u; u=$(unit_for "$1"); [ -z "$u" ] && return 0
  systemctl restart "$u"; sleep 10
  if [ "$(systemctl is-active "$u")" = active ]; then echo "$u active"; return 0; fi
  echo "$u did NOT come back up"; journalctl -u "$u" -n 20 --no-pager; return 1
}
restore() {   # restore <target> <backup dir>
  for f in $(files_for "$1"); do [ -f "$2/$f" ] && cp -p "$2/$f" "$LIVE/$f"; done
}
case "$ACTION" in
  status)
    for u in sweep-alerts sweep-paper; do echo "$u: $(systemctl is-active $u)"; done
    for t in trader alerter watchdog; do echo "$t: $(cat /opt/deploy/deployed_$t 2>/dev/null || echo 'not deployed by button yet')"; done
    df -h / | tail -1; exit 0 ;;
  deploy|rollback) ;;
  *) echo "refused: unknown action '$ACTION'"; exit 2 ;;
esac
case "$TARGET" in trader|alerter|watchdog) ;; *) echo "refused: unknown target '$TARGET'"; exit 2 ;; esac
[ -n "${EXTRA:-}" ] && { echo "refused: extra arguments"; exit 2; }
exec 9>/opt/deploy/.lock; flock -n 9 || { echo "refused: another deploy is running"; exit 3; }

if [ "$ACTION" = rollback ]; then
  last=$(ls -1d "$BAK/$TARGET"-* 2>/dev/null | sort | tail -1)
  [ -z "$last" ] && { echo "no backup for $TARGET"; exit 4; }
  restore "$TARGET" "$last"; echo "restored $TARGET from $last"
  restart_and_check "$TARGET" && echo "rolled back to $(cat "$last/.commit" 2>/dev/null || echo 'the files before the last deploy')"; exit $?
fi

[[ "$SHA" =~ ^[0-9a-f]{40}$ ]] || { echo "refused: commit must be a full 40-character sha"; exit 2; }
[ -d "$SRC/.git" ] || git clone --quiet "$REPO" "$SRC"
git -C "$SRC" fetch --quiet --prune origin || { echo "git fetch failed"; exit 5; }
# only commits on a branch of the real repo (never something merely pushed to a fork)
[ -n "$(git -C "$SRC" branch -r --contains "$SHA" 2>/dev/null)" ] || { echo "refused: $SHA is not on any branch of $REPO"; exit 2; }
git -C "$SRC" -c advice.detachedHead=false checkout --quiet --force "$SHA" || { echo "checkout failed"; exit 5; }
echo "commit: $(git -C "$SRC" log -1 --format='%h %s')"
for f in $(files_for "$TARGET"); do [ -f "$SRC/$f" ] || { echo "missing in that commit: $f"; exit 6; }; done
T=$(tests_for "$TARGET")
if [ -n "$T" ]; then
  echo "--- tests"
  out=$(cd "$SRC" && "$PY" -m pytest -q -p no:cacheprovider $T 2>&1); rc=$?
  echo "$out" | tail -5
  [ $rc -eq 0 ] || { echo "tests FAILED: nothing deployed"; exit 7; }
fi
for f in $(files_for "$TARGET"); do case "$f" in *.py) "$PY" -m py_compile "$SRC/$f" || { echo "does not compile: $f"; exit 7; } ;; *.sh) bash -n "$SRC/$f" || exit 7 ;; esac; done
stamp=$(date -u +%Y%m%dT%H%M%SZ); B="$BAK/$TARGET-$stamp"; mkdir -p "$B"
for f in $(files_for "$TARGET"); do [ -f "$LIVE/$f" ] && { mkdir -p "$B/$(dirname "$f")"; cp -p "$LIVE/$f" "$B/$f"; }; done
cp /opt/deploy/deployed_$TARGET "$B/.commit" 2>/dev/null || true
for f in $(files_for "$TARGET"); do mkdir -p "$LIVE/$(dirname "$f")"; cp "$SRC/$f" "$LIVE/$f"; done
[ "$TARGET" = watchdog ] && chmod +x "$LIVE/research/quantdata/sweep_watchdog.sh"
echo "swapped in $(files_for "$TARGET" | wc -w) file(s); backup $B"
if restart_and_check "$TARGET"; then
  echo "$SHA $(date -u +%FT%TZ)" > /opt/deploy/deployed_$TARGET
  ls -1d "$BAK/$TARGET"-* | sort | head -n -10 | xargs -r rm -rf          # keep the last 10 backups
  echo "DEPLOYED $TARGET at ${SHA:0:7}"
else
  restore "$TARGET" "$B"; restart_and_check "$TARGET"; echo "ROLLED BACK: the new $TARGET did not start"; exit 8
fi
