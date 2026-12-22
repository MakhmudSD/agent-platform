const upstream = process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "");
const useProxy = Boolean(upstream && process.env.AX_FIRST_PARTY_API === "true");

/** @type {import('next').NextConfig} */
module.exports = {
  reactStrictMode: true,
  reactCompiler: true,
  env: { NEXT_PUBLIC_AX_API_PROXY: String(useProxy) },
  async redirects() {
    return ["run", "draft", "expense", "legacy", "new"].map((key) => ({
      source: "/", has: [{ type: "query", key }], destination: "/workspace", permanent: false,
    }));
  },
  async rewrites() {
    return useProxy ? [{ source: "/api/ax/:path*", destination: `${upstream}/:path*` }] : [];
  },
};
