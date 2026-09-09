import path from "path";
import type { NextConfig } from "next";

const NO_CACHE = 'private, no-store';

const nextConfig: NextConfig = {
  // Docker deployment (single-origin VPS + Caddy) — produces .next/standalone,
  // a minimal server bundle with only the deps actually used, so the runtime
  // image doesn't need the full node_modules tree copied in.
  output: "standalone",
  turbopack: {
    root: path.resolve(__dirname),
  },
  async headers() {
    // Auth and API routes must never be served from a shared CDN/proxy cache.
    // A stale Set-Cookie header served to the wrong user is a session-fixation
    // risk. This takes precedence over both the proxy and route-handler defaults.
    const noCachePaths = [
      '/login',
      '/forgot-password',
      '/set-password',
      '/auth/:path*',
      '/api/:path*',
    ];
    return noCachePaths.map((source) => ({
      source,
      headers: [{ key: 'Cache-Control', value: NO_CACHE }],
    }));
  },
};

export default nextConfig;
