import { describe, it, expect } from "vitest";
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
      CRUCIBLE_ALLOWED_HOSTS: "a.example, b.example:8080 ,http://C.example:9/x,fd00::2,",
      CRUCIBLE_BASE_URL: "http://10.0.0.1",
      CRUCIBLE_HOST: "fd00::1",
    });
    for (const h of ["a.example", "b.example", "c.example", "fd00::2", "10.0.0.1", "fd00::1"]) {
      expect(hosts).toContain(h);
    }
  });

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
    expect(check("POST", { ...HOST, "sec-fetch-site": "none" })?.status).toBe(403);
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

  it("手前に中継があるときは、Host がポートまで Origin と一致する必要がある", () => {
    const env = { CRUCIBLE_ALLOWED_HOSTS: "registry.example.com" };
    const origin = "https://registry.example.com:8443";
    expect(check("POST", { host: "registry.example.com:8443", origin }, env)).toBeNull();
    expect(check("POST", { host: "registry.example.com", origin }, env)?.status).toBe(403);
  });
});
