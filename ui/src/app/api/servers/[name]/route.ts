import { NextRequest } from "next/server";
import { guardRequest, notFound, pathSegment } from "../../guard";
import { proxyGet, proxyDelete } from "../../proxy";

export async function GET(
  req: NextRequest,
  { params }: { params: Promise<{ name: string }> }
) {
  const rejected = guardRequest(req);
  if (rejected) return rejected;
  const name = pathSegment((await params).name);
  if (!name) return notFound();
  return proxyGet(`/api/servers/${name}`);
}

export async function DELETE(
  req: NextRequest,
  { params }: { params: Promise<{ name: string }> }
) {
  const rejected = guardRequest(req);
  if (rejected) return rejected;
  const name = pathSegment((await params).name);
  if (!name) return notFound();
  return proxyDelete(`/api/servers/${name}`);
}
