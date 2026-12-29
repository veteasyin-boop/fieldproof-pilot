# Fieldproof production installation

This release includes a native Linux installer and integrations for Dograh, Razorpay, Twilio, Gemini, OpenAI and optional SMTP. The installer does not provision third-party accounts, DNS, legal approvals, or cloud resources. The provider paths were tested with synthetic responses. Validate them in an authorized pilot before launch.

## 1. Prepare the server

Use a fresh Ubuntu 24.04 x86-64 host with systemd, Nginx, curl, unzip, Python 3.12 with venv and Node.js 22 or 24 with npm and /usr/bin/node. Use an approved region. Expose HTTPS only, plus HTTP for redirects and restricted administrative access. Configure DNS, provision a TLS certificate at /etc/letsencrypt/live/YOUR_DOMAIN and enable certificate renewal. Reserve ports 3000 and 8010 for loopback use.

Create an empty dedicated PostgreSQL 16+ database. Give the runtime login CONNECT, USAGE and CREATE on its schema. It must be a non-superuser without BYPASSRLS, database creation or role creation privileges. Use SCRAM and certificate verification for remote connections. The current installer runs migrations as this login. Separate ownership and runtime privileges during independent production security review.

Extract the archive into /opt so its root is /opt/fieldproof. Use a trusted, root-owned release readable by the service account. Do not copy local .env, .pg, node_modules, .next or backup files. From the project root run these commands.

```bash
cd /opt/fieldproof
sudo install -m 600 .env.production.example /etc/fieldproof.env
python3.12 -c 'import secrets; print(secrets.token_urlsafe(32)+"=")'
sudoedit /etc/fieldproof.env
```

The printed 44-character value is the Fernet SECRET. Generate once per installation, store securely and retain it for backups. Never share credentials in chat or commit them. Use one assignment per line. Avoid shell substitutions. Enter credentials directly in the restricted server file.

## 2. Configure the services

| Settings | Required configuration |
|---|---|
| APP_ENV, DEMO | Keep production and 0. Never enable the demo on a real database. |
| PUBLIC_URL | Canonical HTTPS origin with no path, port or trailing slash. |
| DATABASE_URL | Dedicated PostgreSQL connection string. Percent-encode special characters. |
| DEMO_SLUG, PLATFORM_PHONE | The platform login code, default platform, and its owner's ten-digit Indian mobile number. These bootstrap the owner once. Keep the code stable. The variable name is shared with local setup. |
| TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN | Credentials from the operator-approved Twilio account. Twilio signs callbacks with the auth token. |
| TWILIO_SMS_FROM, OTP_TEMPLATE | Approved sender and registered text including the literal {code} placeholder. Confirm India routing, template and DLT requirements before enabling delivery. |
| RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET | Matching Razorpay credentials. Start with test mode. Use a separate clean database and keys for live mode. |
| RAZORPAY_WEBHOOK_SECRET | Independent random webhook signing secret, identical to the one in the provider dashboard. |
| TWILIO_VOICE_FROM, TWILIO_HINDI_VOICE | Approved outbound number in E.164 and a Twilio Say voice compatible with hi-IN on your account. Verify outbound India permissions and recording access. |
| LLM_PROVIDER | The production template uses gemini. Existing installations can keep openai. Only the selected credentials are required for live calls. |
| GEMINI_API_KEY, GEMINI_MODEL | Google AI Studio key and structured output model ID for Gemini. |
| OPENAI_API_KEY, OPENAI_MODEL | OpenAI project key and model supporting Responses structured output. Confirm provider processing and data transfer terms. |
| LIVE_MAIL | Optional. Set to 1 only with SMTP_HOST, SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD and approved SMTP_FROM. The transport uses implicit TLS, normally port 465. Enter a verified admin email during onboarding. |

In Razorpay configure the exact URL https://YOUR_DOMAIN/api/v1/webhooks/razorpay and subscribe to payment_link.paid. The account must be approved for Payment Links and INR settlement. Twilio callback URLs are supplied per call. Allow its signed POSTs to /api/v1/twilio/ without redirects or request rewriting. Keep recordings private at the provider.

### Conversational calling

The new template selects the [bundled Dograh Community installation](DOGRAH_OSS.md). For a fresh combined installation prepare the voice server configuration first and use the combined installer command in that guide. Dograh Cloud users must set DOGRAH_HOSTING=cloud and clear DOGRAH_API_ORIGIN. Follow [Dograh setup](DOGRAH.md) to create the agent, enable extraction and configure the two callback endpoints. The Twilio voice fields above only apply to the alternative Twilio modes. Dograh handles telephony through your connected provider. Twilio SMS is separate. Older configurations without VOICE_PROVIDER retain keypad mode.

For direct Twilio conversational calling instead, set VOICE_PROVIDER=conversation, configure both Twilio voice fields, accept the [ConversationRelay onboarding terms](https://www.twilio.com/docs/voice/conversationrelay/onboarding) and proxy WebSocket upgrades under /api/v1/conversation/ using the bundled Nginx file. CONVERSATION_MODEL defaults to the selected provider model and must support structured output. RELAY_VOICE_ID optionally selects a compatible Hindi ElevenLabs voice. The model gets transcripts to steer follow-ups. Check provider data terms before enabling. Never run a separate Dograh campaign against Fieldproof contacts.

## 3. Install

For production **Platform admin → API keys**, follow [the one-time setup](PROVIDER_KEYS.md) before the first installer run. Use the initialization flag once. The standard installation below reads provider credentials from server environment variables.

```bash
cd /opt/fieldproof
sudo bash infra/production/install.sh
sudo systemctl status fieldproof@{api,worker,web}
curl -fsS https://YOUR_DOMAIN/api/v1/health
```

The installer creates the service user, installs dependencies, builds Next.js, checks the database and required settings, applies SQL migrations, provisions the platform owner, installs Nginx configuration and starts three systemd services. It requires an existing certificate and writes /etc/nginx/conf.d/fieldproof.conf. The health response must report production. Keep calling false initially. If a dependency or service fails, inspect systemctl and journalctl for the relevant unit. Health verifies database connectivity and mode only. It cannot verify account approvals or credit balances.

## 4. Onboard and bill

1. Sign in with the platform code and owner mobile. Select Plan catalog, then New plan. Enter fees, monthly call cap, seat cap, completed and partial call rates, and GST. Publish the plan.
2. Create a tenant with an administrator name and phone. The company code is its login identifier. Under Content, save or publish a plain-text announcement and support contact. This content is public on the sign-in page.
3. The tenant admin signs in with the company code and reviews Usage & billing. Create products and staff, set the campaign and capture consent. Plan revisions create new versions. Explicitly assign a version to each existing tenant you want to migrate. Limits and future call prices change immediately. Issued invoices stay unchanged.
4. The invoice includes the current monthly fee, first-month setup, previous month's metered calls and GST. Each completed or partial call consumes one unit. Pending calls reserve capacity. Unanswered attempts consume no billable quota. Calendar months use IST. Calls pause at the cap, during suspension or on overdue invoices. A seat is an active non-platform user. Monthly charges continue during call suspension. Verify these defaults against contracts before issuing invoices.
5. Use Payments to inspect invoices. Checkout is one hosted Razorpay payment per invoice. The signed webhook or a fresh server-side lookup settles it. There is no automatic card debit. Reconcile expired or disputed links, ambiguous provider timeouts, refunds and tax documentation manually. Do not create another payment while the status is uncertain. Statements require accountant review before use as statutory GST invoices.

## 5. Pilot and operations

Keep LIVE_CALLS=0, STOP_CALLS=1 and OPERATOR_APPROVED=0 until the organization has documented approval for the pilot. Confirm lawful consent, DND, telecom routing, recording disclosure and authorized data processing. Start with a dedicated pilot tenant and approved numbers. Set LIVE_CALLS=1, STOP_CALLS=0 and OPERATOR_APPROVED=1 only after these checks. Restart fieldproof@api and fieldproof@worker after changing credentials or switches. STOP_CALLS=1 stops new dispatch on restart. In-flight calls may finish.

Inspect provider logs and compare one authorized OTP, one test-mode payment and one consented verification cycle against account records. Verify repeat callbacks, an opt-out, the recording and the scoring evidence. Reconcile pending, sending and reconcile records against provider dashboards before retrying. Review failed extractions manually. Confirm the remaining launch checks in PILOT.md.

Daily encrypted tenant snapshots go to BACKUP_DIR. Configure protected offsite backups, key escrow, rotation, monitored restores, rate alerts and retention with your infrastructure team. The application restricts recording playback after 90 days. Provider deletion and transcript erasure require separate operational controls. Preserve the root tenant, plan records and tenant directories in recovery. Do not run tests or infra/start.py on a live database.

## Official integration references

- [Razorpay Standard Payment Links](https://razorpay.com/docs/api/payments/payment-links/create-standard/) and [signature verification](https://razorpay.com/docs/webhooks/validate-test/)
- [Twilio calls](https://www.twilio.com/docs/voice/api/call-resource), [speech gathering](https://www.twilio.com/docs/voice/twiml/gather), [SMS](https://www.twilio.com/docs/messaging/api/message-resource) and [callback validation](https://www.twilio.com/docs/usage/security)
- [OpenAI structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs/)

## Gemini

Create a server key in [Google AI Studio](https://aistudio.google.com/apikey) and choose a [structured output model](https://ai.google.dev/gemini-api/docs/structured-output) available to your project. In /etc/fieldproof.env set the following values, replacing both placeholders.

```dotenv
LLM_PROVIDER=gemini
GEMINI_API_KEY=<server-key>
GEMINI_MODEL=<model-id-without-models-prefix>
CONVERSATION_MODEL=
```

Restart with `sudo systemctl restart fieldproof@api fieldproof@worker`. Fieldproof sends product context and responses for answer extraction. Direct Twilio ConversationRelay also sends recent dialogue for turn decisions. For [Dograh live calls](DOGRAH.md#gemini-for-live-calls), use the separate Gemini for Dograh card on Community or configure the model in the editor. Confirm provider data terms, billing and quotas for each connection. The platform does not synchronize Google balances. Keep keys out of browser settings and source control. Run an authorized pilot and verify transcript evidence and score before increasing volume.
