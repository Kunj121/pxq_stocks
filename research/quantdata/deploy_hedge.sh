#!/usr/bin/env bash
# Ship the /MES hedge line to the droplet.
#
# Run from the repo root:  bash research/quantdata/deploy_hedge.sh [BUDGET]
#
# Restarting is safe mid-session: the ledger at
# data/sweep_alerts/alerts_<session>.parquet is the dedup record, so nothing
# already posted can be replayed. A session with no ledger cold-starts and marks
# the backlog seen without posting it.
set -euo pipefail

HOST=${HOST:-pxq-droplet}
DEST=/opt/sweep-alerts
BUDGET=${1:-5000}

echo "--> code and beta table"
scp research/quantdata/sweep_alerts.py   "$HOST:$DEST/research/quantdata/sweep_alerts.py"
scp research/sweep_events/spy_betas.py   "$HOST:$DEST/research/sweep_events/spy_betas.py"
scp data/spy_betas.parquet               "$HOST:$DEST/data/spy_betas.parquet"

echo "--> add --hedge-budget $BUDGET to the unit, if it is not already there"
ssh "$HOST" bash -s "$BUDGET" <<'REMOTE'
set -euo pipefail
BUDGET="$1"
UNIT=/etc/systemd/system/sweep-alerts.service
if grep -q -- "--hedge-budget" "$UNIT"; then
    echo "    already present, leaving the unit alone"
else
    cp "$UNIT" "$UNIT.bak"
    # Append the flag to the last line of ExecStart, continuing the backslash chain.
    sed -i "s|^    --golden badge$|    --golden badge \\\\\n    --hedge-budget $BUDGET|" "$UNIT"
    systemctl daemon-reload
    echo "    added (previous unit saved as $UNIT.bak)"
fi
sed -n '/ExecStart/,/^$/p' "$UNIT"
REMOTE

echo "--> restart"
ssh "$HOST" systemctl restart sweep-alerts
sleep 5
ssh "$HOST" systemctl is-active sweep-alerts

echo "--> recent log"
ssh "$HOST" journalctl -u sweep-alerts -n 20 --no-pager
