#!/usr/bin/env bash
# Deploy EVO website to nginx. Run once with sudo:
#   sudo bash ~/evocode/website/deploy.sh
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
install -d /var/www/html
install -m 644 "$HERE/index.html" /var/www/html/index.html
install -m 644 "$HERE/evonation.nginx.conf" /etc/nginx/sites-available/evonation
ln -sf /etc/nginx/sites-available/evonation /etc/nginx/sites-enabled/evonation
# default site would fight for default_server
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl reload nginx
echo "Deployed. https://evonation.net should now serve EVO."
echo "Chat needs: evo --web-password  then  evo --install-api"
