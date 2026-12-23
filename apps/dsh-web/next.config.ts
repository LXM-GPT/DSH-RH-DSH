import type { NextConfig } from "next";

// 浏览器默认走同源代理，由 Next 服务端转发到 DSH-API。
// 本地开发默认本机 8001；容器构建时通过 DSH_API_INTERNAL_URL 指向 compose 内的 api 服务。
const apiOrigin = (process.env.DSH_API_INTERNAL_URL ?? "http://127.0.0.1:8001").replace(/\/+$/, "");

const nextConfig: NextConfig = {
  reactStrictMode: true,
  eslint: { ignoreDuringBuilds: true },
  output: "standalone",
  async rewrites() {
    return [
      { source: "/v1/:path*", destination: `${apiOrigin}/v1/:path*` },
      { source: "/mcp", destination: `${apiOrigin}/mcp` },
      { source: "/health", destination: `${apiOrigin}/health` },
      { source: "/ready", destination: `${apiOrigin}/ready` },
      { source: "/openapi.json", destination: `${apiOrigin}/openapi.json` },
      { source: "/docs", destination: `${apiOrigin}/docs` },
      { source: "/docs/:path*", destination: `${apiOrigin}/docs/:path*` },
      { source: "/redoc", destination: `${apiOrigin}/redoc` },
      { source: "/redoc/:path*", destination: `${apiOrigin}/redoc/:path*` },
    ];
  },
};

export default nextConfig;
