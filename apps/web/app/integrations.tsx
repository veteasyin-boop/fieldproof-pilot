import { useEffect, useState, FormEvent } from "react";
import {
  ChevronDown,
  KeyRound,
  LockKeyhole,
  ShieldCheck,
  RefreshCw,
} from "lucide-react";

type Provider = {
  id: string;
  fields: Record<string, boolean>;
  updated: number | null;
};
type Status = {
  demo: boolean;
  editable: boolean;
  voice: string;
  llm: string;
  calling: boolean;
  providers: Provider[];
};
type RequestAPI = (path: string, data?: unknown) => Promise<unknown>;
const base = "control/integrations";
const names: Record<string, [string, string]> = {
  dograh: ["Dograh", "Voice agent and call results"],
  gemini: [
    "Google Gemini",
    "Answer extraction and direct Twilio conversations",
  ],
  openai: ["OpenAI", "Answer extraction and direct Twilio conversations"],
  twilio: ["Twilio", "SMS verification and optional direct calls"],
  razorpay: ["Razorpay", "Payment links and signed webhooks"],
  smtp: ["SMTP", "Weekly report delivery"],
};
const guidelines: Record<string, string> = {
  dograh:
    "Use the published agent UUID and numeric workflow ID. Set a separate random webhook secret of at least 32 characters on both callback nodes. Configure speech, telephony and the live model inside Dograh.",
  gemini:
    "Use a Google AI Studio key and a structured output model ID without the models/ prefix. For live Dograh conversations, add a separate connection in Dograh → Providers → Google AI Studio.",
  openai:
    "Use an OpenAI project key and a Responses model that supports structured output.",
  twilio:
    "The first login requires a working SMS sender configured on the server. Verify new credentials in Twilio first. An invalid replacement can block future sign-ins.",
  razorpay:
    "Use a matching key pair and an independent webhook secret. Update the matching webhook in Razorpay during rotation.",
  smtp: "Keep the approved mail host, port and sender on the server. Use an app password for the configured account.",
};
const message = (e: unknown) =>
  e instanceof Error ? e.message : "Unable to reach the server";
function CredentialEditor({
  provider,
  api,
  updated,
  cancel,
}: {
  provider: Provider;
  api: RequestAPI;
  updated: () => void;
  cancel: () => void;
}) {
  const [challenge, setChallenge] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const url = base + "/" + provider.id;
  async function issue() {
    setBusy(true);
    setError("");
    try {
      const r = (await api(url + "/challenge", {})) as { challenge: string };
      setChallenge(r.challenge);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const data = new FormData(form);
    const values = Object.fromEntries(
      Object.keys(provider.fields)
        .filter((k) => data.get(k))
        .map((k) => [k, data.get(k)]),
    );
    if (!Object.keys(values).length) {
      setError("Enter at least one replacement value.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await api(url + "/rotate", { challenge, code: data.get("code"), values });
      form.reset();
      updated();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="keyEditor">
      <p>
        Applies to every company. Saved credentials cannot be displayed. Leave
        existing fields empty to keep them.
      </p>
      <form onSubmit={submit} autoComplete="off" method="post">
        {Object.entries(provider.fields).map(([field, saved]) => (
          <label key={field}>
            {field}
            <input
              name={field}
              type="password"
              autoComplete="new-password"
              spellCheck={false}
              maxLength={512}
              required={!saved}
              placeholder={saved ? "Keep current value" : "Required"}
            />
          </label>
        ))}
        {challenge && (
          <label>
            Verification code
            <input
              type="text"
              autoComplete="one-time-code"
              required
              inputMode="numeric"
              pattern="[0-9]{6}"
              name="code"
              placeholder="6-digit SMS code"
            />
            <small>Sent to the platform owner. Expires in five minutes.</small>
          </label>
        )}
        {error && <span role="alert">{error}</span>}
        <div className="flex">
          {challenge && (
            <button className="primary" disabled={busy}>
              Save changes
            </button>
          )}
          <button
            type="button"
            className={challenge ? "" : "primary"}
            onClick={issue}
            disabled={busy}
          >
            {challenge ? "Resend code" : "Send verification code"}
          </button>
          <button type="button" onClick={cancel} disabled={busy}>
            Cancel
          </button>
        </div>
      </form>
    </div>
  );
}
export function Integrations({ api }: { api: RequestAPI }) {
  const [state, setState] = useState<Status>(),
    [open, setOpen] = useState("dograh"),
    [editing, setEditing] = useState(false),
    [feedback, say] = useState(""),
    [error, fail] = useState(""),
    [checking, check] = useState(false);
  async function refresh() {
    fail("");
    try {
      setState((await api(base)) as Status);
    } catch (e) {
      fail(message(e));
    }
  }
  useEffect(() => {
    void refresh();
  }, []);
  async function validate() {
    check(true);
    say("");
    fail("");
    try {
      await api(base + "/dograh/validate", {});
      say(
        "Agent identity and workflow passed. No call was made. Verify publishing, routing and callbacks separately.",
      );
    } catch (e) {
      fail(message(e));
    } finally {
      check(false);
    }
  }
  return (
    <div className="integrations">
      <div className="between">
        <h3>Provider credentials</h3>
        <button disabled={editing || checking} onClick={refresh}>
          <RefreshCw />
          Refresh
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      {!state && !error && <p>Checking configuration…</p>}
      {state && (
        <>
          <article className="keyInfo">
            <LockKeyhole />
            <div>
              <h3>
                {state.demo
                  ? "Demo · Read only"
                  : state.editable
                    ? "Owner verification required"
                    : "Managed on the server"}
              </h3>
              <p>
                {state.demo
                  ? "This pilot uses simulated providers. Real keys and external calls are disabled. Use this page in production to add or rotate keys."
                  : state.editable
                    ? "Each update requires a fresh SMS code. Saving keys does not enable calling or switch providers."
                    : "Enable the encrypted provider environment and SMS verification on the production server to edit here."}
              </p>
              <div className="keyModes">
                <span>Voice · {state.voice}</span>
                <span>Analysis · {state.llm}</span>
                <span>Calling · {state.calling ? "Enabled" : "Off"}</span>
              </div>
            </div>
          </article>
          {feedback && <p role="status">{feedback}</p>}
          {state.providers.map((provider) => {
            const id = provider.id,
              expanded = open === id;
            const [title, description] = names[id];
            const ready = Object.values(provider.fields).every(Boolean);
            const count = Object.values(provider.fields).filter(Boolean).length;
            return (
              <article className="keyCard" key={id}>
                <button
                  className="keyToggle"
                  type="button"
                  disabled={editing || checking}
                  aria-expanded={expanded}
                  onClick={() => {
                    setOpen(expanded ? "" : id);
                    say("");
                    fail("");
                  }}
                >
                  {ready ? <ShieldCheck /> : <KeyRound />}
                  <span>
                    <strong>{title}</strong>
                    <small>{description}</small>
                  </span>
                  <span className={ready ? "keyReady" : "keyMissing"}>
                    {state.demo
                      ? "Demo"
                      : ready
                        ? "Set"
                        : count
                          ? "Partial"
                          : "Missing"}
                  </span>
                  <ChevronDown />
                </button>
                {expanded && (
                  <div className="keyBody">
                    <p>{guidelines[id]}</p>
                    {editing ? (
                      <CredentialEditor
                        provider={provider}
                        api={api}
                        cancel={() => setEditing(false)}
                        updated={() => {
                          setEditing(false);
                          say(
                            title +
                              " credentials saved. Verify the new credentials before revoking the previous ones.",
                          );
                          void refresh();
                        }}
                      />
                    ) : (
                      <>
                        {Object.entries(provider.fields).map(
                          ([field, saved]) => (
                            <div key={field} className="keyField">
                              <code>{field}</code>
                              <small>
                                {state.demo
                                  ? "Production only"
                                  : saved
                                    ? "Configured"
                                    : "Missing"}
                              </small>
                            </div>
                          ),
                        )}
                        {provider.updated && (
                          <p>
                            Last panel update ·{" "}
                            {new Date(provider.updated * 1000).toLocaleString()}
                          </p>
                        )}
                        {state.editable && (
                          <div className="flex">
                            <button
                              className="primary"
                              disabled={checking}
                              onClick={() => {
                                setEditing(true);
                                say("");
                                fail("");
                              }}
                            >
                              {count ? "Rotate credentials" : "Add credentials"}
                            </button>
                            {id === "dograh" && ready && (
                              <button disabled={checking} onClick={validate}>
                                {checking ? "Checking…" : "Validate workflow"}
                              </button>
                            )}
                          </div>
                        )}
                      </>
                    )}
                  </div>
                )}
              </article>
            );
          })}
          <small>
            Configured means a value is present. Verify access with the provider
            before use.
          </small>
        </>
      )}
    </div>
  );
}
