#!/usr/bin/env bash
# Ship the exit monitor to the droplet, beside the sweep alerter.
#
# Run from the repo root:  bash research/option_exit/deploy_exit_monitor.sh
#
# Same layout as /opt/sweep-alerts so the imports resolve unchanged. The monitor
# reads data/option_exit/positions.json on the droplet — edit it THERE (or scp a
# new one) when a position opens or closes; the monitor re-reads it every poll.
# Alpaca keys come from the existing /opt/sweep-alerts/.env (ALPACA_API_KEY,
# ALPACA_SECRET_KEY); add them if the unit was only ever given the Quant Data key.
#
# Restarting is safe: data/option_exit/exit_alerts.parquet is the dedup record,
# so nothing already posted is replayed.
set -euo pipefail

HOST=${HOST:-pxq-droplet}
DEST=/opt/sweep-alerts

echo "--> code"
ssh "$HOST" mkdir -p "$DEST/research/option_exit" "$DEST/backtest" "$DEST/data/option_exit"
scp research/option_exit/exit_monitor.py research/option_exit/real_marks.py research/option_exit/lsmc_live.py \
    "$HOST:$DEST/research/option_exit/"
scp research/sweep_events/directional.py research/sweep_events/event_study.py research/sweep_events/stopping.py \
    research/sweep_events/exit_rules.py "$HOST:$DEST/research/sweep_events/"
scp backtest/__init__.py backtest/client.py backtest/config.py backtest/data.py "$HOST:$DEST/backtest/"
echo "--> evidence table and positions"
scp data/option_exit/real_marks_arms.parquet "$HOST:$DEST/data/option_exit/"
scp data/option_exit/positions.json "$HOST:$DEST/data/option_exit/"

echo "--> unit"
ssh "$HOST" bash -s <<'REMOTE'
set -euo pipefail
UNIT=/etc/systemd/system/exit-monitor.service
if [ ! -f "$UNIT" ]; then
cat > "$UNIT" <<'EOF'
[Unit]
Description=Option exit signals to Slack
After=network-online.target

[Service]
WorkingDirectory=/opt/sweep-alerts
EnvironmentFile=/opt/sweep-alerts/.env
ExecStart=/opt/sweep-alerts/.venv/bin/python research/option_exit/exit_monitor.py --interval 900
Restart=always
RestartSec=30
MemoryMax=384M

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable exit-monitor
echo "    unit written and enabled"
fi
systemctl restart exit-monitor
sleep 5
systemctl --no-pager status exit-monitor | head -12
REMOTE
