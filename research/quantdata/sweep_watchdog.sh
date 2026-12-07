#!/bin/bash
# Hourly health check for the options stack, posted to the signals channel through the bot token in
# /opt/sweep-alerts/.env (SLACK_BOT_TOKEN, SLACK_CHANNEL). Silent while healthy.
#   disk   < 3 GB free warn, < 1.5 GB critical (2026-11-23: a full disk crash-looped the trader and lost its state)
#   units  sweep-alerts and sweep-paper must be active and not crash-looping (> 5 restarts in the last hour)
# A problem posts once, then every 6 h while it lasts (every hour when critical); a recovery posts once.
# --dry prints what it would post; --test posts one TEST line.
ENV=/opt/sweep-alerts/.env
STATE=/var/lib/sweep_watchdog; mkdir -p "$STATE"
val() { grep -E "^$1=" "$ENV" 2>/dev/null | head -1 | cut -d= -f2- | sed 's/^["'"'"']//; s/["'"'"']$//'; }
TOKEN=$(val SLACK_BOT_TOKEN); CHANNEL=$(val SLACK_CHANNEL); CHANNEL=${CHANNEL:-#pxq-options-signals}
MENTION=$(val SLACK_WATCHDOG_MENTION)            # optional, e.g. <@Uxxxx>; unset tags nobody
now=$(date +%s)
post() {
  local text="$1"
  if [ "$MODE" = dry ] || [ -z "$TOKEN" ]; then echo "would post: $text"; return 0; fi
  payload=$(python3 -c 'import json,sys; print(json.dumps({"channel": sys.argv[1], "text": sys.argv[2]}))' "$CHANNEL" "$text")
  curl -s -m 10 -X POST -H "Authorization: Bearer $TOKEN" -H 'Content-type: application/json; charset=utf-8' \
       --data "$payload" https://slack.com/api/chat.postMessage | python3 -c 'import json,sys; r=json.load(sys.stdin); print("slack", r.get("ok"), r.get("error",""))'
}
MODE=""; [ "$1" = "--dry" ] && MODE=dry
if [ "$1" = "--test" ]; then post "🩺 TEST · options watchdog installed: hourly check of the droplet's disk and the alerter + paper trader. Silent while healthy."; exit 0; fi
# check NAME SEVERITY(ok|warn|critical) MESSAGE
check() {
  local name=$1 sev=$2 msg=$3 f="$STATE/$1"
  if [ "$sev" = ok ]; then
    [ -f "$f" ] && { post "✅ options watchdog · $name recovered · $msg"; rm -f "$f"; }
    return
  fi
  local last=0; [ -f "$f" ] && last=$(cat "$f")
  local min=21600; [ "$sev" = critical ] && min=3600
  [ $((now - last)) -lt $min ] && return
  post "🚨 ${MENTION:+$MENTION }options watchdog · ${sev^^} · $msg" && echo "$now" > "$f"
}
avail_kb=$(df --output=avail -k / | tail -1); pct=$(df --output=pcent / | tail -1 | tr -dc 0-9)
avail_g=$(awk "BEGIN{printf \"%.1f\", $avail_kb/1048576}")
sev=ok; [ "$avail_kb" -lt 3145728 ] && sev=warn; [ "$avail_kb" -lt 1572864 ] && sev=critical
check disk $sev "droplet disk ${avail_g} GB free (${pct}% used). Under ~1 GB the trader can crash and lose its state."
for u in sweep-alerts sweep-paper; do
  state=$(systemctl is-active $u)
  restarts=$(journalctl -u $u --since "-1h" --no-pager -q 2>/dev/null | grep -c "Started ")
  if [ "$state" != active ]; then check $u critical "$u is $state (systemctl status $u)"
  elif [ "$restarts" -gt 5 ]; then check $u warn "$u restarted $restarts times in the last hour (journalctl -u $u)"
  else check $u ok "$u is active"; fi
done
echo "$(date -u +%FT%TZ) disk=${avail_g}G alerts=$(systemctl is-active sweep-alerts) paper=$(systemctl is-active sweep-paper)"
