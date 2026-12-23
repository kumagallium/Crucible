import { NextRequest } from "next/server";
import { guardRequest } from "../guard";
import { proxyGet } from "../proxy";

export async function GET(req: NextRequest) {
  const rejected = guardRequest(req);
  if (rejected) return rejected;
  return proxyGet("/api/settings");
}
