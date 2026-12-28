"""
要求の受け付け規則 (UI 側の ui/src/lib/request-guard.ts と同じ意味にする。違う点はそちらの先頭に書いた)

  A. Host ヘッダーのホスト名が許可一覧にある要求だけを受ける
  B. 書き換える要求 (GET / HEAD / OPTIONS 以外) は、出どころが許可されたものだけを受ける
  C. 本文のある要求は application/json だけを受ける
  D. 応答に X-Content-Type-Options: nosniff を付ける

A〜C は、だまされたブラウザから来る要求を断るためのもの。正しい X-API-Key が付いた要求には当てない
(だます側は鍵を知らないので、鍵を使うプログラムの呼び方は変えなくてよい)。鍵が未設定のときと、
だれでも当てられる鍵 (短いもの・.env.example の見本の値) のときは、必ず当てる。

X-Forwarded-Host / Forwarded は呼び出し元が自由に付けられるので参照しない。
"""
from __future__ import annotations

import hmac
import json
import logging
import re
import time
from collections.abc import Callable, Collection, Mapping
from typing import Optional

logger = logging.getLogger(__name__)

# ループバックの名前
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
# コンテナどうしで呼ぶときの名前。コンテナ内の待ち受けポート (Dockerfile の CMD と同じ) で
# 届いた要求だけを受ける。ホスト側に公開したポート経由では、この名前を受けない
# (名前の解決を外から決められる環境で、公開ポートへこの名前で届く要求を断るため)。
_CONTAINER_HOSTS = frozenset({"api", "crucible-api", "mcp-registry-api"})
_CONTAINER_PORT = "8000"
# すべてのアドレスを表す値は、ホスト名として扱わない
_UNSPECIFIED_HOSTS = frozenset({"0.0.0.0", "::"})

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
# 2 回以上現れたら断るヘッダー
_SINGLE_HEADERS = frozenset({"host", "origin", "content-type"})
# 合っていても規則を当てる鍵。総当たりで当てられる長さのものと、公開している見本の値
_MIN_API_KEY_LENGTH = 16
_EXAMPLE_API_KEY = "your_random_api_key_here"

# 断るときの文。別の名前で開きたい人が、見る設定に行き着けるようにする
_HOST_REJECTED = "Host not allowed (see CRUCIBLE_ALLOWED_HOSTS)"
_ORIGIN_REJECTED = "Origin not allowed (see CRUCIBLE_CORS_ORIGINS)"
# 記録は 1 分に 10 行まで・同じ内容は 1 分に 1 回 (要求を繰り返されても記録が膨らまない)
_LOG_WINDOW_SECONDS = 60
_MAX_LINES_PER_WINDOW = 10

_FORBIDDEN_IN_HOST = re.compile(r"[\s\x00-\x1f\x7f/@\\?#,]")
_BRACKETED_HOST = re.compile(r"\[([0-9A-Fa-f:.]+)\](?::([0-9]+))?")
_PLAIN_HOST = re.compile(r"([^\[\]:]+)(?::([0-9]+))?")
_ORIGIN = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://([^/\\?#@\s,]+)")


def parse_host_port(value: Optional[str]) -> Optional[tuple[str, Optional[str]]]:
    """Host ヘッダーの値から (ホスト名, ポート) を取り出す。ホスト名は小文字。形が崩れていれば None。"""
    if not value or _FORBIDDEN_IN_HOST.search(value):
        return None
    match = _BRACKETED_HOST.fullmatch(value) or _PLAIN_HOST.fullmatch(value)
    if not match:
        return None
    host = match.group(1).lower().removesuffix(".")
    if not host:
        return None
    return host, match.group(2)


def parse_host(value: Optional[str]) -> Optional[str]:
    """Host ヘッダーの値からホスト名 (小文字・ポートなし) を取り出す。形が崩れていれば None。"""
    parsed = parse_host_port(value)
    return parsed[0] if parsed else None


def _host_from_setting(value: str) -> Optional[str]:
    """設定値 (host / host:port / http://host:port) からホスト名を取り出す。"""
    text = value.strip().rstrip("/")
    if "://" in text:
        text = re.split(r"[/?#]", text.split("://", 1)[1], maxsplit=1)[0]
        text = text.rsplit("@", 1)[-1]
    # 角かっこの無い IPv6 アドレス
    if not text.startswith("[") and text.count(":") > 1:
        text = f"[{text}]"
    return parse_host(text)


def build_allowed_hosts(env: Mapping[str, str]) -> frozenset[str]:
    """
    環境変数から、どのポートでも受け付けるホスト名の一覧を作る。
    コンテナどうしの名前 (_CONTAINER_HOSTS) はここに入れない (check_request がポートごと見る)。
    """
    hosts = set(_LOOPBACK_HOSTS)
    for entry in env.get("CRUCIBLE_ALLOWED_HOSTS", "").split(","):
        host = _host_from_setting(entry)
        if host:
            hosts.add(host)
    for key in ("CRUCIBLE_BASE_URL", "CRUCIBLE_HOST"):
        host = _host_from_setting(env.get(key, ""))
        if host and host not in _UNSPECIFIED_HOSTS:
            hosts.add(host)
    return frozenset(hosts)


def _origin_allowed(origin: str, host_header: str, allowed_origins: Collection[str]) -> bool:
    if origin in allowed_origins:
        return True
    match = _ORIGIN.fullmatch(origin)
    return bool(match) and match.group(1).lower() == host_header.lower()


def _has_body(headers: Mapping[str, str]) -> bool:
    if "transfer-encoding" in headers:
        return True
    length = headers.get("content-length")
    if length is None:
        return False
    # 数字でない値は、本文ありとして扱う
    return not re.fullmatch(r"0+", length.strip())


def check_request(
    method: str,
    headers: Mapping[str, str],
    allowed_hosts: Collection[str],
    allowed_origins: Collection[str],
) -> Optional[tuple[int, str]]:
    """
    要求を規則に当てる。断るときは (ステータス, detail)、通すときは None。
    headers のキーは小文字。
    """
    # ブラウザの事前確認には CORS の処理が答え、API の中身には届かない。事前確認に鍵は付かないので、
    # ここで断ると、鍵を使う別のオリジンの画面が本番の要求を送れない
    if method == "OPTIONS" and "origin" in headers and "access-control-request-method" in headers:
        return None

    host_header = headers.get("host")
    parsed = parse_host_port(host_header)
    if host_header is None or parsed is None:
        return 403, _HOST_REJECTED
    host, port = parsed
    if host not in allowed_hosts and not (host in _CONTAINER_HOSTS and port == _CONTAINER_PORT):
        return 403, _HOST_REJECTED

    if method not in _SAFE_METHODS:
        origin = headers.get("origin")
        if origin is not None:
            if not _origin_allowed(origin, host_header, allowed_origins):
                return 403, _ORIGIN_REJECTED
        elif headers.get("sec-fetch-site") not in (None, "same-origin", "none"):
            return 403, _ORIGIN_REJECTED

    if _has_body(headers):
        media_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if media_type != "application/json":
            return 415, "Content-Type must be application/json"

    return None


class RequestGuardMiddleware:
    """check_request を全部の HTTP 要求に当てる ASGI ミドルウェア。"""

    def __init__(
        self,
        app,
        get_allowed_hosts: Callable[[], Collection[str]],
        get_allowed_origins: Callable[[], Collection[str]],
        get_api_key: Callable[[], str] = lambda: "",
    ) -> None:
        self.app = app
        self._get_allowed_hosts = get_allowed_hosts
        self._get_allowed_origins = get_allowed_origins
        self._get_api_key = get_api_key
        self._window_start = 0.0
        self._lines: set[str] = set()

    def _has_api_key(self, headers: Mapping[str, str]) -> bool:
        key = self._get_api_key()
        if len(key) < _MIN_API_KEY_LENGTH or key == _EXAMPLE_API_KEY:
            return False
        return hmac.compare_digest(headers.get("x-api-key", "").encode(), key.encode())

    def _log_rejection(self, detail: str, headers: Mapping[str, str]) -> None:
        """断った理由を、届いた Host と Origin と一緒に記録する。値は外から来るので、短く切って表示できる文字だけにする。"""
        now = time.monotonic()
        if now - self._window_start >= _LOG_WINDOW_SECONDS:
            self._window_start = now
            self._lines.clear()

        def shown(name: str) -> str:
            return re.sub(r"[^\x21-\x7e]", "?", headers.get(name, "-")[:100])

        line = f"Refused: {detail}. Host: {shown('host')}, Origin: {shown('origin')}"
        if detail == _HOST_REJECTED:
            line += f". Accepted hosts: {', '.join(sorted(self._get_allowed_hosts()))}"
        if line in self._lines or len(self._lines) >= _MAX_LINES_PER_WINDOW:
            return
        self._lines.add(line)
        logger.warning("%s", line)

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [
                    *message.get("headers", []),
                    (b"x-content-type-options", b"nosniff"),
                ]
            await send(message)

        headers: dict[str, str] = {}
        duplicated = False
        for raw_name, raw_value in scope["headers"]:
            name = raw_name.decode("latin-1").lower()
            value = raw_value.decode("latin-1")
            if name in headers:
                duplicated = duplicated or name in _SINGLE_HEADERS
                headers[name] = f"{headers[name]}, {value}"
            else:
                headers[name] = value

        if duplicated:
            rejection: Optional[tuple[int, str]] = (400, "Duplicate header")
        elif self._has_api_key(headers):
            rejection = None
        else:
            rejection = check_request(
                scope["method"],
                headers,
                self._get_allowed_hosts(),
                self._get_allowed_origins(),
            )

        if rejection is None:
            await self.app(scope, receive, send_with_headers)
            return

        status, detail = rejection
        self._log_rejection(detail, headers)
        body = json.dumps({"detail": detail}).encode()
        await send_with_headers({
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        })
        await send({"type": "http.response.body", "body": body})
