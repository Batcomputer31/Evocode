#!/usr/bin/env bash
# Deploy EVO website.
# Normal updates need NO sudo: nginx proxies everything to the EVO API,
# which serves website/index.html fresh on every request. Editing the
# file IS deploying. This script just restarts the API and verifies.
# Sudo is only needed if the nginx conf itself changed (rare).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
INSTALLED=/etc/nginx/sites-available/evonation

if [ "$(id -u)" -eq 0 ]; then
    install -m 644 "$HERE/evonation.nginx.conf" "$INSTALLED"
    ln -sf "$INSTALLED" /etc/nginx/sites-enabled/evonation
    rm -f /etc/nginx/sites-enabled/default
    nginx -t
    systemctl reload nginx
    echo "nginx conf installed. From now on updates are sudo-free:"
    echo "edit website/index.html and it is live. No deploy step."
    exit 0
fi

if ! cmp -s "$HERE/evonation.nginx.conf" "$INSTALLED" 2>/dev/null; then
    echo "nginx conf changed — one sudo run needed, then never again:"
    echo "  sudo bash ~/evocode/website/deploy.sh"
    exit 1
fi

systemctl --user restart evo-api
sleep 1
curl -fsS http://127.0.0.1:8765/health >/dev/null
curl -fsS https://evonation.net/health >/dev/null
echo "Live. https://evonation.net serves current website/index.html (no sudo used)."
