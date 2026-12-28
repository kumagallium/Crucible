// 全部の要求に受け付け規則を当てる（/api/* はルート側の guardRequest でも確かめる）
import { NextRequest, NextResponse } from "next/server";
import { checkRequest, logRejection } from "./lib/request-guard";

export function middleware(req: NextRequest) {
  const rejection = checkRequest(req);
  if (!rejection) return NextResponse.next();
  logRejection(rejection.detail, req.headers);
  return NextResponse.json({ detail: rejection.detail }, { status: rejection.status });
}

export const config = {
  // ルート側と同じ Node.js で動かし、同じ環境変数を読む
  runtime: "nodejs",
  matcher: ["/((?!_next/static|favicon\\.ico).*)"],
};
