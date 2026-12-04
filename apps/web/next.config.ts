import type { NextConfig } from "next";

const API_INTERNAL_URL = process.env.API_INTERNAL_URL ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  experimental: {
    // Uploads stream through the /api rewrite; Next buffers proxied bodies up to this size (default 10 MB).
    // Keep slightly above the API's MAX_UPLOAD_MB (50) so the API, not the proxy, enforces the real limit.
    proxyClientMaxBodySize: "55mb",
  },
  async rewrites() {
    // Same-origin proxy so the httpOnly auth cookie works without cross-site CORS.
    return [{ source: "/api/:path*", destination: `${API_INTERNAL_URL}/api/:path*` }];
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "same-origin" },
          { key: "X-Frame-Options", value: "DENY" },
        ],
      },
    ];
  },
};

export default nextConfig;
