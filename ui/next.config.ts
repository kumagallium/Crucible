import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  // 画像の変換 (/_next/image) は止める。使う画像はロゴ 1 枚で、変換の部品を要求に触れさせる理由が無い
  images: { unoptimized: true },
  async headers() {
    return [
      {
        // 他サイトの枠に入れさせない・中身の種類を推測させない
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Content-Security-Policy", value: "frame-ancestors 'none'" },
          { key: "Referrer-Policy", value: "same-origin" },
        ],
      },
    ];
  },
};

export default nextConfig;
