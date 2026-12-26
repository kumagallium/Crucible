import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  // 画像の変換 (/_next/image) は止める。使う画像はロゴ 1 枚で、変換の部品を要求に触れさせる理由が無い
  images: { unoptimized: true },
  async headers() {
    return [
      {
        // 全ページ: 他サイトの枠に入れさせない
        source: "/:path*",
        headers: [
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Content-Security-Policy", value: "frame-ancestors 'none'" },
          { key: "Referrer-Policy", value: "same-origin" },
        ],
      },
      {
        source: "/api/:path*",
        headers: [{ key: "X-Content-Type-Options", value: "nosniff" }],
      },
    ];
  },
};

export default nextConfig;
