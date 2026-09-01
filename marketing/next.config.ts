import path from "path";
import type { NextConfig } from "next";

// Vercel-native build (Root Directory = marketing/, per this repo's hosting
// split) -- no `output: "standalone"` here, unlike frontend/next.config.ts.
// That setting exists there for the Hetzner Docker deployment; Vercel does
// its own build/output handling and doesn't need it.
//
// turbopack.root is pinned for the same reason frontend/next.config.ts pins
// it: this repo has more than one lockfile above marketing/ in the
// filesystem tree (frontend/'s own package-lock.json is a sibling
// directory; there's also an unrelated package-lock.json further up in the
// user's home directory), which would otherwise make Next's root inference
// ambiguous and print a workspace-root warning. This is a build-tool config
// value, not a dependency or an import -- it does not create a cross-import
// with frontend/.
const nextConfig: NextConfig = {
  turbopack: {
    root: path.resolve(__dirname),
  },
};

export default nextConfig;
