#!/bin/bash
# Run the server's proxied BookMyShow collector now, in the background, exactly as its cron job does (same lock, same log).
# For starting a run by hand from the Lightsail browser terminal, which can't type the symbols the cron line needs:
#   cd gigsnshows && git pull && bash tools/trialnow.sh
# Follow it with: tail collect-proxy.log  (in the home folder)
cd "$HOME" || exit 1
nohup flock -n /tmp/gns-proxy.lock env COLLECTOR=proxy PYTHON="$HOME/venv/bin/python" "$HOME/gigsnshows-proxy/collect.sh" \
  >> "$HOME/collect-proxy.log" 2>&1 < /dev/null &
echo "proxied collector started in the background (pid $!); it takes about 30-45 minutes"
