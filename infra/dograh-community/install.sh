#!/bin/bash
# Fresh install on the Fieldproof host. Secrets never enter the build environment.
set -euo pipefail
umask 022
root=/opt/fieldproof-dograh
dir=/opt/fieldproof/infra/dograh-community
vendor=/opt/fieldproof/vendor
config=/etc/fieldproof-dograh.env
pin=985f0ea6c9fb9c88bc6fee6fac05d8bd5463c7f6
pipepin=28ead3c58c94314998c97e7052b03d6268c9d4f9
[[ $EUID == 0 && -t 0 && -f $config && ! -L $config && $(stat -c '%u:%a' "$config") == 0:600 ]]
[[ ! -e $root && ! -e /etc/nginx/conf.d/fieldproof-dograh.conf ]] || { echo "Existing release found. Preserve state and review the upgrade guide."; exit 1; }
domain=$(sed -n 's|^PUBLIC_BASE_URL=https://||p' "$config")
[[ "$domain" =~ ^[a-z0-9.-]+$ && -f /etc/letsencrypt/live/$domain/fullchain.pem ]]
if [[ -f /etc/fieldproof.env ]] && grep -Fqx "PUBLIC_URL=https://$domain" /etc/fieldproof.env; then
  echo "Use a separate hostname for the voice editor."
  exit 1
fi
grep -qx 'ENABLE_SIGNUP=false' "$config"
grep -qx 'DEPLOYMENT_MODE=oss' "$config"
[[ $(/usr/bin/node -p 'process.versions.node.split(".")[0]') == 24 ]]
for bin in git npm uv python3.13 ffmpeg nginx systemd-run curl; do command -v "$bin" >/dev/null; done
if ! id fpvoice >/dev/null 2>&1; then
  useradd --system --home-dir /var/lib/fpvoice --shell /usr/sbin/nologin fpvoice
fi
if ! id fpvoiceui >/dev/null 2>&1; then
  useradd --system --home-dir /nonexistent --shell /usr/sbin/nologin fpvoiceui
fi
install -d -m 700 -o fpvoice -g fpvoice /var/lib/fpvoice
install -d -m 755 -o fpvoice -g fpvoice "$root"
cd "$root"
build() {
  runuser -u fpvoice -- env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/var/lib/fpvoice NEXT_TELEMETRY_DISABLED=1 "$@"
}
if [[ -f "$vendor/dograh.tar.gz" || -f "$vendor/pipecat.tar.gz" ]]; then
  (cd "$vendor" && sha256sum --strict --check "$dir/sources.sha256")
  build tar --no-same-owner -xzf - < "$vendor/dograh.tar.gz"
  build tar --no-same-owner -C pipecat -xzf - < "$vendor/pipecat.tar.gz"
else
  build git init -q
  build git remote add origin https://github.com/dograh-hq/dograh.git
  build git fetch --depth 1 origin "$pin"
  build git checkout --detach FETCH_HEAD
  [[ $(build git rev-parse HEAD) == "$pin" ]]
  build git submodule update --init --depth 1 -- pipecat
  [[ $(build git -C pipecat rev-parse HEAD) == "$pipepin" ]]
fi
build uv venv --python python3.13 venv
build uv pip install --python venv/bin/python -r api/requirements.txt
build uv pip install --python venv/bin/python './pipecat[cartesia,deepgram,openai,elevenlabs,groq,google,azure,sarvam,soundfile,silero,webrtc,speechmatics,openrouter,camb,mcp,inworld,smallest,aws-nova-sonic]'
cd ui
build npm ci
build env NODE_OPTIONS=--max-old-space-size=4940 NEXT_PUBLIC_NODE_ENV=oss NEXT_PUBLIC_BACKEND_URL="https://$domain" BACKEND_URL=http://127.0.0.1:18361 DOGRAH_UPDATES_MODE=disabled npm run build
build cp -R public .next/standalone/
build cp -R .next/static .next/standalone/.next/
build chmod -R a+rX .next/standalone
cd "$root"
install -m 644 "$dir"/{owner.py,run.sh} .
install -m 644 "$dir"/fieldproof-dograh*.service /etc/systemd/system/
systemctl daemon-reload
task() {
  systemd-run --quiet --wait --collect --uid=fpvoice --working-directory="$root" \
    --property="EnvironmentFile=$config" --setenv="PYTHONPATH=$root" --setenv=HOME=/var/lib/fpvoice "$@"
}
task --pipe "$root/venv/bin/python" -m alembic -c api/alembic.ini upgrade head
task --pty "$root/venv/bin/python" "$root/owner.py"
systemctl enable --now fieldproof-dograh@{api,worker} fieldproof-dograh-editor
curl --retry 36 --retry-connrefused --retry-delay 3 -fsS http://127.0.0.1:18361/api/v1/health | python3 -c 'import json,sys; d=json.load(sys.stdin); assert (d["status"],d["edition"],d["deployment_mode"],d["signup_enabled"])==("ok","community","oss",False)'
curl --retry 8 --retry-connrefused --retry-delay 2 -fsS http://127.0.0.1:18362/ -o /dev/null
systemctl is-active --quiet fieldproof-dograh@worker
sed "s/DOMAIN/$domain/g" "$dir/nginx.conf" >/etc/nginx/conf.d/fieldproof-dograh.conf
nginx -t
systemctl reload nginx
echo "Community editor ready at https://$domain. Sign in and create a dedicated API key. Calling remains controlled by Fieldproof."
