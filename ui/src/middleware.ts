// 全部の要求に受け付け規則を当てる（/api/* はルート側の guardRequest でも確かめる）
import { NextRequest, NextResponse } from "next/server";
import { checkRequest } from "./lib/request-guard";

export function middleware(req: NextRequest) {
  const rejection = checkRequest(req);
  if (!rejection) return NextResponse.next();
  return NextResponse.json({ detail: rejection.detail }, { status: rejection.status });
}

export const config = {
  // 実行時の環境変数を読むため Node.js で動かす
  runtime: "nodejs",
  matcher: ["/((?!_next/static|_next/image|favicon\\.ico).*)"],
};
