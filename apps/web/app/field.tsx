import Papa from "papaparse";
import { useState } from "react";
export type Row = Record<string, any>;
export function fields(form: HTMLFormElement): Row {
  return Object.fromEntries(new FormData(form));
}
export function Capture({
  products,
  save,
  hi,
}: {
  products: Row[];
  save: (d: Row) => void;
  hi: boolean;
}) {
  const [people, set] = useState<Row[]>([]),
    [gps, loc] = useState(["", ""]),
    [photo, image] = useState("");
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        const d = fields(e.currentTarget);
        save({
          ...d,
          photo,
          extra: new FormData(e.currentTarget).getAll("extra"),
          uuid: crypto.randomUUID(),
          attendees: d.phone
            ? [...people, { name: d.name, phone: d.phone }]
            : people,
        });
      }}
    >
      <label>
        {hi ? "उत्पाद" : "Product"}
        <select name="product" required>
          {products.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </label>
      <details>
        <summary>{hi ? "अन्य उत्पाद" : "Additional products"}</summary>
        {products.map((p) => (
          <label className="flex" key={p.id}>
            <input name="extra" type="checkbox" value={p.id} />
            {p.name}
          </label>
        ))}
      </details>
      <div className="pair">
        {["village", "district", "state", "date"].map((n, i) => (
          <label key={n}>
            {hi ? ["गाँव", "जिला", "राज्य", "दिनांक"][i] : n}
            <input
              name={n}
              required
              type={i === 3 ? "datetime-local" : "text"}
            />
          </label>
        ))}
      </div>
      <button
        type="button"
        onClick={() =>
          navigator.geolocation.getCurrentPosition(
            (p) => loc([String(p.coords.latitude), String(p.coords.longitude)]),
            () => alert("Enter coordinates manually"),
          )
        }
      >
        {hi ? "स्थान लें" : "Use current GPS"}
      </button>
      <div className="pair">
        {["lat", "lng"].map((n, i) => (
          <input
            key={n}
            name={n}
            required
            placeholder={i ? "Longitude" : "Latitude"}
            value={gps[i]}
            onChange={(e) =>
              loc(gps.map((v, j) => (j === i ? e.target.value : v)))
            }
          />
        ))}
      </div>
      <label>
        {hi ? "फोटो" : "Meeting photo"}
        <input
          type="file"
          required
          accept="image/*"
          onChange={async (e) => {
            const f = e.target.files?.[0];
            if (!f) return;
            const im = await createImageBitmap(f),
              c = document.createElement("canvas"),
              r = Math.min(1, 1000 / Math.max(im.width, im.height));
            c.width = im.width * r;
            c.height = im.height * r;
            c.getContext("2d")!.drawImage(im, 0, 0, c.width, c.height);
            image(c.toDataURL("image/jpeg", 0.7));
          }}
        />
      </label>
      <div className="pair">
        <input name="name" placeholder={hi ? "नाम" : "Attendee name"} />
        <input
          name="phone"
          pattern="[6-9][0-9]{9}"
          placeholder={hi ? "मोबाइल" : "Mobile"}
        />
      </div>
      <label>
        {hi ? "सूची" : "Attendees"} CSV · name,phone ({people.length})
        <input
          type="file"
          accept=".csv"
          onChange={async (e) => {
            const f = e.target.files?.[0];
            if (f)
              set(
                Papa.parse<Row>(await f.text(), {
                  header: true,
                  skipEmptyLines: true,
                }).data,
              );
          }}
        />
      </label>
      <button className="primary" disabled={!photo}>
        {hi ? "सहेजें" : "Save draft"}
      </button>
    </form>
  );
}
function pending<T>(req: IDBRequest<T>) {
  return new Promise<T>((resolve, reject) => {
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}
export async function sync(
  key: string,
  send: (row: Row) => Promise<unknown>,
  item?: Row,
) {
  const open = indexedDB.open("fieldproof", 1);
  open.onupgradeneeded = () => open.result.createObjectStore("offline");
  const database = await pending(open);
  const store = () =>
    database.transaction("offline", "readwrite").objectStore("offline");
  try {
    let secret: CryptoKey = await pending(store().get("device"));
    if (!secret) {
      const candidate = await crypto.subtle.generateKey(
        { name: "AES-GCM", length: 256 },
        false,
        ["encrypt", "decrypt"],
      );
      const tx = store();
      secret = await pending(tx.get("device"));
      if (!secret) {
        secret = candidate;
        await pending(tx.add(secret, "device"));
      }
    }
    if (item) {
      const iv = crypto.getRandomValues(new Uint8Array(12));
      const content = await crypto.subtle.encrypt(
        { name: "AES-GCM", iv },
        secret,
        new TextEncoder().encode(JSON.stringify(item)),
      );
      await pending(store().put({ iv, content }, key + item.uuid));
    }
    const ids = await pending(
      store().getAllKeys(IDBKeyRange.bound(key, key + "\uffff")),
    );
    if (!navigator.onLine) return ids.length;
    for (const id of ids) {
      const saved = await pending(store().get(id));
      if (!saved) continue;
      const raw = await crypto.subtle.decrypt(
        { name: "AES-GCM", iv: saved.iv },
        secret,
        saved.content,
      );
      try {
        await send(JSON.parse(new TextDecoder().decode(raw)));
      } catch (err) {
        if (err instanceof Error && err.name === "InvalidDraft")
          await pending(store().delete(id));
        throw err;
      }
      await pending(store().delete(id));
    }
    return 0;
  } finally {
    database.close();
  }
}
