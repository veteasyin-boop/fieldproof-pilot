import { NextRequest, NextResponse } from "next/server";

export async function middleware(request: NextRequest) {
  const password = process.env.PILOT_PASSWORD;
  if (!password && !process.env.NETLIFY && !process.env.PILOT_API)
    return NextResponse.next();
  if (!password || !/^[a-zA-Z0-9_-]{32,128}$/.test(password))
    return new NextResponse("Pilot unavailable", { status: 503 });
  const digest = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(password),
  );
  const ticket = Array.from(new Uint8Array(digest), (n) =>
    n.toString(16).padStart(2, "0"),
  ).join("");
  if (request.cookies.get("__Host-pilot")?.value === ticket)
    return NextResponse.next();
  if (
    request.headers.get("authorization") !==
    "Basic " + btoa("pilot:" + password)
  ) {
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
