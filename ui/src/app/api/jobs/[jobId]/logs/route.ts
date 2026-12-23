import { NextRequest } from "next/server";
import { guardRequest, notFound, pathSegment } from "../../../guard";
import { proxyGet } from "../../../proxy";

export async function GET(
  req: NextRequest,
  { params }: { params: Promise<{ jobId: string }> }
) {
  const rejected = guardRequest(req);
  if (rejected) return rejected;
  const jobId = pathSegment((await params).jobId);
  if (!jobId) return notFound();
  const raw = req.nextUrl.searchParams.get("offset") || "0";
  const offset = /^[0-9]+$/.test(raw) ? raw : "0";
  return proxyGet(`/api/jobs/${jobId}/logs?offset=${offset}`);
}
