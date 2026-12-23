// /api/* の各ハンドラの先頭で呼ぶ受け付け検査
import { NextResponse } from "next/server";
import { checkRequest } from "../../lib/request-guard";

/** 断るときは応答を返す。通すときは null。 */
export function guardRequest(req: Request): NextResponse | null {
  const rejection = checkRequest(req);
  if (!rejection) return null;
  return NextResponse.json(
    { detail: rejection.detail },
    { status: rejection.status, headers: { "X-Content-Type-Options": "nosniff" } },
  );
}

/** 値を中継先のパスの 1 区切りにする。区切りとして扱えない値は null。 */
export function pathSegment(value: string): string | null {
  // "." と ".." はエンコードしても URL の解釈で畳まれる
  if (value === "" || value === "." || value === "..") return null;
  return encodeURIComponent(value);
}

export function notFound(): NextResponse {
  return NextResponse.json({ detail: "Not found" }, { status: 404 });
}
