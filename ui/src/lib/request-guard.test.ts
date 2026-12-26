import { describe, it, expect, vi, beforeEach, afterEach, type MockInstance } from "vitest";
import { parseHost, buildAllowedHosts, checkRequest } from "./request-guard";

const check = (
  method: string,
  headers: Record<string, string>,
  env: Record<string, string> = {},
) => checkRequest({ method, headers: new Headers(headers) }, buildAllowedHosts(env));

const HOST = { host: "localhost:8081" };

describe("parseHost", () => {
  it.each([
    ["localhost", "localhost"],
    ["LocalHost.:8081", "localhost"],
    ["127.0.0.1:8081", "127.0.0.1"],
    ["[::1]:8081", "::1"],
    ["[::1]", "::1"],
  ])("%s", (value, expected) => {
    expect(parseHost(value)).toBe(expected);
  });

  it.each([
    null, "", "local host", "a/b", "user@localhost", "a\\b", "localhost?x", "localhost#x",
    "localhost, evil.example", "[::1", "::1]", "::1", "localhost:", "localhost:abc", "[::1]x", ".",
  ])("崩れた形は断る: %s", (value) => {
    expect(parseHost(value)).toBeNull();
  });
});

describe("buildAllowedHosts", () => {
  it("既定はループバックだけ（コンテナの名前は入れない）", () => {
    expect([...buildAllowedHosts({})].sort()).toEqual(["127.0.0.1", "::1", "localhost"]);
  });

  it("環境変数のホスト名を足す", () => {
    const hosts = buildAllowedHosts({
      CRUCIBLE_ALLOWED_HOSTS: "a.example, b.example:8080 ,http://C.example:9/x,fd00::2,d.example/,",
      CRUCIBLE_BASE_URL: "http://user:pass@10.0.0.1/",
      CRUCIBLE_HOST: "fd00::1",
    });
    for (const h of [
      "a.example", "b.example", "c.example", "d.example", "fd00::2", "10.0.0.1", "fd00::1",
    ]) {
      expect(hosts).toContain(h);
    }
  });

  it.each(["localhost@evil.example", "evil.example/x", "http//evil.example", "/"])(
    "読めない書き方は足さない: %s",
    (value) => {
      expect(buildAllowedHosts({ CRUCIBLE_ALLOWED_HOSTS: value }).size).toBe(3);
    },
  );

  it.each(["0.0.0.0", "::", ""])("CRUCIBLE_HOST=%s は足さない", (value) => {
    expect(buildAllowedHosts({ CRUCIBLE_HOST: value }).size).toBe(3);
  });
});

describe("checkRequest", () => {
  it("Host が無い・知らない Host は 403。X-Forwarded-Host は信じない", () => {
    expect(check("GET", {})?.status).toBe(403);
    expect(check("GET", { host: "0.0.0.0:8081" })?.status).toBe(403);
    expect(
      check("GET", { host: "evil.example", "x-forwarded-host": "localhost" })?.status,
    ).toBe(403);
  });

  it("書き換える要求は同じオリジンだけ（scheme は比べない）", () => {
    expect(check("POST", { ...HOST, origin: "https://LOCALHOST:8081" })).toBeNull();
    expect(check("DELETE", { ...HOST, "sec-fetch-site": "same-origin" })).toBeNull();
    for (const site of ["same-site", "cross-site", "none"]) {
      expect(check("POST", { ...HOST, "sec-fetch-site": site })?.status).toBe(403);
    }
    expect(check("POST", { ...HOST, origin: "http://localhost:9999" })?.status).toBe(403);
    expect(check("POST", HOST)?.status).toBe(403);
  });

  it("本文があるときは application/json だけ", () => {
    const base = { ...HOST, origin: "http://localhost:8081" };
    expect(check("POST", { ...base, "content-length": "0" })).toBeNull();
    expect(check("POST", { ...base, "content-length": "2" })?.status).toBe(415);
    expect(check("POST", { ...base, "transfer-encoding": "chunked" })?.status).toBe(415);
    expect(
      check("POST", {
        ...base,
        "content-length": "2",
        "content-type": "application/json; charset=utf-8",
      }),
    ).toBeNull();
  });

  it("似た種類の本文と、読めない長さは断る", () => {
    const base = { ...HOST, origin: "http://localhost:8081" };
    for (const type of ["text/json", "application/jsonx"]) {
      expect(check("POST", { ...base, "content-length": "2", "content-type": type })?.status).toBe(415);
    }
    expect(check("POST", { ...base, "content-length": "abc" })?.status).toBe(415);
  });

  it("事前確認も知らない Host では受けない", () => {
    expect(check("OPTIONS", { host: "evil.example" })?.status).toBe(403);
    expect(check("OPTIONS", HOST)).toBeNull();
  });

  it("手前に中継があるときは、Host がポートまで Origin と一致する必要がある", () => {
    const env = { CRUCIBLE_ALLOWED_HOSTS: "registry.example.com" };
    const origin = "https://registry.example.com:8443";
    expect(check("POST", { host: "registry.example.com:8443", origin }, env)).toBeNull();
    expect(check("POST", { host: "registry.example.com", origin }, env)?.status).toBe(403);
  });
});

describe("logRejection", () => {
  const HOST_DETAIL = "Host not allowed (see CRUCIBLE_ALLOWED_HOSTS)";
  let warn: MockInstance<typeof console.warn>;
  let refuse: (detail: string, headers: Record<string, string>) => void;

  // 記録の数え方はモジュールが持つので、1 件ごとに読み込み直す
  beforeEach(async () => {
    vi.resetModules();
    for (const key of ["CRUCIBLE_ALLOWED_HOSTS", "CRUCIBLE_BASE_URL", "CRUCIBLE_HOST"]) vi.stubEnv(key, "");
    warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const { logRejection } = await import("./request-guard");
    refuse = (detail, headers) => logRejection(detail, new Headers(headers));
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllEnvs();
  });

  it("届いた値を、短く切って表示できる文字だけにして残す", () => {
    refuse(HOST_DETAIL, { host: `a.example\x9b2J${"b".repeat(5000)}` });
    refuse("x", { host: "localhost:8081", origin: "https://evil.example" });
    expect(warn.mock.calls.flat()).toEqual([
      `Refused: ${HOST_DETAIL}. Host: a.example?2J${"b".repeat(88)}, Origin: -. ` +
        "Accepted hosts: 127.0.0.1, ::1, localhost",
      "Refused: x. Host: localhost:8081, Origin: https://evil.example",
    ]);
  });

  it("同じ内容は 1 回・1 分に 10 行まで", () => {
    const now = vi.spyOn(performance, "now").mockReturnValue(1_000_000);
    for (let i = 0; i < 3; i++) refuse(HOST_DETAIL, { host: "same.example" });
    expect(warn).toHaveBeenCalledTimes(1);
    for (let i = 0; i < 30; i++) refuse(HOST_DETAIL, { host: `h${i}.example` });
    expect(warn).toHaveBeenCalledTimes(10);
    // 1 分たつと、また残る
    now.mockReturnValue(1_060_000);
    refuse(HOST_DETAIL, { host: "same.example" });
    expect(warn).toHaveBeenCalledTimes(11);
  });
});
