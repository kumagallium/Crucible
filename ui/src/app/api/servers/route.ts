import { NextRequest } from "next/server";
import { guardRequest } from "../guard";
import { proxyGet, proxyPost } from "../proxy";

export async function GET(req: NextRequest) {
  const rejected = guardRequest(req);
  if (rejected) return rejected;
  return proxyGet("/api/servers");
}

export async function POST(req: NextRequest) {
  const rejected = guardRequest(req);
  if (rejected) return rejected;
  const body = await req.json();
  return proxyPost("/api/servers", body);
}
