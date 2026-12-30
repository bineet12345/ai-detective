import type { NextConfig } from "next";

// The browser only talks to this app. Requests to /api are passed on to FastAPI.
const api = process.env.API_URL ?? "http://localhost:8000";

const config: NextConfig = {
  output: "standalone",
  compress: false, // compression would hold back the live updates
  experimental: { proxyTimeout: 300_000 }, // the model can be slow on a free plan
  rewrites: async () => [{ source: "/api/:path*", destination: `${api}/:path*` }],
};

export default config;
