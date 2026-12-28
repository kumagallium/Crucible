import { NextRequest } from "next/server";
import { guardRequest, notFound, pathSegment } from "../../../guard";
import { proxyPost } from "../../../proxy";

export async function POST(
  req: NextRequest,
  { params }: { params: Promise<{ name: string }> }
) {
  const rejected = guardRequest(req);
  if (rejected) return rejected;
  const name = pathSegment((await params).name);
  if (!name) return notFound();
  return proxyPost(`/api/servers/${name}/dify-connect`);
}
