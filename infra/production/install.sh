#!/bin/bash
# Run from /opt/fieldproof after provisioning the OS, database, DNS, TLS and env.
set -euo pipefail
cd /opt/fieldproof
[[ $(id -u) == 0 && -x /usr/bin/node && -f /etc/fieldproof.env ]]
if ! id fieldproof >/dev/null 2>&1; then useradd --system --home-dir /var/lib/fieldproof --shell /usr/sbin/nologin fieldproof; fi
install -d -m 700 -o fieldproof -g fieldproof /var/lib/fieldproof
chown root:fieldproof /etc/fieldproof.env
chmod 640 /etc/fieldproof.env
[[ ! -e .env && ! -e .pg ]]
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
export NEXT_TELEMETRY_DISABLED=1
npm ci --prefix apps/web
npm run build --prefix apps/web
if [[ " $* " == *" --init-keys "* ]]; then
  runuser -u fieldproof -- .venv/bin/python -m apps.api.provider_env
fi
runuser -u fieldproof -- .venv/bin/python -c 'from dotenv import load_dotenv; load_dotenv("/etc/fieldproof.env"); from infra.production import bootstrap; bootstrap()'
domain=$(.venv/bin/python -c 'from dotenv import dotenv_values;print(dotenv_values("/etc/fieldproof.env")["PUBLIC_URL"].split("//")[1])')
[[ "$domain" =~ ^[a-z0-9.-]+$ && -f /etc/letsencrypt/live/$domain/fullchain.pem ]]
sed "s/DOMAIN/$domain/g" infra/production/nginx.conf >/etc/nginx/conf.d/fieldproof.conf
nginx -t
install -m 644 infra/production/fieldproof@.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable fieldproof@{api,worker,web}
systemctl restart fieldproof@{api,worker,web}
systemctl reload nginx
curl --retry 10 --retry-connrefused --retry-delay 2 -fsS http://127.0.0.1:8010/api/v1/health
if [[ " $* " == *" --with-dograh "* ]]; then
  bash infra/dograh-community/install.sh
fi
