# Fieldproof with Dograh Community

Use this installation to run the open-source Dograh API, ARQ worker and editor alongside Fieldproof. The two applications have separate logins and databases. The new Fieldproof production example sends voice requests over loopback. No Dograh Cloud subscription is required for this path. The Netlify and Render pilot stays in simulation mode.

## What is included

| Component | Source | Purpose |
|---|---|---|
| Dograh Community 1.56.0 | [dograh-hq/dograh at 985f0ea](https://github.com/dograh-hq/dograh/tree/985f0ea6c9fb9c88bc6fee6fac05d8bd5463c7f6) | Voice APIs, worker, graph engine and web editor |
| Dograh Pipecat fork | [dograh-hq/pipecat at 28ead3c](https://github.com/dograh-hq/pipecat/tree/28ead3c58c94314998c97e7052b03d6268c9d4f9) | Real-time speech pipeline |
| Fieldproof | [Production guide](DEPLOY.md) | Tenant data, quota, scheduling, OTP, scoring, billing and audit |

The full release ZIP includes both unmodified source archives in `vendor/`, each with its upstream BSD 2-Clause license. The installer checks [both hashes](../infra/dograh-community/sources.sha256). A Git checkout fetches those same revisions when the archives are absent. Private enterprise and cloud submodules are excluded. Python and npm packages still require internet access. Review upstream notices and dependency licenses before redistribution.

## Prepare a server

Use a persistent Linux x86-64 server with systemd and Nginx. Allow at least 4 vCPU and 8 GB RAM for Dograh and leave additional capacity for Fieldproof and storage. Plan 16 GB RAM and 30 GB free disk for a combined installation, then measure actual load before increasing concurrency. A sleeping free web service or a set of short-lived functions cannot run this entire stack. Existing hardware can avoid a new hosting bill. Phone numbers, carrier minutes, SMS, model and voice usage, DNS, hosting and storage may incur charges.

1. Follow [Fieldproof setup](DEPLOY.md) through server and configuration preparation. Use a trusted root-owned release at `/opt/fieldproof` readable by the service accounts. Install Python 3.12 for Fieldproof, Python 3.13 and uv for Dograh, Node 24 at `/usr/bin/node`, npm, FFmpeg, libsndfile, Git, curl, Nginx and build tools. Make the binaries available under /usr/bin or /usr/local/bin to service users.
2. Use separate HTTPS hosts for the two apps. Provision certificates under `/etc/letsencrypt/live/<host>/`. Keep PostgreSQL, Redis and ports 18361 and 18362 private. The supplied voice proxy forwards API and WebSocket requests and disables access logs. Limit editor access to trusted operators. Preserve the public HTTPS and WebSocket routes required by your telephony carrier.
3. Use a separate empty PostgreSQL database and account for Dograh. Have a database administrator enable `CREATE EXTENSION IF NOT EXISTS vector;` on that database. Have the Dograh role own its schema. Provide a password-protected Redis instance with its own data and a private MinIO-compatible storage service over TLS with access to the voice-audio bucket. Use encrypted disks, database connections and backups, narrow database access, and set media retention at the bucket. Treat the upstream database as a credential store. Fieldproof's encryption key does not protect the Dograh database.
4. Configure [production credentials and owner OTP](PROVIDER_KEYS.md) in /etc/fieldproof.env. The first SMS login needs working Twilio SMS credentials on the server. Keep the four Dograh credential values blank for automatic creation. Choose the following settings, replacing the storage host. Existing Cloud installations can retain `DOGRAH_HOSTING=cloud` with an empty origin. Never reuse credentials across deployments.

```dotenv
VOICE_PROVIDER=dograh
DOGRAH_HOSTING=self_hosted
DOGRAH_API_ORIGIN=http://127.0.0.1:18361
DOGRAH_MEDIA_HOSTS=storage.example.com
LLM_PROVIDER=gemini
LIVE_CALLS=0
STOP_CALLS=1
OPERATOR_APPROVED=0
```

## Install both services

Run once in a private terminal. Replace the two hostnames. The first command prompts for the Dograh database URL, Redis URL, storage access key and storage secret. It creates /etc/fieldproof-dograh.env with mode 0600, independent random signing secrets, disabled public signup, recording uploads off, telemetry off and managed provisioning directed at a closed local port. No managed service key is needed. Use URLs of the form `postgresql+asyncpg://USER:PASSWORD@HOST/DB` and `rediss://USER:PASSWORD@HOST/0`. Percent-encode reserved characters. Plain Redis is limited to loopback.

```bash
cd /opt/fieldproof
sudo python3 infra/dograh-community/configure.py voice.example.com storage.example.com
sudo bash infra/production/install.sh --init-keys --with-dograh
```

For an existing Fieldproof installation with key management already initialized, run only the configuration command and `sudo bash infra/dograh-community/install.sh`. Apply the new Fieldproof release, set the hosting variables in /etc/fieldproof.env and restart the Fieldproof API and worker. Do not initialize an existing encrypted store again.

The installer prompts for the Community owner's email and password. The account is created inside a local process without opening signup on a network port. The API and worker run as fpvoice, the editor as fpvoiceui. The editor does not receive the backend environment file. Check readiness before adding credentials.

```bash
sudo systemctl status fieldproof-dograh@api fieldproof-dograh@worker fieldproof-dograh-editor
sudo -u fieldproof .venv/bin/python -m infra.dograh_agent health
curl -fsS https://voice.example.com/api/v1/health
```

Expect community, oss, status ok and signup_enabled false. Use the Community owner login at the voice hostname. Create a dedicated organization API key with access to workflows, tools, credentials and model connections. Restrict membership to trusted operators. Tenant staff should use Fieldproof only.

## Connect from Platform admin

1. Open **Platform admin → API keys → Dograh Community → Check server**. The check sends no key. Select **Add credentials → Create Hindi verification draft**. Enter the key issued by your Community server, request the SMS code, then select **Create draft and save**. This action is available for a new configuration with calling disabled. To reuse an agent, select **Connect existing workflow** and follow the [manual callback instructions](DOGRAH.md).
2. Fieldproof registers a new bearer credential, the fieldproof_opt_out tool and a completion webhook. It creates a Hindi graph locally from the versioned brief, sets a 180-second limit and nine dispositions, validates the IDs and graph, and saves the four values in encrypted storage. The creation step never dials. If an operation times out, inspect the Community organization for partially created resources before retrying. Remove only confirmed unused drafts, tools and credentials or finish the mapping manually. A failed save cannot roll back remote resources.
3. Use **Gemini for Dograh** to add a separate Google AI Studio API key and a supported Gemini text model for the live conversation. The key goes to your Community server for storage and a provider check that may consume credits. Fieldproof stores the connection UUID and model and sends those as an LLM override on subsequent attempts. Rotation updates that connection. Use **Google Gemini** separately for Fieldproof analysis. The keys can have separate usage limits. Avoid putting them in frontend variables.
4. In the Community editor configure a working base pipeline, Hindi speech recognition, speech synthesis, carrier, verified outbound number, retries, recording policy and retention. Review the draft and set up an approved route to the number. Verify the greeting matches the actual recording policy. Recording uploads start disabled. Enable them on the voice server only after permission and a storage test. Configure DOGRAH_TELEPHONY_CONFIGURATION_ID and DOGRAH_FROM_PHONE_NUMBER_ID when the defaults are unsuitable.
5. Run **Validate workflow**, review the [conversation checklist](DOGRAH.md#4-verify-before-dialing) with synthetic context, and publish in Dograh. Verify consent, opt-outs, questions, WebSockets and result reconciliation. Allowlisted HTTPS media hosts are required for any external storage redirects. After approval, follow the [controlled launch procedure](DEPLOY.md#5-pilot-and-operations). An upload alone never enables calling.

## Operations

Keep calling stopped while rotating callback secrets, replacing servers or migrating data. Drain pending attempts first. Update the bearer credential in Community and the webhook secret in Fieldproof together. A failed Community connection never retries through Dograh Cloud. The Fieldproof worker polls pending runs in addition to listening for completion notices.

Before upgrading, snapshot the two databases, Redis state, object storage, server configuration and Fieldproof encrypted store. Stage new pins in an isolated environment, verify schema upgrades, test the UI and repeat the no-call checks before changing traffic. The installer refuses to replace an existing voice directory or proxy. For a failed first install, preserve logs and state, inspect the failing step, and move aside only the failed release after stopping its services. Do not repeat owner creation or reinitialize production credentials. Roll back code and matching data together when required.
