// UI が受け付ける要求の規則（API 側の api/request_guard.py と同じ意味にする）
// API と違うのは次の 4 つだけ
//   ・正しい X-API-Key が付いた要求は、API だけが規則を当てずに受ける（UI は鍵を確かめない）
//   ・コンテナどうしの名前 (api など) と CORS（許可一覧・事前確認）は、API だけが見る
//   ・Origin が無い書き換えは、API はコマンドなどからの要求として受け、UI は断る（Sec-Fetch-Site が same-origin なら受ける）。
//     UI は自分の API キーを付けて中継するので、自分の画面からの要求だけを受ける
//   ・同じヘッダーが 2 つある要求は、API だけが断る（UI では Node.js が先に 1 つにまとめる）
//
//   A. Host ヘッダーのホスト名が許可一覧にある要求だけを受ける
//   B. 書き換える要求（GET / HEAD / OPTIONS 以外）は、同じオリジンからのものだけを受ける
//   C. 本文のある要求は application/json だけを受ける
// X-Forwarded-Host / Forwarded は呼び出し元が自由に付けられるので参照しない。

export type Rejection = { status: number; detail: string };

type Env = Record<string, string | undefined>;

// 断るときの文。別の名前で開きたい人が、見る設定に行き着けるようにする
const HOST_REJECTED = "Host not allowed (see CRUCIBLE_ALLOWED_HOSTS)";
const ORIGIN_REJECTED =
  "Origin not allowed: it must match Host (behind a proxy, pass Host through unchanged; from a script, call the API instead)";

const LOOPBACK_HOSTS = ["localhost", "127.0.0.1", "::1"];
// すべてのアドレスを表す値は、ホスト名として扱わない
const UNSPECIFIED_HOSTS = new Set(["0.0.0.0", "::"]);
const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

const FORBIDDEN_IN_HOST = /[\s\x00-\x1f\x7f/@\\?#,]/;
const BRACKETED_HOST = /^\[([0-9A-Fa-f:.]+)\](?::([0-9]+))?$/;
const PLAIN_HOST = /^([^[\]:]+)(?::([0-9]+))?$/;
const ORIGIN = /^[A-Za-z][A-Za-z0-9+.-]*:\/\/([^/\\?#@\s,]+)$/;

/** Host ヘッダーの値からホスト名（小文字・ポートなし）を取り出す。形が崩れていれば null。 */
export function parseHost(value: string | null | undefined): string | null {
  if (!value || FORBIDDEN_IN_HOST.test(value)) return null;
  const match = BRACKETED_HOST.exec(value) ?? PLAIN_HOST.exec(value);
  if (!match) return null;
  const host = match[1].toLowerCase().replace(/\.$/, "");
  return host || null;
}

/** 設定値（host / host:port / http://host:port）からホスト名を取り出す。 */
function hostFromSetting(value: string): string | null {
  let text = value.trim().replace(/\/+$/, "");
  const scheme = text.indexOf("://");
  if (scheme >= 0) {
    text = text.slice(scheme + 3).split(/[/?#]/)[0];
    text = text.slice(text.lastIndexOf("@") + 1);
  }
  // 角かっこの無い IPv6 アドレス
  if (!text.startsWith("[") && text.split(":").length > 2) text = `[${text}]`;
  return parseHost(text);
}

/** 環境変数から、受け付けるホスト名の一覧を作る。 */
export function buildAllowedHosts(env: Env): Set<string> {
  const hosts = new Set(LOOPBACK_HOSTS);
  for (const entry of (env.CRUCIBLE_ALLOWED_HOSTS ?? "").split(",")) {
    const host = hostFromSetting(entry);
    if (host) hosts.add(host);
  }
  for (const value of [env.CRUCIBLE_BASE_URL, env.CRUCIBLE_HOST]) {
    const host = hostFromSetting(value ?? "");
    if (host && !UNSPECIFIED_HOSTS.has(host)) hosts.add(host);
  }
  return hosts;
}

function hasBody(headers: Headers): boolean {
  if (headers.has("transfer-encoding")) return true;
  const length = headers.get("content-length");
  // 数字でない値は、本文ありとして扱う
  return length !== null && !/^0+$/.test(length.trim());
}

/** 要求を規則に当てる。断るときはステータスと理由、通すときは null。 */
export function checkRequest(
  { method, headers }: { method: string; headers: Headers },
  allowedHosts: Set<string> = buildAllowedHosts(process.env),
): Rejection | null {
  const hostHeader = headers.get("host");
  const host = parseHost(hostHeader);
  if (hostHeader === null || host === null || !allowedHosts.has(host)) {
    return { status: 403, detail: HOST_REJECTED };
  }

  // 事前確認は Host だけを見る
  if (method === "OPTIONS") return null;

  if (!SAFE_METHODS.has(method)) {
    const origin = headers.get("origin");
    const sameOrigin =
      origin !== null
        ? ORIGIN.exec(origin)?.[1].toLowerCase() === hostHeader.toLowerCase()
        : headers.get("sec-fetch-site") === "same-origin";
    if (!sameOrigin) return { status: 403, detail: ORIGIN_REJECTED };
  }

  if (hasBody(headers)) {
    const mediaType = (headers.get("content-type") ?? "").split(";")[0].trim().toLowerCase();
    if (mediaType !== "application/json") {
      return { status: 415, detail: "Content-Type must be application/json" };
    }
  }

  return null;
}

// 記録は 1 分に 10 行まで・同じ内容は 1 分に 1 回（要求を繰り返されても記録が膨らまない）
const LOG_WINDOW_MS = 60_000;
const MAX_LINES_PER_WINDOW = 10;
let windowStart = 0;
const lines = new Set<string>();

/** 断った理由を、届いた Host と Origin と一緒に記録する。値は外から来るので、短く切って表示できる文字だけにする。 */
export function logRejection(detail: string, headers: Headers): void {
  const now = performance.now();
  if (now - windowStart >= LOG_WINDOW_MS) {
    windowStart = now;
    lines.clear();
  }
  const shown = (name: string) =>
    (headers.get(name) ?? "-").slice(0, 100).replace(/[^\x21-\x7e]/g, "?");
  let line = `Refused: ${detail}. Host: ${shown("host")}, Origin: ${shown("origin")}`;
  if (detail === HOST_REJECTED) {
    line += `. Accepted hosts: ${[...buildAllowedHosts(process.env)].sort().join(", ")}`;
  }
  if (lines.has(line) || lines.size >= MAX_LINES_PER_WINDOW) return;
  lines.add(line);
  console.warn(line);
}
