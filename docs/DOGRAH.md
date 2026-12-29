# Connect Dograh to Fieldproof

For the bundled open-source installation, start with [Dograh Community](DOGRAH_OSS.md). Automatic creation in the owner panel covers the graph, dispositions, opt-out tool and completion webhook below. Review them in the editor before publishing. Use these instructions for manual setup or Dograh Cloud.

With [production key management](PROVIDER_KEYS.md) enabled, use **Platform admin → API keys → Dograh** for the API key, agent UUID, workflow ID and webhook secret. These encrypted settings take precedence over corresponding environment entries. Use **Validate workflow** after saving.

Fieldproof selects eligible attendees, reserves quota and submits one outbound call per attempt to the configured Dograh server. Dograh runs the conversation using the telephony, speech and model providers configured in your Dograh account. Fieldproof imports the results, extracts evidence, applies the saved scoring rubric and updates usage. Do not upload the same list into a second Dograh campaign or enable independent automatic redials.

## 1. Create or select an agent

Follow [deployment setup](DEPLOY.md) with calling disabled. Use a Dograh organization with an approved outbound telephony configuration and active caller ID. Choose a Hindi-capable model, voice and transcriber. Confirm recording permission, maximum call duration, data retention, and India routing with your provider. Enforce the 180-second maximum in Dograh or your carrier before enabling live calls.

Create an API key in Dograh. Store it under DOGRAH_API_KEY in /etc/fieldproof.env. Keep all keys off the browser and out of chat. Use VOICE_PROVIDER=dograh. If you have an existing agent, skip creation and copy its numeric workflow ID and stable Agent UUID. An API Trigger node UUID is a different identifier.

From the release directory with dependencies installed, this command requests one editable agent from Dograh. It sends the supplied brief only, never a phone number. Cloud template generation may use credits. Community creation uses a local definition. The Community command also registers callbacks when PUBLIC_URL and DOGRAH_WEBHOOK_SECRET are set. Check the dashboard before retrying if the request times out.

```bash
cd /opt/fieldproof
sudo -u fieldproof .venv/bin/python -m infra.dograh_agent create
```

Copy the returned DOGRAH_WORKFLOW_ID and DOGRAH_AGENT_UUID to /etc/fieldproof.env. You can also create the workflow manually with [the agent brief](DOGRAH_AGENT.txt). In either case review the generated graph. Verify the opening disclosure, the permission gate, the transition to End Call and interruption settings. Enable Allow Interruption on the conversational Agent. Disable it during disclosure.

## 2. Configure the Agent node

Set the global and agent instructions from the brief. Confirm that the greeting resolves the company name. Start Call uses {{initial_context.company}}. In the Agent prompt use {{village}} and {{meeting_date}}. The trigger also supplies language, tenant_ref and attempt_ref. Keep both references out of speech. The expected product name and key messages stay in Fieldproof.

Enable Variable Extraction on the Agent node. Use the extraction prompt in the brief and configure these exact names and types.

| Variable | Type | Meaning |
|---|---|---|
| permission | boolean | Explicit agreement to this recorded verification |
| opt_out | boolean | No future contact requested |
| attended | string | yes, no or unsure |
| recall | string | Exact response to unaided product recall |
| understanding | string | Exact explanation, including relevant follow-ups |
| intent | string | Exact intention and reason |
| question_or_complaint | string | Verbatim issue or empty string |

Under Settings → General enable call disposition extraction. Set stable codes for completed (consented and all applicable answers, including denial of attendance), partial (consented but interrupted), refused, wrong_number, do_not_call, no_answer, busy, switched_off and failed. A missing permission cannot generate a charged completion. Unknown codes generate a review flag. Provider-specific status mappings require checking during the pilot.

## 3. Connect opt-out and completion

Generate a separate secret with `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`. Set DOGRAH_WEBHOOK_SECRET to that value. Configure the following two requests using a stored Dograh bearer credential with the same value. Use POST and application/json. Replace YOUR_DOMAIN with the actual HTTPS host. Do not put secrets in URLs.

* On the Agent, add an HTTP API tool named fieldproof_opt_out pointing to https://YOUR_DOMAIN/api/v1/webhooks/dograh/opt-out. Instruct it to run immediately when future calls are refused. Use preset parameters tenant_ref and attempt_ref from {{initial_context.tenant_ref}} and {{initial_context.attempt_ref}}, plus numeric workflow_run_id from {{initial_context.workflow_run_id}}. The model should never choose these IDs.
* Add a post-call Webhook node pointing to https://YOUR_DOMAIN/api/v1/webhooks/dograh/complete. Use this payload.

```json
{
  "tenant_ref": "{{initial_context.tenant_ref}}",
  "attempt_ref": "{{initial_context.attempt_ref}}",
  "workflow_run_id": "{{workflow_run_id}}"
}
```

Fieldproof checks the credential and matches the run to its tenant and attempt. For completion it fetches the authenticated Dograh record. The worker also polls pending runs each minute. Missed tool calls depend on post-call extraction for opt-out. A provider timeout while dialing requires manual reconciliation in Dograh. Fieldproof does not automatically redial an ambiguous request.

## 4. Verify before dialing

Use browser test calls in Dograh with synthetic context, including company, village, meeting_date, language and direction=outbound. Use a test endpoint or disable tools for browser tests with no corresponding Fieldproof reservation. Check refusal, interruptions, voluntary extra details, wrong number, complaint, opt-out and absence. Confirm the actual outputs in gathered_context. Review and publish the workflow. Run this read and validation check. It does not trigger a call.

```bash
sudo -u fieldproof .venv/bin/python -m infra.dograh_agent check
```

DOGRAH_TELEPHONY_CONFIGURATION_ID and DOGRAH_FROM_PHONE_NUMBER_ID optionally select routing. Without them Dograh uses its configured defaults. For recordings and original transcripts, enable appropriate artifact access and enter the exact trusted signed storage hostnames, comma-separated, in DOGRAH_MEDIA_HOSTS. Fieldproof restricts playback to authorized roles. No wildcard or arbitrary host is accepted. The optional artifact viewer requires a time-limited public_access_token from Dograh. A missing token or blocked storage host leaves the extracted responses available.

Twilio credentials still supply Fieldproof SMS OTP. Fieldproof uses Gemini or OpenAI for post-call answer matching. These are separate from the speech and model settings inside Dograh. When the approved pilot is ready, follow the switches in DEPLOY.md and restart the API and worker. Select one consented test attendee and check the Dograh run, recording, review evidence, usage and payment totals before increasing volume.

## Gemini for live calls

On Community, use [Gemini for Dograh](DOGRAH_OSS.md#connect-from-platform-admin) for separate live credentials, or configure your model in the editor.

In [Dograh Providers](https://docs.dograh.com/configurations/inference-providers), select **Add Provider**, choose **Google AI Studio**, enter a dedicated Gemini API key and save. Under **Voice Agents → your agent → Model → BYOK**, select that connection on the LLM tab and choose a supported Gemini model. Configure speech recognition and speech synthesis separately. Test the draft with an authorized internal number, then publish. Keep DOGRAH_API_KEY for the Fieldproof integration. Configure [post-call analysis](DEPLOY.md#gemini) separately.

## References

[Outbound Agent UUID](https://docs.dograh.com/api-reference/runs/trigger-workflow) · [Agent generator](https://docs.dograh.com/api-reference/agents/create-from-template) · [Variable extraction](https://docs.dograh.com/voice-agent/agent) · [HTTP tools](https://docs.dograh.com/voice-agent/tools/http-api) · [Webhooks](https://docs.dograh.com/developer/webhooks) · [Run details](https://docs.dograh.com/api-reference/runs/get-run)
