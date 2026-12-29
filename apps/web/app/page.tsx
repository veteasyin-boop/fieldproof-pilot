"use client";
import { useState, useEffect, FormEvent } from "react";
import {
  LayoutDashboard,
  CalendarDays,
  Phone,
  Flag,
  Users,
  Package,
  FileChartColumn,
  Bell,
  ChevronDown,
  ChevronRight,
  Download,
  Plus,
  X,
  Search,
  Menu,
  ArrowRight,
  Building2,
  LogOut,
  SlidersHorizontal,
  Headphones,
  Radio,
  Wallet,
  KeyRound,
  CheckCircle2,
  Globe,
} from "lucide-react";
import { Integrations } from "./integrations";
import { QRCodeSVG } from "qrcode.react";
import Papa from "papaparse";
import { Row, Capture, fields, sync } from "./field";
import { Charts, Metrics, fmt, sum, rate, date, label } from "./charts";
const nav = [
  ["Overview", LayoutDashboard],
  ["Meetings", CalendarDays],
  ["Verification calls", Phone],
  ["Review flags", Flag],
  ["Reports", FileChartColumn],
  ["Team", Users],
  ["Products", Package],
  ["Campaigns", Radio],
  ["Usage & billing", Wallet],
] as const;
const roles = ["admin", "manager", "field", "viewer", "qa", "platform"],
  titles = [
    "Company admin",
    "Manager",
    "Field executive",
    "Head office",
    "QA reviewer",
    "Platform admin",
  ];
const initial = {
  meetings: [],
  users: [],
  products: [],
  flags: [],
  tickets: [],
  campaign: {},
};
const short = (name: string) =>
  name
    .split(" ")
    .map((n) => n[0])
    .join("")
    .slice(0, 2);
const day = (n: number) =>
  new Date(Date.now() + 19800000 - n * 86400000).toISOString().slice(0, 10);
async function api(path: string, d?: unknown, method?: string) {
  const res = await fetch("/api/v1/" + path, {
    method: method || (d ? "POST" : "GET"),
    headers: {
      "Content-Type": "application/json",
      "X-Fieldproof": "1",
      Authorization: "Bearer " + (localStorage.token || ""),
    },
    body: d ? JSON.stringify(d) : undefined,
  });
  if (!res.ok) {
    const err = Error(
      (await res.json().catch(() => ({}))).detail || "Request failed",
    );
    if (res.status === 422) err.name = "InvalidDraft";
    throw err;
  }
  return path === "weekly" || path.endsWith("/audio") || path === "exports"
    ? res.blob()
    : res.json();
}
function Choice({
  values,
  name,
  first,
}: {
  values: string[];
  name: string;
  first?: string;
}) {
  return (
    <select name={name}>
      {first && <option value="">{first}</option>}
      {values.map((v) => (
        <option key={v}>{v}</option>
      ))}
    </select>
  );
}
function Tag({ status }: { status: string }) {
  return (
    <span
      className={
        "tag " +
        (status === "Open" || status === "failed"
          ? "red"
          : [
                "Draft",
                "Due",
                "Suspended",
                "Overdue",
                "Submitted",
                "In progress",
                "pending",
                "partial",
              ].includes(status)
            ? "gold"
            : "")
      }
    >
      <i />
      {label(status)}
    </span>
  );
}
function Table({
  heads,
  children,
}: {
  heads: string[];
  children: React.ReactNode;
}) {
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            {heads.map((h) => (
              <th key={h}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}
export default function Page() {
  const [session, sign] = useState<Row>({}),
    [data, set] = useState<Row>(initial),
    [page, go] = useState(0),
    [panel, show] = useState(""),
    [item, pick] = useState<Row>({}),
    [period, periodSet] = useState(30),
    [filters, filter] = useState<Row>({}),
    [query, search] = useState(""),
    [mobile, menu] = useState(false),
    [msg, notify] = useState(""),
    [hi, lang] = useState(false),
    [registration, register] = useState(""),
    [challenge, code] = useState<Row>({}),
    [pageNo, more] = useState(0);
  const [site, configure] = useState<Row>({}),
    [tab, selectTab] = useState(0);
  const demo = site.demo;
  const role = session.user?.role,
    admin = role === "admin",
    field = role === "field",
    canExport = admin || role === "viewer",
    qa = role === "qa";
  const days = Array.from({ length: period }, (_, i) => day(period - i - 1));
  const subtree = new Set([filters.manager]);
  if (filters.manager) {
    let size = 0;
    while (size !== subtree.size) {
      size = subtree.size;
      for (const user of data.users)
        if (subtree.has(user.manager)) subtree.add(user.id);
    }
  }
  const rows: Row[] = data.meetings.filter(
    (m: Row) =>
      (period === 3650 || days.includes(m.date.slice(0, 10))) &&
      Object.entries(filters).every(
        ([k, v]) => !v || (k === "manager" ? subtree.has(m.owner) : m[k] === v),
      ) &&
      [m.village, m.district, m.product, m.executive]
        .join(" ")
        .toLowerCase()
        .includes(query.toLowerCase()),
  );
  useEffect(() => {
    if (!role || role === "platform") return;
    const timer = setInterval(() => {
      if (document.visibilityState === "visible" && navigator.onLine) refresh();
    }, 60000);
    return () => clearInterval(timer);
  }, [role]);
  const flags: Row[] = data.flags.filter((f: Row) =>
      rows.some((m) => m.id === f.meeting),
    ),
    open = flags.filter((f) => f.status === "Open"),
    calls: Row[] = rows.flatMap((m) =>
      (m.calls || []).map((x: Row) => ({ ...x, m })),
    );
  const name = (i: string) =>
    data.meetings.find((m: Row) => m.id === i)?.village;
  function toast(s: string) {
    notify(s);
    setTimeout(() => notify(""), 4500);
  }
  function move(n: number) {
    go(n);
    search("");
    more(0);
    menu(false);
    show("");
    window.scrollTo(0, 0);
  }
  async function refresh() {
    const owner = localStorage.owner;
    const r = await api("dashboard");
    if (owner !== localStorage.owner) return;
    set(r);
    localStorage.setItem(
      "products:" + localStorage.owner,
      JSON.stringify(r.products),
    );
  }
  async function flush(d?: Row) {
    const owner = localStorage.owner;
    const left = await sync(
      "drafts:" + localStorage.owner,
      (x) => {
        if (localStorage.owner !== owner) throw Error("Account changed");
        return api("meetings", x);
      },
      d,
    );
    if (d) {
      periodSet(3650);
      filter({});
      show("");
      toast(
        left ? "Saved offline · will sync on reconnect" : "Meeting draft saved",
      );
      move(1);
    }
    if (navigator.onLine) await refresh();
  }
  async function start(s: Row) {
    localStorage.removeItem("signedOut");
    localStorage.token = s.token || "";
    localStorage.owner = (s.tenant_id || s.token.split(".")[0]) + s.user.id;
    localStorage.session = JSON.stringify(s);
    sign(s);
    set(initial);
    filter({});
    periodSet(30);
    code({});
    move(
      s.user.role === "field"
        ? 1
        : s.user.role === "qa"
          ? 3
          : s.user.role === "platform"
            ? 9
            : 0,
    );
    if (s.user.role === "platform") {
      selectTab(0);
      return;
    }
    if (!navigator.onLine) {
      set({
        ...initial,
        products: JSON.parse(
          localStorage["products:" + localStorage.owner] || "[]",
        ),
      });
      show("New meeting");
      return;
    }
    await flush();
  }
  useEffect(() => {
    const error = (e: PromiseRejectionEvent) => {
      e.preventDefault();
      toast(e.reason.message || "Unable to connect");
    };
    const online = () => {
      if (localStorage.session && !location.search) flush();
    };
    window.addEventListener("unhandledrejection", error);
    window.addEventListener("online", online);
    if ("serviceWorker" in navigator && process.env.NODE_ENV === "production")
      navigator.serviceWorker.register("/sw.js");
    const settings = api("site")
      .then((result) => {
        configure(result);
        return result;
      })
      .catch(() => null);
    const link = new URLSearchParams(location.search).get("register");
    if (link) register(link);
    else if (localStorage.session)
      start(JSON.parse(localStorage.session)).catch((err) => {
        sign({});
        toast(err.message);
      });
    else if (!localStorage.signedOut)
      settings.then((r) => {
        if (r?.demo) api("demo/admin", {}).then(start);
      });
    return () => {
      window.removeEventListener("unhandledrejection", error);
      window.removeEventListener("online", online);
    };
  }, []);
  async function save(path: string, d: Row, method?: string) {
    await api(path, d, method);
    show("");
    toast("Changes saved");
    await refresh();
  }
  async function inspect(m: Row) {
    pick({ ...m, ...(await api("meetings/" + m.id)) });
    show("Meeting details");
  }
  async function listen(x: Row) {
    pick({ ...x, ...(await api("calls/" + x.id)) });
    show("Call details");
  }
  function form(fn: (d: Row) => unknown) {
    return (e: FormEvent<HTMLFormElement>) => {
      e.preventDefault();
      fn(fields(e.currentTarget));
    };
  }
  async function download(format: string) {
    const b = await api("exports", { format, ids: rows.map((m) => m.id) }),
      a = document.createElement("a");
    a.href = URL.createObjectURL(b);
    a.download = "Fieldproof-" + day(0) + "." + format;
    a.click();
    URL.revokeObjectURL(a.href);
    show("");
  }
  const person = (
    <>
      <input name="name" required placeholder={hi ? "नाम" : "Full name"} />
      <input
        required
        name="phone"
        placeholder={hi ? "मोबाइल" : "10-digit mobile"}
        pattern="[6-9][0-9]{9}"
      />
    </>
  );
  const flash = msg && <div className="toast">{msg}</div>;
  if (registration)
    return (
      <article className="center">
        {flash}
        <h2>Meeting registration · पंजीकरण</h2>
        <form
          onSubmit={form(async (d) => {
            await api("register/" + registration, d);
            register("done");
          })}
        >
          {registration === "done" ? (
            <p>Registered · धन्यवाद</p>
          ) : (
            <>
              {person}
              <p>
                For meeting verification only. Registration does not authorize
                calls. · केवल मीटिंग सत्यापन के लिए।
              </p>
              <button className="primary">Register</button>
            </>
          )}
        </form>
      </article>
    );
  if (!role)
    return (
      <div className="center">
        <h2>Fieldproof</h2>
        {flash}
        <Notice content={site.content} />
        {demo && (
          <button onClick={async () => start(await api("demo/admin", {}))}>
            Open demo
          </button>
        )}
        <form
          onSubmit={form(async (d) => {
            if (!challenge.challenge)
              code({ ...d, ...(await api("auth/otp/request", d)) });
            else {
              await start(await api("auth/otp/verify", { ...challenge, ...d }));
              code({});
            }
          })}
        >
          {challenge.challenge ? (
            <input
              name="code"
              placeholder={
                demo
                  ? "Mock OTP " + challenge.mockCode
                  : "Enter verification code"
              }
            />
          ) : (
            <>
              <input
                name="tenant"
                required
                placeholder="Company code"
                defaultValue={demo ? "greenfield" : ""}
              />
              <input name="phone" placeholder="Mobile" />
            </>
          )}
          <button>Sign in with OTP</button>
        </form>
      </div>
    );
  const create = () => show("New meeting");
  const exportButton = canExport && (
    <button className="primary" onClick={() => show("Export report")}>
      <Download />
      Export
    </button>
  );
  const table = (
    <Table
      heads={[
        "Meeting location",
        "Field executive",
        "Product",
        "Attendees",
        "Reach rate",
        "Score",
        "Status",
        "",
      ]}
    >
      {rows
        .slice(page ? 20 * pageNo : 0, page ? 20 * pageNo + 20 : 5)
        .map((m) => (
          <tr key={m.id} onClick={() => inspect(m)}>
            <td>
              <b>
                {m.village}, {m.district}
              </b>
              <small>
                {date(m.date)}, {m.date.slice(0, 4)}
              </small>
            </td>
            <td>
              <span className="initial">{short(m.executive)}</span>
              {m.executive}
            </td>
            <td>{m.product}</td>
            <td>{m.attendees}</td>
            <td>{rate(m.reached, m.attempted)}</td>
            <td>
              <b className="score">{m.score ?? "Insufficient data"}</b>
              <small>n = {m.sample}</small>
            </td>
            <td>
              <Tag status={m.status === "Closed" ? "Completed" : m.status} />
            </td>
            <td>
              <ChevronRight />
            </td>
          </tr>
        ))}
    </Table>
  );
  const c = data.campaign;
  return (
    <>
      <div className={mobile ? "shade" : ""} onClick={() => menu(false)} />
      <aside className={mobile ? "visible" : ""}>
        <div className="brand">
          <svg width="36" height="36" viewBox="0 0 40 40" fill="none">
            <path d="M4 9Q20 9 20 26Q4 26 4 9" fill="#94dd86" />
            <path d="M21 22Q19 4 37 4Q37 21 21 22" fill="#d3f58c" />
            <path
              d="M7 26L17 35L35 16"
              stroke="#bcf38b"
              strokeWidth="4"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
          Fieldproof
        </div>
        <button className="workspace" onClick={() => show("Account")}>
          <Building2 />
          {session.company}
          <ChevronDown />
        </button>
        {role === "platform" && (
          <>
            <h6>Administration</h6>
            {sections.map(([n, Icon], i) => (
              <button
                key={n}
                className={tab === i ? "active" : ""}
                onClick={() => {
                  selectTab(i);
                  menu(false);
                }}
              >
                <Icon />
                {n}
              </button>
            ))}
          </>
        )}
        {nav.map(([n, Icon], i) =>
          admin ||
          (field && i === 1) ||
          (qa && i === 3) ||
          (role === "manager" && i < 4) ||
          (role === "viewer" && i < 5) ? (
            <div key={n}>
              {(i === (field ? 1 : qa ? 3 : 0) || i === 5) && (
                <h6>{i === 5 ? "Management" : "Workspace"}</h6>
              )}
              <button
                className={page === i ? "active" : ""}
                onClick={() => move(i)}
              >
                <Icon />
                {hi && i === 1 ? "मीटिंग" : n}
                {i === 3 && open.length > 0 && <em>{open.length}</em>}
              </button>
            </div>
          ) : null,
        )}
        <div className="space" />
        <svg className="hills" viewBox="0 0 240 120" preserveAspectRatio="none">
          {Array.from({ length: 19 }, (_, i) => (
            <path
              key={i}
              d={
                "M-20 " +
                (30 + i * 6) +
                " Q65 " +
                (0 + i * 7) +
                " 145 " +
                (90 + i * 2) +
                " T280 55 M-10 " +
                (130 + i * 5) +
                " Q105 " +
                (18 + i * 6) +
                " 260 " +
                (25 + i * 6)
              }
              stroke="currentColor"
              fill="none"
            />
          ))}
        </svg>
        <button className="account" onClick={() => show("Account")}>
          <span className="avatar">{short(session.user.name)}</span>
          <span>
            {session.user.name}
            <small>{titles[roles.indexOf(role)]}</small>
          </span>
          <ChevronDown />
        </button>
      </aside>
      <main>
        <header>
          <button className="mobile" onClick={() => menu(true)}>
            <Menu />
          </button>
          <span className="crumb">
            Workspace <ChevronRight /> <b>{nav[page]?.[0] || "Platform"}</b>
          </span>
          <div className="space" />
          {field && (
            <button onClick={() => lang(!hi)}>
              <Globe />
              {hi ? "English" : "हिंदी"}
            </button>
          )}
          <span className="live">
            <i />
            {demo ? "Demo data" : "Live workspace"}
          </span>
          <button
            className="bell"
            aria-label="Notifications"
            onClick={() => show("Notifications")}
          >
            <Bell />
            {open.length > 0 && <i />}
          </button>
          <button className="avatar" onClick={() => show("Account")}>
            {short(session.user.name)}
          </button>
        </header>
        <div className="content">
          {page === 0 && <Notice content={site.content} />}
          <div className="between heading">
            <div>
              <h1>
                {page === 0
                  ? "Verification overview"
                  : hi && field
                    ? "मीटिंग"
                    : nav[page]?.[0] || sections[tab][0]}
              </h1>
              {!page && (
                <p>Track farmer meetings and verification performance.</p>
              )}
            </div>
            <div className="flex actions">
              {page < 5 && (
                <>
                  <label className="select">
                    <CalendarDays />
                    <select
                      value={period}
                      onChange={(e) => {
                        periodSet(+e.target.value);
                        more(0);
                      }}
                    >
                      {[7, 14, 30, 90, 3650].map((n) => (
                        <option key={n} value={n}>
                          {n === 3650 ? "All records" : "Last " + n + " days"}
                        </option>
                      ))}
                    </select>
                    <ChevronDown />
                  </label>
                  <button onClick={() => show("Filters")}>
                    <SlidersHorizontal />
                    Filters{Object.values(filters).filter(Boolean).length || ""}
                  </button>
                </>
              )}
              {page === 1 && admin && (
                <button onClick={() => show("Historical import")}>
                  Import
                </button>
              )}
              {page === 1 && (field || admin) ? (
                <button className="primary" onClick={create}>
                  <Plus />
                  {hi ? "नई मीटिंग" : "New meeting"}
                </button>
              ) : page === 5 || page === 6 ? (
                <button
                  className="primary"
                  onClick={() => show(page === 5 ? "Add user" : "Add product")}
                >
                  <Plus />
                  Add {page === 5 ? "user" : "product"}
                </button>
              ) : (
                page < 5 && exportButton
              )}
            </div>
          </div>
          {(page === 0 || page === 4) && (
            <>
              <Metrics rows={rows} days={days} />
              <Charts
                rows={rows}
                days={
                  period === 3650
                    ? [
                        ...new Set<string>(
                          rows.map((m) => m.date.slice(0, 10)),
                        ),
                      ].sort()
                    : days
                }
              />
            </>
          )}
          {(page === 0 || page === 1) && (
            <article className="list">
              <div className="between">
                <h3>{page ? "All meetings" : "Recent meetings"}</h3>
                {page ? (
                  <label className="search">
                    <Search />
                    <input
                      placeholder="Search meetings"
                      value={query}
                      onChange={(e) => {
                        search(e.target.value);
                        more(0);
                      }}
                    />
                  </label>
                ) : (
                  <button className="link" onClick={() => move(1)}>
                    View all <ArrowRight />
                  </button>
                )}
              </div>
              {table}
            </article>
          )}
          {page === 2 && (
            <article className="list">
              <Table
                heads={[
                  "Meeting",
                  "Executive",
                  "Outcome",
                  "Duration",
                  "Score",
                  "Sample · reach",
                  "",
                ]}
              >
                {calls.slice(pageNo * 20, pageNo * 20 + 20).map((x) => (
                  <tr key={x.id} onClick={() => listen(x)}>
                    <td>
                      {x.m.village}
                      <small>{date(x.m.date)}</small>
                    </td>
                    <td>{x.m.executive}</td>
                    <td>
                      <Tag status={x.outcome} />
                    </td>
                    <td>{x.duration}s</td>
                    <td>{x.score ?? "—"}</td>
                    <td>
                      {x.m.sample} · {rate(x.m.reached, x.m.attempted)}
                    </td>
                    <td>
                      <Headphones />
                    </td>
                  </tr>
                ))}
              </Table>
            </article>
          )}
          {(page === 1 || page === 2) && (
            <div className="flex pager">
              <button disabled={!pageNo} onClick={() => more(pageNo - 1)}>
                Previous
              </button>
              Page {pageNo + 1}
              <button
                disabled={
                  (page === 1 ? rows : calls).length <= 20 * (pageNo + 1)
                }
                onClick={() => more(pageNo + 1)}
              >
                Next
              </button>
            </div>
          )}
          {page === 3 && (
            <article className="list">
              <Table
                heads={["Flag", "Village", "Evidence", "Status", "Review"]}
              >
                {[...open, ...flags.filter((f) => f.status !== "Open")].map(
                  (f) => (
                    <tr
                      key={f.id}
                      onClick={() => {
                        pick(f);
                        show("Review flag");
                      }}
                    >
                      <td>{f.kind}</td>
                      <td>{name(f.meeting)}</td>
                      <td>{f.evidence}</td>
                      <td>
                        <Tag status={f.status} />
                      </td>
                      <td>{f.note || "Review →"}</td>
                    </tr>
                  ),
                )}
              </Table>
            </article>
          )}
          {page === 4 && (
            <article>
              <h3>Verification summary</h3>
              <p>
                {sum(rows, "confirmed")} confirmed attendance · {open.length}{" "}
                open flags ·{" "}
                {
                  data.tickets.filter((t: Row) =>
                    rows.some((m) => m.id === t.meeting),
                  ).length
                }{" "}
                complaints
              </p>
              <button
                onClick={async () => {
                  const a = document.createElement("a");
                  a.href = URL.createObjectURL(await api("weekly"));
                  a.download = "weekly.pdf";
                  a.click();
                }}
              >
                Last 7 days PDF
              </button>
              {table}
            </article>
          )}
          {page === 5 && (
            <article>
              <h3>Team directory</h3>
              <p>
                Import CSV with name, phone, role, email and optional manager ID
              </p>
              <input
                type="file"
                accept=".csv"
                onChange={async (e) => {
                  const f = e.target.files?.[0];
                  if (f)
                    save(
                      "users/import",
                      Papa.parse(await f.text(), {
                        header: true,
                        skipEmptyLines: true,
                      }).data,
                    );
                }}
              />
              <Table heads={["Name", "Mobile", "Role", "Manager", "Status"]}>
                {data.users.map((v: Row) => (
                  <tr
                    key={v.id}
                    onClick={() => {
                      pick(v);
                      show("Edit user");
                    }}
                  >
                    <td>{v.name}</td>
                    <td>{v.mobile}</td>
                    <td>{v.role}</td>
                    <td>
                      {data.users.find((x: Row) => x.id === v.manager)?.name ||
                        "—"}
                    </td>
                    <td>{v.active ? "Active" : "Disabled"}</td>
                  </tr>
                ))}
              </Table>
            </article>
          )}
          {page === 6 && (
            <article>
              <Table heads={["Product", "Key messages", "Version"]}>
                {data.products.map((v: Row) => (
                  <tr
                    key={v.id}
                    onClick={() => {
                      pick(v);
                      show("Edit product");
                    }}
                  >
                    <td>{v.name}</td>
                    <td>{v.messages.join(" · ")}</td>
                    <td>{v.version}</td>
                  </tr>
                ))}
              </Table>
            </article>
          )}
          {page === 7 && (
            <article className="settings" key={c.id}>
              <h3>Verification settings</h3>
              <form
                onSubmit={form(
                  ({ attended, recall, understanding, intent, ...d }) =>
                    save("campaigns", {
                      ...d,
                      rubric: { attended, recall, understanding, intent },
                    }),
                )}
              >
                <label>
                  Campaign name
                  <input name="name" defaultValue={c.name} />
                </label>
                <label>
                  Sampling
                  <select name="mode" defaultValue={c.mode}>
                    {["Fixed", "Percentage", "All"].map((n) => (
                      <option key={n}>{n}</option>
                    ))}
                  </select>
                </label>
                <div className="pair">
                  {["value", "days", "start", "end", "budget"].map((n, i) => (
                    <label key={n}>
                      {
                        [
                          "Sample value",
                          "Cooldown days",
                          "Start hour IST",
                          "End hour IST",
                          "Daily budget ₹",
                        ][i]
                      }
                      <input
                        type="number"
                        min="0"
                        name={n}
                        defaultValue={c[n]}
                      />
                    </label>
                  ))}
                </div>
                <h3>Hindi questions</h3>
                <label>
                  Recall, understanding and intent
                  <textarea
                    name="questions"
                    required
                    defaultValue={(
                      c.questions || [
                        "किस उत्पाद के बारे में बताया गया था?",
                        "उसका उपयोग क्या है?",
                        "क्या आप इसे इस्तेमाल करेंगे?",
                      ]
                    ).join("\n")}
                  />
                </label>
                <label>
                  QA confidence threshold
                  <input
                    name="threshold"
                    type="number"
                    min="0"
                    max="1"
                    step="0.01"
                    defaultValue={c.threshold ?? 0.7}
                  />
                </label>
                <h3>Score weights</h3>
                <div className="pair">
                  {Object.entries(
                    c.rubric || {
                      attended: 25,
                      recall: 25,
                      understanding: 30,
                      intent: 20,
                    },
                  ).map(([n, v]) => (
                    <label key={n}>
                      {n}
                      <input
                        type="number"
                        name={n}
                        min="0"
                        defaultValue={Number(v)}
                      />
                    </label>
                  ))}
                </div>
                <button className="primary">Save settings</button>
                <button
                  type="button"
                  onClick={() =>
                    save(
                      "campaigns/" +
                        c.id +
                        "/" +
                        (c.active ? "pause" : "start"),
                      {},
                    )
                  }
                >
                  {c.active ? "Pause" : "Start"} campaign
                </button>
              </form>
            </article>
          )}
          {page === 8 && <Billing demo={demo} />}
          {page === 9 &&
            (tab === 5 ? (
              <Integrations api={api} />
            ) : (
              <Platform tab={tab} done={() => api("site").then(configure)} />
            ))}
          {page < 5 && !rows.length && <p>No meetings in this selection.</p>}
        </div>
      </main>
      {panel && (
        <div className="overlay" onClick={() => show("")}>
          <article className="modal" onClick={(e) => e.stopPropagation()}>
            <div className="between">
              <h2>{panel}</h2>
              <button aria-label="Close" onClick={() => show("")}>
                <X />
              </button>
            </div>
            {panel === "Account" && (
              <>
                {demo && (
                  <>
                    <p>Switch demo role</p>
                    {roles.map((r, i) => (
                      <button
                        className="wide"
                        key={r}
                        onClick={async () => start(await api("demo/" + r, {}))}
                      >
                        {titles[i]}
                        {r === role && <CheckCircle2 />}
                      </button>
                    ))}
                  </>
                )}
                <button
                  onClick={async () => {
                    await api("auth/logout", {});
                    localStorage.signedOut = "yes";
                    localStorage.removeItem("token");
                    localStorage.removeItem("session");
                    sign({});
                    show("");
                  }}
                >
                  <LogOut />
                  Sign out
                </button>
              </>
            )}
            {panel === "Notifications" && (
              <>
                <p>{open.length} open verification flags</p>
                {!field && (
                  <button onClick={() => move(3)}>Review flags</button>
                )}
                {data.tickets.map((t: Row) => (
                  <p key={t.id}>
                    {name(t.meeting)} · {t.text} · {t.status}{" "}
                    {t.status === "Open" && (admin || role === "manager") && (
                      <button
                        onClick={() => save("tickets/" + t.id + "/close", {})}
                      >
                        Close ticket
                      </button>
                    )}
                  </p>
                ))}
              </>
            )}
            {panel === "Filters" && (
              <form
                onSubmit={form((d) => {
                  filter(d);
                  more(0);
                  show("");
                })}
              >
                {!field && (
                  <label>
                    Manager subtree
                    <select name="manager" defaultValue={filters.manager}>
                      <option value="">All</option>
                      {data.users
                        .filter((v: Row) => v.role === "manager")
                        .map((v: Row) => (
                          <option key={v.id} value={v.id}>
                            {v.name}
                          </option>
                        ))}
                    </select>
                  </label>
                )}
                {[
                  "executive",
                  "district",
                  "state",
                  "product",
                  "campaign",
                  "status",
                ].map((k) => (
                  <label key={k}>
                    {k}
                    <select name={k} defaultValue={filters[k]}>
                      <option value="">All</option>
                      {Array.from(
                        new Set<string>(data.meetings.map((m: Row) => m[k])),
                      ).map((v) => (
                        <option key={v}>{v}</option>
                      ))}
                    </select>
                  </label>
                ))}
                <button className="primary">Apply filters</button>
                <button
                  type="button"
                  onClick={() => {
                    filter({});
                    more(0);
                    show("");
                  }}
                >
                  Clear all
                </button>
              </form>
            )}
            {panel === "Export report" && (
              <>
                <p>{rows.length} meetings · Contact details excluded</p>
                <div className="flex">
                  {["csv", "xlsx"].map((f) => (
                    <button key={f} onClick={() => download(f)}>
                      <Download />
                      {f.toUpperCase()}
                    </button>
                  ))}
                </div>
              </>
            )}
            {panel === "Historical import" && <History refresh={refresh} />}
            {panel === "New meeting" && (
              <Capture hi={hi} products={data.products} save={flush} />
            )}
            {panel === "Meeting details" && (
              <>
                <h3>
                  {item.village}, {item.district}
                </h3>
                <p>
                  {item.executive} · {item.product} · {date(item.date)}
                </p>
                {item.additional_products?.length > 0 && (
                  <p>{item.additional_products.join(", ")}</p>
                )}
                <Tag status={item.status} />
                <p>
                  Score {item.score ?? "Insufficient data"} · n = {item.sample}{" "}
                  · Reach {rate(item.reached, item.attempted)}
                </p>
                {item.photos.map((p: Row) => (
                  <img key={p.id} width="100%" alt="Meeting" src={p.url} />
                ))}
                {(field || admin) && item.status === "Draft" && (
                  <>
                    <form
                      onSubmit={form(async (d) => {
                        await api("meetings/" + item.id + "/attendees", d);
                        await inspect(item);
                        await refresh();
                      })}
                    >
                      {person}
                      <button>{hi ? "जोड़ें" : "Add attendee"}</button>
                    </form>
                    <details>
                      <summary>Self-registration QR</summary>
                      <QRCodeSVG
                        value={
                          location.origin +
                          "/?register=" +
                          session.tenant_id +
                          "/" +
                          item.link
                        }
                      />
                    </details>
                    <button
                      className="primary"
                      onClick={() =>
                        save("meetings/" + item.id + "/submit", {})
                      }
                    >
                      {hi ? "जमा करें" : "Submit & lock"}
                    </button>
                  </>
                )}
                {!!item.calls?.length && (
                  <details>
                    <summary>Verification calls ({item.calls.length})</summary>
                    {item.calls.map((x: Row) => (
                      <button
                        className="wide"
                        key={x.id}
                        onClick={() => listen(x)}
                      >
                        {label(x.outcome)} · {x.score ?? "—"} <ChevronRight />
                      </button>
                    ))}
                  </details>
                )}
                <h3>Attendees ({item.attendees.length})</h3>
                {item.attendees.map((v: Row) => (
                  <div key={v.id} className="between row">
                    <span>
                      {v.name}
                      <small>{v.mobile}</small>
                    </span>
                    {(field || admin) && v.consent === "pending" ? (
                      <button
                        onClick={async () => {
                          code({
                            ...(await api(
                              "attendees/" + v.id + "/consent/request",
                              {},
                            )),
                            id: v.id,
                          });
                          show("Consent");
                        }}
                      >
                        OTP consent
                      </button>
                    ) : (
                      <Tag status={v.consent} />
                    )}
                    {(field || admin) && v.consent === "verified" && (
                      <button
                        onClick={() => {
                          if (
                            confirm("Block all future calls to this attendee?")
                          )
                            save("attendees/" + v.id + "/consent/withdraw", {});
                        }}
                      >
                        Withdraw
                      </button>
                    )}
                  </div>
                ))}
              </>
            )}
            {panel === "Consent" && (
              <form
                onSubmit={form(async (d) => {
                  await api("attendees/" + challenge.id + "/consent/verify", {
                    ...d,
                    challenge: challenge.challenge,
                  });
                  code({});
                  await inspect(item);
                })}
              >
                <p>
                  I agree to a recorded automated call to verify this meeting. I
                  can withdraw at any time.
                </p>
                <p>
                  मैं मीटिंग की पुष्टि के लिए रिकॉर्ड की गई स्वचालित कॉल से सहमत हूँ। मैं कभी
                  भी सहमति वापस ले सकता हूँ।
                </p>
                {demo
                  ? "Mock OTP " + challenge.mockCode
                  : "Enter the SMS verification code"}
                <input required name="code" />
                <button className="primary">Verify consent</button>
              </form>
            )}
            {panel === "Review flag" && (
              <>
                <h3>{item.kind}</h3>
                <p>
                  {name(item.meeting)} · {item.evidence}
                </p>
                {item.call && (
                  <button onClick={() => listen({ id: item.call })}>
                    View call
                  </button>
                )}
                {role !== "viewer" && (
                  <form
                    onSubmit={form((d) =>
                      save("flags/" + item.id + "/resolve", d),
                    )}
                  >
                    <Choice name="status" values={["Confirmed", "Dismissed"]} />
                    <textarea required name="note" placeholder="Review note" />
                    <button className="primary">Resolve</button>
                  </form>
                )}
              </>
            )}
            {panel === "Call details" && (
              <>
                <Tag status={item.outcome} />
                <p>
                  {item.duration} seconds ·{" "}
                  {demo ? "synthetic call" : "verification call"}
                </p>
                {item.mode === "dograh" && <DograhDetails item={item} />}
                {item.mode === "conversation" && (
                  <p>
                    Live conversation · {item.interruptions || 0} interruptions
                  </p>
                )}
                {item.answers && (
                  <>
                    {item.mode !== "dograh" && <Playback id={item.id} />}
                    <h3>Score {item.score} / 100</h3>
                    {rows
                      .filter((m) => m.id === item.meeting)
                      .map((m) => (
                        <p key={m.id}>
                          {m.village} · n = {m.sample} · Reach{" "}
                          {rate(m.reached, m.attempted)}
                        </p>
                      ))}
                    <p>Confidence {rate(item.answers.confidence, 1)}</p>
                    {Object.keys(item.rubric).map((k) => (
                      <div key={k} className="between row">
                        {label(k)} ({item.rubric[k]} pts)
                        <b>{String(item.answers[k])}</b>
                      </div>
                    ))}
                    {item.transcript && <h3>Transcript</h3>}
                    {item.transcript?.map((t: string, i: number) => (
                      <p key={i}>
                        <b>{i % 2 ? "Farmer" : "AI"} </b>
                        {t}
                      </p>
                    ))}
                    {item.reason && <p>{item.reason}</p>}
                    {(admin || qa) && (
                      <form
                        onSubmit={form((d) =>
                          save("calls/" + item.id + "/override", d),
                        )}
                      >
                        <input
                          type="number"
                          required
                          name="score"
                          min="0"
                          max="100"
                          placeholder="New score"
                        />
                        <textarea
                          name="note"
                          required
                          placeholder="Reason for override"
                        />
                        <button>Override score</button>
                      </form>
                    )}
                  </>
                )}
              </>
            )}
            {panel.endsWith("product") && (
              <form
                onSubmit={form((d) =>
                  save(
                    panel === "Add product"
                      ? "products"
                      : "products/" + item.id + "/key-messages",
                    { ...d, messages: d.messages.split("\n") },
                    panel === "Add product" ? "POST" : "PUT",
                  ),
                )}
              >
                {panel === "Add product" && (
                  <input required name="name" placeholder="Product name" />
                )}
                <textarea
                  name="messages"
                  defaultValue={
                    panel === "Edit product" ? item.messages.join("\n") : ""
                  }
                  required
                  placeholder="One key message per line"
                />
                <button className="primary">Save product</button>
              </form>
            )}
            {panel.endsWith("user") && (
              <form
                onSubmit={form((d) =>
                  save(
                    panel === "Add user" ? "users" : "users/" + item.id,
                    { ...d, active: d.active === "on" },
                    panel === "Add user" ? "POST" : "PATCH",
                  ),
                )}
              >
                {panel === "Add user" ? person : <b>{item.name}</b>}
                <label>
                  Role
                  <select
                    name="role"
                    defaultValue={panel === "Add user" ? "field" : item.role}
                  >
                    {roles.slice(0, -1).map((r) => (
                      <option key={r}>{r}</option>
                    ))}
                  </select>
                </label>
                <label>
                  Reports to
                  <select
                    name="manager"
                    defaultValue={panel === "Add user" ? "" : item.manager}
                  >
                    <option value="">None</option>
                    {data.users
                      .filter((v: Row) => ["admin", "manager"].includes(v.role))
                      .map((v: Row) => (
                        <option value={v.id} key={v.id}>
                          {v.name}
                        </option>
                      ))}
                  </select>
                </label>
                <label>
                  <input
                    type="checkbox"
                    name="active"
                    defaultChecked={panel === "Add user" || item.active}
                  />{" "}
                  Active
                </label>
                <button className="primary">Save user</button>
              </form>
            )}
          </article>
        </div>
      )}
      {flash}
    </>
  );
}

function Playback({ id }: { id: string }) {
  const [url, set] = useState("");
  useEffect(
    () => () => {
      if (url) URL.revokeObjectURL(url);
    },
    [url],
  );
  return url ? (
    <audio controls autoPlay src={url} />
  ) : (
    <button
      onClick={async () =>
        set(URL.createObjectURL(await api("calls/" + id + "/audio")))
      }
    >
      <Headphones />
      Play call audio
    </button>
  );
}
function History({ refresh }: { refresh: () => Promise<void> }) {
  const [rows, set] = useState<string[][]>([]),
    [report, result] = useState<Row>({});
  return (
    <>
      <p>
        CSV or XLSX · One attendee per row. Use ISO dates and existing product
        names. Historical meetings are saved as drafts.
      </p>
      <input
        type="file"
        accept=".csv,.xlsx"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (!f) return;
          let r = new FileReader();
          r.onload = async () => {
            set(
              await api("imports/preview", {
                xlsx: f.name.endsWith(".xlsx"),
                content: r.result,
              }),
            );
            result({});
          };
          r.readAsDataURL(f);
        }}
      />
      {!!rows.length && (
        <>
          <p>{rows.length - 1} rows · Preview</p>
          <Table heads={rows[0]}>
            {rows.slice(1, 4).map((r, i) => (
              <tr key={i}>
                {r.map((s, j) => (
                  <td key={j}>{s.replace(/\d(?=\d{4})/g, "•")}</td>
                ))}
              </tr>
            ))}
          </Table>
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              const { basis, ...map } = fields(e.currentTarget);
              result(
                await api("imports/meetings", {
                  basis,
                  rows: rows
                    .slice(1)
                    .map((r) =>
                      Object.fromEntries(
                        Object.entries(map).map(([k, i]) => [k, r[i]]),
                      ),
                    ),
                }),
              );
              await refresh();
            }}
          >
            <div className="pair">
              {["date", "district", "village", "product", "name", "phone"].map(
                (k) => (
                  <label key={k}>
                    {k}
                    <select
                      name={k}
                      defaultValue={rows[0].findIndex(
                        (h) => h.toLowerCase() === k,
                      )}
                      required
                    >
                      <option value="">Map field</option>
                      {rows[0].map((h, i) => (
                        <option key={i} value={i}>
                          {h}
                        </option>
                      ))}
                    </select>
                  </label>
                ),
              )}
            </div>
            <textarea
              placeholder="Declared consent basis · leave blank to require OTP"
              name="basis"
            />
            <button className="primary">Import drafts</button>
          </form>
        </>
      )}
      {report.errors && (
        <>
          <b>{report.saved} rows accepted</b>
          {report.errors.map((r: Row) => (
            <p key={r.row}>
              Row {r.row} · {r.error}
            </p>
          ))}
        </>
      )}
    </>
  );
}
const sections = [
  ["Tenants", Building2],
  ["Plan catalog", Package],
  ["Payments", Wallet],
  ["Content", FileChartColumn],
  ["Activity log", CalendarDays],
  ["API keys", KeyRound],
] as const;
const rupees = (n: number) =>
  new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  }).format(n);
function Notice({ content: c }: { content?: Row }) {
  return c?.headline ? (
    <article className="notice">
      <h3>{c.headline}</h3>
      <p>{c.body}</p>
      <small>{c.support}</small>
    </article>
  ) : null;
}
function Meter({
  label,
  used,
  total,
}: {
  label: string;
  used: number;
  total: number;
}) {
  return (
    <article>
      <div className="between">
        <b>{label}</b>
        <small>{rate(used, total)}</small>
      </div>
      <h2>
        {fmt(used)} <span>of {fmt(total)}</span>
      </h2>
      <progress value={used} max={total} />
      <small>{fmt(Math.max(0, total - used))} remaining</small>
    </article>
  );
}
function Invoices({
  list,
  pay,
  demo,
}: {
  list: Row[];
  pay?: (i: Row) => Promise<void>;
  demo?: boolean;
}) {
  const [open, set] = useState("");
  return (
    <article className="list">
      <div className="between">
        <h3>Invoices & payments</h3>
        <small>INR · including GST</small>
      </div>
      <Table heads={["Company", "Cycle", "Amount", "Due date", "Status", ""]}>
        {list.map((i) => (
          <tr key={i.id} onClick={() => set(open === i.id ? "" : i.id)}>
            <td>{i.company}</td>
            <td>{i.month}</td>
            <td>{rupees(i.amount / 100)}</td>
            <td>{new Date(i.due * 1000).toLocaleDateString("en-IN")}</td>
            <td>
              <Tag status={i.status} />
            </td>
            <td>
              {pay && i.status === "Due" ? (
                <button
                  className="primary"
                  onClick={(e) => {
                    e.stopPropagation();
                    pay(i);
                  }}
                >
                  {demo ? "Simulate payment" : "Pay with Razorpay"}
                </button>
              ) : (
                <button>Details</button>
              )}
            </td>
          </tr>
        ))}
      </Table>
      {!list.length && <p className="padded">No invoices issued yet.</p>}
      {list
        .filter((i) => i.id === open)
        .map((i) => (
          <div key={i.id} className="padded">
            <h3>
              {i.company} · {i.plan}
            </h3>
            <p>Reference {i.id}</p>
            <p>
              Subscription {rupees(i.monthly)} · Setup {rupees(i.setup)} · Usage
              for {i.period} {rupees(i.usage)} · GST {rupees(i.tax / 100)}
            </p>
            {i.paid && (
              <p>
                {i.simulated ? "Simulated payment" : "Payment received"} ·{" "}
                {new Date(i.paid * 1000).toLocaleString("en-IN")} {i.link}
              </p>
            )}
            <button onClick={() => window.print()}>Print statement</button>
          </div>
        ))}
    </article>
  );
}
function Billing({ demo }: { demo: boolean }) {
  const [account, set] = useState<Row>();
  const refresh = () => api("commerce").then(set);
  useEffect(() => {
    refresh();
    const id = setInterval(refresh, 30000);
    return () => clearInterval(id);
  }, []);
  if (!account) return <p>Loading account…</p>;
  const { contract: c, stats: x } = account;
  return (
    <div className="finance">
      <article className="planband">
        <div className="between">
          <div>
            <small>CURRENT PLAN · {account.cycle}</small>
            <h2>
              {c.plan} · {rupees(c.monthly)}/month
            </h2>
          </div>
          <button onClick={refresh}>Refresh usage</button>
        </div>
        <p>
          {rupees(c.rate)} / completed call · {rupees(c.partial)} / partial call
          · {c.gst}% GST
        </p>
      </article>
      {(c.suspended || account.overdue || !account.remaining) && (
        <article>
          Calls paused ·{" "}
          {c.suspended
            ? "Contact your administrator"
            : account.overdue
              ? "Overdue invoice"
              : "Monthly allowance reached"}
        </article>
      )}
      <section className="meters">
        <Meter label="Monthly calls" used={account.used} total={c.calls} />
        <Meter label="Active seats" used={account.seats} total={c.seats} />
        <article>
          <b>Current usage charges</b>
          <h2>{rupees(x.cost)}</h2>
          <small>Before GST · billed next cycle</small>
        </article>
      </section>
      <article className="list">
        <div className="between">
          <h3>Usage by month</h3>
          <small>India Standard Time</small>
        </div>
        <Table
          heads={[
            "Month",
            "Attempts",
            "Completed",
            "Partial",
            "Pending",
            "Minutes",
            "Usage charges",
          ]}
        >
          {account.history
            .slice()
            .reverse()
            .map((r: Row) => (
              <tr key={r.month}>
                <td>{r.month}</td>
                <td>{r.attempts}</td>
                <td>{r.completed}</td>
                <td>{r.partial}</td>
                <td>{r.pending}</td>
                <td>{r.minutes}</td>
                <td>{rupees(r.cost)}</td>
              </tr>
            ))}
        </Table>
      </article>
      <Invoices
        list={account.invoices}
        demo={demo}
        pay={async (i) => {
          const r = await api("invoices/" + i.id + "/checkout", {});
          if (r.status === "Paid") await refresh();
          else location.assign(r.url);
        }}
      />
    </div>
  );
}
function Platform({ tab, done }: { tab: number; done: () => void }) {
  const [control, set] = useState<Row>(),
    [edit, pick] = useState<Row>(),
    [note, say] = useState("");
  const reload = () => api("control").then(set);
  useEffect(() => {
    pick(undefined);
    say("");
    reload();
  }, [tab]);
  if (!control) return <p>Loading platform…</p>;
  const { plans, accounts, draft, published, audit } = control;
  const bills: Row[] = accounts.flatMap((a: Row) => a.invoices);
  async function save(path: string, d: Row) {
    await api(path, d);
    pick(undefined);
    say("Changes saved");
    await reload();
    done();
  }
  return (
    <div className="finance">
      {note && <b role="status">{note}</b>}
      {tab === 0 && (
        <>
          <div className="between">
            <h3>{accounts.length} companies</h3>
            <button className="primary" onClick={() => pick({})}>
              <Plus />
              New tenant
            </button>
          </div>
          {edit && (
            <article className="settings">
              <h3>{edit.name || "Onboard company"}</h3>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  const d = fields(e.currentTarget);
                  save(edit.id ? "control/" + edit.id + "/assign" : "tenants", {
                    ...d,
                    suspended: d.suspended === "on",
                  });
                }}
              >
                {!edit.id && (
                  <>
                    <input required name="name" placeholder="Company name" />
                    <input
                      name="email"
                      type="email"
                      placeholder="Admin email for weekly reports"
                    />
                    <input
                      required
                      name="slug"
                      pattern="[a-z0-9\-]{3,40}"
                      placeholder="Company code · lowercase"
                    />
                    <input
                      name="admin"
                      required
                      placeholder="Administrator name"
                    />
                    <input
                      name="phone"
                      required
                      pattern="[6-9][0-9]{9}"
                      placeholder="Administrator mobile"
                    />
                  </>
                )}
                <label>
                  Subscription plan
                  <select required name="plan_id" defaultValue={edit.plan_id}>
                    <option value="">Choose a published plan</option>
                    {plans
                      .filter((p: Row) => p.published || p.id === edit.plan_id)
                      .map((p: Row) => (
                        <option key={p.id} value={p.id}>
                          {p.name} · v{p.revision} · {rupees(p.monthly)}
                        </option>
                      ))}
                  </select>
                </label>
                {!plans.length && (
                  <p>Create and publish a plan in Plan catalog first.</p>
                )}
                {edit.id && (
                  <>
                    <p>
                      New limits and call rates apply immediately. Existing
                      invoices stay unchanged.
                    </p>
                    <label className="flex">
                      <input
                        name="suspended"
                        defaultChecked={edit.suspended}
                        type="checkbox"
                      />
                      Suspend calling
                    </label>
                  </>
                )}
                <button className="primary">Save tenant</button>
                <button type="button" onClick={() => pick(undefined)}>
                  Cancel
                </button>
              </form>
            </article>
          )}
          <article className="list">
            <Table
              heads={[
                "Tenant",
                "Plan",
                "Calls used",
                "Remaining",
                "Seats",
                "Status",
                "",
              ]}
            >
              {accounts.map((a: Row) => (
                <tr key={a.contract.id} onClick={() => pick(a.contract)}>
                  <td>
                    <b>{a.contract.name}</b>
                    <small>{a.contract.slug}</small>
                  </td>
                  <td>
                    {a.contract.plan} · v{a.contract.revision}
                  </td>
                  <td>
                    {a.used} / {a.contract.calls}
                  </td>
                  <td>{a.remaining}</td>
                  <td>
                    {a.seats} / {a.contract.seats}
                  </td>
                  <td>
                    <Tag
                      status={
                        a.contract.suspended
                          ? "Suspended"
                          : a.overdue
                            ? "Overdue"
                            : "Active"
                      }
                    />
                  </td>
                  <td>Manage →</td>
                </tr>
              ))}
            </Table>
          </article>
        </>
      )}
      {tab === 1 && (
        <>
          <div className="between">
            <h3>Subscription plans</h3>
            <button className="primary" onClick={() => pick({})}>
              <Plus />
              New plan
            </button>
          </div>
          {edit && (
            <article className="settings">
              <form
                key={edit.id || "new"}
                onSubmit={(e) => {
                  e.preventDefault();
                  const d = fields(e.currentTarget);
                  save("control/plans", {
                    ...d,
                    published: d.published === "on",
                    previous: edit.id || "",
                  });
                }}
              >
                <input
                  required
                  name="name"
                  placeholder="Plan name"
                  defaultValue={edit.name}
                />
                <div className="pair">
                  {Object.entries({
                    monthly: "Monthly ₹",
                    setup: "Setup ₹",
                    calls: "Calls per month",
                    seats: "Seats",
                    rate: "Completed ₹",
                    partial: "Partial ₹",
                    gst: "GST %",
                  }).map(([k, v]) => (
                    <label key={k}>
                      {v}
                      <input
                        name={k}
                        required
                        type="number"
                        min={["calls", "seats"].includes(k) ? 1 : 0}
                        defaultValue={edit[k]}
                      />
                    </label>
                  ))}
                </div>
                <label className="flex">
                  <input
                    type="checkbox"
                    name="published"
                    defaultChecked={edit.published ?? true}
                  />
                  Publish for new tenants
                </label>
                <button className="primary">Save new version</button>
                <button type="button" onClick={() => pick(undefined)}>
                  Cancel
                </button>
              </form>
            </article>
          )}
          <section className="meters">
            {plans
              .slice()
              .reverse()
              .map((p: Row) => (
                <article key={p.id}>
                  <b>
                    {p.name} · v{p.revision}
                  </b>
                  <h2>
                    {rupees(p.monthly)}
                    <span>/month</span>
                  </h2>
                  <small>
                    {fmt(p.calls)} calls · {p.seats} seats
                  </small>
                  <p>{p.published ? "Published" : "Unlisted"}</p>
                  {!plans.some((v: Row) => v.previous === p.id) && (
                    <button onClick={() => pick(p)}>Revise plan</button>
                  )}
                </article>
              ))}
          </section>
        </>
      )}
      {tab === 2 && (
        <>
          <section className="meters">
            {["Paid", "Due"].map((k) => (
              <article key={k}>
                <b>{k}</b>
                <h2>
                  {rupees(
                    sum(
                      bills.filter((b) => b.status === k),
                      "amount",
                    ) / 100,
                  )}
                </h2>
              </article>
            ))}
          </section>
          <Invoices list={bills} />
        </>
      )}
      {tab === 3 && (
        <>
          <article className="settings">
            <h3>Sign-in & dashboard announcement</h3>
            <form
              key={draft.at}
              onSubmit={(e) => {
                e.preventDefault();
                save("control/content", {
                  ...fields(e.currentTarget),
                  publish:
                    (e.nativeEvent as SubmitEvent).submitter?.id === "publish",
                });
              }}
            >
              <input
                name="headline"
                maxLength={100}
                defaultValue={draft.headline}
                placeholder="Headline"
              />
              <textarea
                name="body"
                maxLength={1500}
                defaultValue={draft.body}
                placeholder="Announcement"
              />
              <input
                name="support"
                defaultValue={draft.support}
                maxLength={120}
                placeholder="Support contact"
              />
              <div className="flex">
                <button>Save draft</button>
                <button className="primary" id="publish">
                  Publish
                </button>
              </div>
            </form>
          </article>
          <h3>Currently published</h3>
          <Notice content={published} />
        </>
      )}
      {tab === 4 && (
        <article className="list">
          <Table heads={["When", "Action", "Record"]}>
            {audit.map((x: Row) => (
              <tr key={x.id}>
                <td>{new Date(x.time * 1000).toLocaleString()}</td>
                <td>{x.action}</td>
                <td>{x.target}</td>
              </tr>
            ))}
          </Table>
        </article>
      )}
    </div>
  );
}

function DograhDetails({ item }: { item: Row }) {
  const [text, set] = useState("");
  return (
    <>
      <p>Dograh · Run {item.run || "pending"}</p>
      {item.provider_answers && (
        <>
          {Object.entries(item.provider_answers).map(([k, v]) => (
            <div key={k} className="between row">
              <b>{label(k)}</b>
              {String(v || "—")}
            </div>
          ))}
          <p>
            <Playback id={item.id} />
          </p>
          <button
            onClick={async () =>
              set((await api("calls/" + item.id + "/transcript")).text)
            }
          >
            Load original transcript
          </button>
          {text && (
            <p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
              {text}
            </p>
          )}
        </>
      )}
    </>
  );
}
