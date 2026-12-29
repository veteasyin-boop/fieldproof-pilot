# Platform owner guide · API keys

## Before setup

For [Dograh Community](DOGRAH_OSS.md), the first owner can generate a validated draft from the Community API key. Fieldproof generates the callback secret and retrieves the workflow IDs. Configure live Google credentials separately under Gemini for Dograh.

Use the dedicated [production installation](DEPLOY.md) with a fresh PostgreSQL database, TLS and an approved SMS sender. The shared pilot allows role switching, ignores provider credentials and refuses updates. Never put real provider keys in the pilot, Netlify, client-side variables, Git, screenshots or chat.

The panel controls credentials shared across all companies. Changes take effect on subsequent provider operations. They do not activate calls, approve campaigns or create keys at the provider. Keep live calling off during setup and rotation. Provider activity, including production OTP messages, can incur charges.

## One-time server setup

1. Install the API and worker on the same Linux host with persistent, private storage. Use the release installer and /etc/fieldproof.env. The default service account must own /var/lib/fieldproof with mode 0700. Render Free has ephemeral storage and cannot keep this file.
2. Configure the platform phone, company code, PUBLIC_URL, SECRET, DATABASE_URL and initial Twilio SMS credentials and template as described in DEPLOY.md. SMS must work before the first sign-in. Keep LIVE_CALLS=0, STOP_CALLS=1, OPERATOR_APPROVED=0 and LIVE_MAIL=0. Choose VOICE_PROVIDER and LLM_PROVIDER on the server. Razorpay may be left entirely blank until configured via the panel.
3. Generate a separate key on the trusted server with `python3.12 -c 'import secrets; print(secrets.token_urlsafe(32)+"=")'`. Keep this value separate from SECRET and store a recovery copy in a password manager. Set the following two entries in /etc/fieldproof.env, replacing the placeholder.

```dotenv
PROVIDER_ENV_KEY=<independent-Fernet-key>
PROVIDER_ENV_FILE=/var/lib/fieldproof/providers.enc
```

4. For the first initialization only, run `sudo bash infra/production/install.sh --init-keys` from /opt/fieldproof. This creates an empty encrypted file and refuses to overwrite an existing one. For subsequent upgrades run the installer without the flag. If initialization succeeded but later installation steps failed, fix those steps and rerun without the flag.
5. Verify the production health endpoint, SMS login and owner access. Ensure your reverse proxy and monitoring services never record request bodies, OTPs, authorization headers or cookies. Use HTTPS and the exact configured origin. Back up the encrypted file separately from the key. Tenant exports and backups exclude this file.

## Add or rotate

Sign in with the platform company code and registered owner phone. Under **Administration → API keys**, expand the provider and choose **Add credentials** or **Rotate credentials**. Enter new values from the provider. Leave existing fields blank to retain them. Select **Send verification code**, enter the six-digit SMS code and save. Codes expire after five minutes with at most five attempts. Wait one minute before resending. Each challenge is bound to the session, selected provider and current credential revision. The next challenge invalidates the previous code.

| Provider | Fields in the panel | Separate configuration |
|---|---|---|
| Dograh | API key, agent UUID, numeric workflow ID, independent webhook secret | [Publish the agent, set both callbacks, carrier, model, voice and trusted media hosts](DOGRAH.md) |
| Google Gemini | API key and model ID | Select gemini on the server. Use a separate model connection for live calls. |
| Gemini for Dograh | Dedicated API key and Gemini model ID | Community stores and validates the key. Fieldproof retains the connection ID and model. |
| OpenAI | API key and model ID | Select openai on the server if using this alternative |
| Twilio | Account SID and auth token | SMS sender, template and optional direct voice routing on the server |
| Razorpay | Key ID, key secret and separate webhook secret | Payment Links and matching webhook at Razorpay |
| SMTP | Username and password | Host, port, sender and mail switch on the server |

Configured means present. Use **Validate workflow** in the Dograh card to verify workflow identity and graph configuration without initiating a call. This does not test carrier routing, callbacks or publication. Verify the provider dashboard and use a consented pilot before live use. Replacing a value in Fieldproof does not revoke the previous key at the provider.

## Recovery and rotation safety

Drain outstanding calls and payments before rotating webhook secrets. Coordinate webhook updates at both ends. Verify incoming and outgoing traffic before revoking the previous provider keys and removing superseded environment entries. The encrypted file takes precedence over bootstrap values. Confirm new Twilio credentials independently before saving, since incorrect values can block OTP login. Have a restricted backup and a tested recovery plan ready.

If settings become unreadable, edits and provider lookups fail closed. Stop the API and worker, restore the last verified encrypted file and its matching environment key with owner-only file permissions, and restart both services. Verify all restored credentials before enabling traffic. Keep the platform master key and server environment outside the panel. Never initialize over a lost or damaged store.
