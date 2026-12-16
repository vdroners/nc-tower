#!/bin/sh
# Rebuild PNGs. Needs node_modules (symlink ok). Mock data only; no network.
set -e
cd "$(dirname "$0")"; H=$(pwd); OUT=${HARNESS_OUT:-/tmp/turouteui-h}
HARNESS_OUT=$OUT npx webpack --mode development --config $H/webpack.harness.config.js
for v in routes none; do
  pre=''; [ $v = none ] && pre='window.__NO_ROUTES__=true;'
  printf '<!doctype html><html><head><meta charset="utf-8"></head><body><div id="app"></div><script>%s</script><script src="harness.js"></script></body></html>' "$pre" > $OUT/$v.html
done
C="google-chrome --headless --no-sandbox --disable-gpu --allow-file-access-from-files --virtual-time-budget=5000"
$C --window-size=1280,800 --screenshot=$H/01-desktop-route-strip.png file://$OUT/routes.html
$C --window-size=420,800 --screenshot=$H/02-phone-route-line.png file://$OUT/routes.html
$C --window-size=1280,800 --screenshot=$H/03-no-routes-control.png file://$OUT/none.html
