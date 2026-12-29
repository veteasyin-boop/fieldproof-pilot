import { NextRequest, NextResponse } from "next/server";

export async function middleware(request: NextRequest) {
  const api = process.env.FIELDPROOF_ORIGIN;
  if (!api) return NextResponse.next();
  const existing = request.cookies.get("__Host-pilot")?.value;
  const auth = request.headers.get("authorization") || "";
  let credentials = "";
  if (auth.startsWith("Basic ")) {
    try {
      credentials = atob(auth.slice(6));
    } catch {
      credentials = "";
    }
  }
  let ticket = existing || "";
  if (/^pilot:[a-zA-Z0-9_-]{32,128}$/.test(credentials)) {
    const digest = await crypto.subtle.digest(
      "SHA-256",
      new TextEncoder().encode(credentials.slice(6)),
    );
    ticket = Array.from(new Uint8Array(digest), (n) =>
      n.toString(16).padStart(2, "0"),
    ).join("");
  }
  let accepted = false;
  if (/^[a-f0-9]{64}$/.test(ticket)) {
    try {
      const result = await fetch(api + "/api/v1/health", {
        headers: { cookie: "__Host-pilot=" + ticket },
        cache: "no-store",
        redirect: "error",
      });
      if (!result.ok && result.status !== 403) throw new Error();
      accepted = result.ok && (await result.json()).status === "ok";
    } catch {
      return new NextResponse("Pilot waking up. Refresh in a minute.", {
        status: 503,
        headers: { "Cache-Control": "no-store" },
      });
    }
  }
  if (!accepted) {
    return new NextResponse("Private pilot", {
      status: 401,
      headers: {
        "WWW-Authenticate": 'Basic realm="Fieldproof"',
        "Cache-Control": "no-store",
      },
    });
  }
  const response = NextResponse.next();
  response.cookies.set("__Host-pilot", ticket, {
    secure: true,
    httpOnly: true,
    sameSite: "strict",
    path: "/",
  });
  response.headers.set("Cache-Control", "private, no-store");
  return response;
}
export const config = { matcher: ["/"] };
