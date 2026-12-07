#!/usr/bin/env bash
# Ship the paper trader to the droplet beside the alerter and (re)start it.
#
# Run from the repo root:  bash research/quantdata/deploy_paper.sh
#
# Ships paper_trader.py, the unit, execution/slack.py + slack_actions.py (the
# channel's Exit/P&L buttons) and data/spy_betas.parquet (refresh it first with
# research/sweep_events/spy_betas.py; the trader flags a table older than 45
# days), and installs slack_sdk into the box's venv for the Socket Mode
# websocket. The Alpaca PAPER keys are copied from the repo's .env
# (ALPACA_API_KEY_ID / ALPACA_API_SECRET_KEY) into
# /opt/sweep-alerts/.env.alpaca-paper, mode 600, only if that file is missing.
# Restarting is safe mid-session: state.json is the dedup record and any
# print older than 20 minutes at first sight is skipped, never bought.
set -euo pipefail

HOST=${HOST:-pxq-droplet}
DEST=/opt/sweep-alerts

echo "--> code, unit and beta table"
scp research/quantdata/paper_trader.py "$HOST:$DEST/research/quantdata/paper_trader.py"
scp execution/slack.py execution/slack_actions.py "$HOST:$DEST/execution/"
scp research/quantdata/sweep-paper.service "$HOST:/etc/systemd/system/sweep-paper.service"
scp data/spy_betas.parquet "$HOST:$DEST/data/spy_betas.parquet"

echo "--> slack_sdk (Socket Mode for the buttons)"
ssh "$HOST" "$DEST/.venv/bin/pip install -q 'slack_sdk>=3.33,<4' 2>&1 | grep -v '^\[notice\]' || true; $DEST/.venv/bin/pip show slack_sdk | grep -E '^(Name|Version)'"

if ! ssh "$HOST" test -s "$DEST/.env.alpaca-paper"; then
    echo "--> paper keys (first deploy only)"
    KEY=$(grep '^ALPACA_API_KEY_ID=' .env | cut -d= -f2-)
    SEC=$(grep '^ALPACA_API_SECRET_KEY=' .env | cut -d= -f2-)
    case "$KEY" in PK*) ;; *) echo "refusing: $KEY is not a paper key" >&2; exit 1;; esac
    printf 'ALPACA_API_KEY=%s\nALPACA_SECRET_KEY=%s\nALPACA_PAPER_TRADE=true\n' "$KEY" "$SEC" \
        | ssh "$HOST" "umask 077; cat > $DEST/.env.alpaca-paper"
fi

echo "--> alerter poll: 15 s (was 60), so a print reaches the ledger within ~15 s of the vendor"
ssh "$HOST" bash -s <<'REMOTE'
set -euo pipefail
UNIT=/etc/systemd/system/sweep-alerts.service
if grep -q -- "--interval 60" "$UNIT"; then
    cp "$UNIT" "$UNIT.bak-$(date +%Y%m%d)"
    sed -i 's|--interval 60|--interval 15|' "$UNIT"
    systemctl daemon-reload
    systemctl restart sweep-alerts
    echo "    alerter now polls every 15 s (previous unit saved beside it)"
else
    echo "    alerter already at $(grep -o -- '--interval [0-9]*' "$UNIT")"
fi
REMOTE

echo "--> enable and restart"
ssh "$HOST" "systemctl daemon-reload && systemctl enable --now sweep-paper && systemctl restart sweep-paper"
sleep 8
ssh "$HOST" "systemctl is-active sweep-paper; journalctl -u sweep-paper -n 14 --no-pager"

if ! ssh "$HOST" grep -q '^SLACK_APP_TOKEN=xapp-' "$DEST/.env"; then
    cat <<'NOTE'

--> buttons are OFF: no SLACK_APP_TOKEN on the box. To turn them on, once:
    1. api.slack.com/apps -> the pxqstocks app -> Socket Mode -> Enable; generate an
       app-level token with the connections:write scope (it starts xapp-).
    2. Interactivity & Shortcuts -> turn Interactivity on (no Request URL needed).
    3. ssh pxq-droplet, append  SLACK_APP_TOKEN=xapp-...  to /opt/sweep-alerts/.env,
       then: systemctl restart sweep-paper && journalctl -u sweep-paper -n 5
    4. prove it: cd /opt/sweep-alerts && set -a && . ./.env && set +a && \
       .venv/bin/python execution/slack_actions.py --test   (press Ping in the channel)
NOTE
fi
