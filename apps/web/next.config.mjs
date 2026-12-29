const api = process.env.PILOT_API;
if (
  (process.env.NETLIFY || api) &&
  !/^https:\/\/[a-z0-9-]+\.onrender\.com$/.test(api || "")
)
  throw new Error("Set PILOT_API to the Render HTTPS origin");
export default {
  env: { FIELDPROOF_ORIGIN: api || "" },
  experimental: { cpus: 2 },
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${api ?? "http://127.0.0.1:8010"}/api/:path*`,
      },
    ];
  },
};
