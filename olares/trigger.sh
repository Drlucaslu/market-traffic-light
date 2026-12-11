#!/bin/sh
# 在 Olares One 上由 crontab 每 30 分钟调用一次。
# 只在 UTC 14 点（美东上午）和 UTC 21–02 点（北京时间 5–10 点）触发 GitHub 更新；
# 邮件是否发送、是否重复，由 GitHub 那边按“北京时间今天发过没有”判断，一天只发一封。
TOKEN_FILE="$HOME/.mtl_token"
H=$(date -u +%H)
[ -n "$FORCE" ] || case "$H" in 14|21|22|23|00|01|02) ;; *) exit 0 ;; esac
curl -s -o /dev/null -w "$(date -u '+%F %T') UTC  HTTP %{http_code}\n" -X POST \
  -H "Accept: application/vnd.github+json" \
  -H "Authorization: Bearer $(cat "$TOKEN_FILE")" \
  https://api.github.com/repos/Drlucaslu/market-traffic-light/actions/workflows/update.yml/dispatches \
  -d '{"ref":"main","inputs":{"auto":"true"}}'
