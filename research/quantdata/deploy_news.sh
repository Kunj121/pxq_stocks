#!/usr/bin/env bash
# Ship the watchlist news scorer to the droplet beside the alerter and (re)start it.
#
# Run from the repo root:  bash research/quantdata/deploy_news.sh
#
# Ships news_watch.py, news_score.py, the unit, the impact table fit by
# research/news_scores/study.py, and the Robinhood consensus snapshot. Reuses
# the alerter's venv (client.py, pyarrow) and env (QUANTDATA_API_KEY). Posts
# nothing to Slack. Restarting is safe: state.json is the dedup record.
# RESET=1 moves the old state aside first, for a clean 24 h warm start.
set -euo pipefail

HOST=${HOST:-pxq-droplet}
DEST=/opt/sweep-alerts

echo "--> code, unit, impact table and the Robinhood snapshot"
scp research/quantdata/news_watch.py research/quantdata/news_score.py "$HOST:$DEST/research/quantdata/"
scp research/quantdata/news-watch.service "$HOST:/etc/systemd/system/news-watch.service"
ssh "$HOST" "mkdir -p $DEST/data/news_watch $DEST/data/news_scores"
scp data/news_scores/impact_table.json "$HOST:$DEST/data/news_scores/impact_table.json"
scp data/news_watch/rh_ratings.json "$HOST:$DEST/data/news_watch/rh_ratings.json"

if [ "${RESET:-0}" = 1 ]; then
    echo "--> old state moved aside"
    ssh "$HOST" "systemctl stop news-watch || true; f=$DEST/data/news_watch/state.json; [ -f \$f ] && mv \$f \$f.bak-\$(date +%Y%m%d%H%M) || true"
fi

echo "--> enable and restart"
ssh "$HOST" "systemctl daemon-reload && systemctl enable --now news-watch && systemctl restart news-watch"
sleep 15
ssh "$HOST" "systemctl is-active news-watch; journalctl -u news-watch -n 6 --no-pager -o cat; ls -la $DEST/data/news_watch/scores/ 2>/dev/null"
