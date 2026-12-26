import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { NextRequest } from "next/server";

import * as catalog from "./catalog/route";
import * as cliRun from "./cli/run/route";
import * as health from "./health/route";
import * as jobLogs from "./jobs/[jobId]/logs/route";
import * as server from "./servers/[name]/route";
import * as difyConnect from "./servers/[name]/dify-connect/route";
import * as restart from "./servers/[name]/restart/route";
import * as stop from "./servers/[name]/stop/route";
import * as update from "./servers/[name]/update/route";
import * as servers from "./servers/route";
import * as settings from "./settings/route";
import { config, middleware } from "../../middleware";
import nextConfig from "../../../next.config";

const mockFetch = vi.fn();

const SAME = { Host: "localhost:8081", Origin: "http://localhost:8081" };
const JSON_BODY = { "Content-Type": "application/json", "Content-Length": "2" };

function request(method: string, headers: Record<string, string>, path = "/api/servers") {
  const hasBody = "Content-Type" in headers || "Content-Length" in headers;
  return new NextRequest(`http://localhost:8081${path}`, {
    method,
    headers,
    body: hasBody ? "{}" : undefined,
  });
}

const params = (name: string) => ({ params: Promise.resolve({ name, jobId: name }) });

/** 中継先に渡ったパス */
const forwardedPath = () => new URL(mockFetch.mock.calls[0][0] as string).pathname;

// 全部のルートの全部のハンドラ
const HANDLERS = [
  ["GET /api/catalog", "GET", catalog.GET],
  ["POST /api/cli/run", "POST", cliRun.POST],
  ["GET /api/health", "GET", health.GET],
  ["GET /api/jobs/x/logs", "GET", jobLogs.GET],
  ["GET /api/servers", "GET", servers.GET],
  ["POST /api/servers", "POST", servers.POST],
  ["GET /api/servers/x", "GET", server.GET],
  ["DELETE /api/servers/x", "DELETE", server.DELETE],
  ["POST dify-connect", "POST", difyConnect.POST],
  ["POST restart", "POST", restart.POST],
  ["POST stop", "POST", stop.POST],
  ["POST update", "POST", update.POST],
  ["GET /api/settings", "GET", settings.GET],
] as const;

type Handler = (req: NextRequest, ctx: ReturnType<typeof params>) => Promise<Response>;

beforeEach(() => {
  mockFetch.mockReset();
  mockFetch.mockImplementation(async () => ({ ok: true, status: 202, json: async () => ({}) }));
  vi.stubGlobal("fetch", mockFetch);
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe.each(HANDLERS)("%s", (_label, method, handler) => {
  const call = (headers: Record<string, string>) =>
    (handler as Handler)(request(method, headers), params("x"));

  it("知らない Host は 403 で中継しない", async () => {
    const res = await call({ ...SAME, Host: "evil.example:8081" });
    expect(res.status).toBe(403);
    expect(await res.json()).toEqual({ detail: "Host not allowed (see CRUCIBLE_ALLOWED_HOSTS)" });
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("同じオリジンからは中継する", async () => {
    const res = await call(method === "POST" ? { ...SAME, ...JSON_BODY } : SAME);
    expect(res.status).toBeLessThan(400);
    expect(mockFetch).toHaveBeenCalled();
  }, 10_000);

  if (method === "GET") return;

  it.each([
    [{ Host: "localhost:8081", Origin: "https://evil.example", "Content-Type": "text/plain" }],
    [{ Host: "localhost:8081", Origin: "null" }],
    [{ Host: "localhost:8081" }],
    [{ Host: "localhost:8081", "Sec-Fetch-Site": "cross-site" }],
  ])("出どころが違う要求は 403 で中継しない: %o", async (headers) => {
    const res = await call(headers as Record<string, string>);
    expect(res.status).toBe(403);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("JSON でない本文は 415 で中継しない", async () => {
    const res = await call({ ...SAME, "Content-Type": "text/plain", "Content-Length": "2" });
    expect(res.status).toBe(415);
    expect(mockFetch).not.toHaveBeenCalled();
  });
});

// name / jobId を中継先のパスに入れるハンドラの全部
const NAMED = [
  ["GET 詳細", "GET", server.GET, "/api/servers/", ""],
  ["DELETE", "DELETE", server.DELETE, "/api/servers/", ""],
  ["stop", "POST", stop.POST, "/api/servers/", "/stop"],
  ["restart", "POST", restart.POST, "/api/servers/", "/restart"],
  ["update", "POST", update.POST, "/api/servers/", "/update"],
  ["dify-connect", "POST", difyConnect.POST, "/api/servers/", "/dify-connect"],
  ["logs", "GET", jobLogs.GET, "/api/jobs/", "/logs"],
] as const;

describe.each(NAMED)("中継先のパス: %s", (_label, method, handler, before, after) => {
  const call = (name: string) => (handler as Handler)(request(method, SAME), params(name));

  it.each(["../x", "a/../../x", "%2F", "x?y#z"])("1 区切りにエンコードする: %s", async (name) => {
    await call(name);
    expect(forwardedPath()).toBe(`${before}${encodeURIComponent(name)}${after}`);
  });

  it.each([".", "..", ""])("1 区切りにできない値は中継しない: 「%s」", async (name) => {
    expect((await call(name)).status).toBe(404);
    expect(mockFetch).not.toHaveBeenCalled();
  });
});

describe("中継", () => {
  it("JSON の POST と本文なしの POST を中継する", async () => {
    await servers.POST(request("POST", { ...SAME, ...JSON_BODY }));
    await stop.POST(request("POST", SAME), params("x"));
    expect(mockFetch).toHaveBeenCalledTimes(2);
  });

  it.each([
    ["5", "5"],
    ["abc", "0"],
    ["1%26x%3D1", "0"],
    ["-1", "0"],
  ])("offset は数字だけを通す: %s", async (given, expected) => {
    await jobLogs.GET(request("GET", SAME, `/api/jobs/x/logs?offset=${given}`), params("x"));
    expect(mockFetch.mock.calls[0][0]).toContain(`/api/jobs/x/logs?offset=${expected}`);
  });
});

describe("middleware と全体の設定", () => {
  it.each([
    ["/", true],
    ["/register", true],
    ["/api/servers", true],
    ["/_next/image", true],
    ["/_next/static/chunks/main.js", false],
  ])("当てる範囲: %s", (path, expected) => {
    expect(config.matcher.some((m) => new RegExp(`^${m}$`).test(path))).toBe(expected);
  });

  it("画像の変換は止めてある", () => {
    expect(nextConfig.images?.unoptimized).toBe(true);
  });

  it("全部のパスに、枠の禁止と nosniff を付ける", async () => {
    const rules = await nextConfig.headers!();
    expect(rules.find((rule) => rule.source === "/:path*")?.headers).toEqual(
      expect.arrayContaining([
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "X-Frame-Options", value: "DENY" },
        { key: "Content-Security-Policy", value: "frame-ancestors 'none'" },
      ]),
    );
  });

  it("断った理由を記録する", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    middleware(request("GET", { Host: "log.example:8081" }, "/"));
    expect(warn).toHaveBeenCalledWith(expect.stringContaining("Host: log.example:8081"));
  });

  it("ページも知らない Host では開けない", () => {
    const res = middleware(request("GET", { Host: "evil.example:8081" }, "/"));
    expect(res.status).toBe(403);
  });

  it("実行時の CRUCIBLE_ALLOWED_HOSTS を読む", () => {
    vi.stubEnv("CRUCIBLE_ALLOWED_HOSTS", "registry.example.com");
    const res = middleware(request("GET", { Host: "registry.example.com" }, "/"));
    expect(res.status).toBe(200);
  });
});
