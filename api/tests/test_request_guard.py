"""
要求の受け付け規則のテスト
"""
from __future__ import annotations

import asyncio
import os
import re
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

import request_guard
from request_guard import (
    RequestGuardMiddleware,
    build_allowed_hosts,
    check_request,
    parse_host,
)

ORIGINS = ["http://localhost:8081", "http://127.0.0.1:8081"]


def _check(method="POST", host="localhost:8080", **headers):
    built = {key.replace("_", "-"): value for key, value in headers.items()}
    if host is not None:
        built["host"] = host
    return check_request(method, built, build_allowed_hosts({}), ORIGINS)


# ============================================================
# 純関数
# ============================================================

class TestParseHost:
    @pytest.mark.parametrize("value,expected", [
        ("localhost", "localhost"),
        ("LocalHost:8080", "localhost"),
        ("localhost.:8080", "localhost"),
        ("127.0.0.1:8080", "127.0.0.1"),
        ("[::1]:8080", "::1"),
        ("[::1]", "::1"),
    ])
    def test_valid(self, value, expected):
        assert parse_host(value) == expected

    @pytest.mark.parametrize("value", [
        None, "", " localhost", "local host", "a/b", "user@localhost", "a\\b",
        "localhost?x", "localhost#x", "localhost,evil.example", "[::1", "::1]",
        "::1", "localhost:", "localhost:abc", "[::1]x", ".",
    ])
    def test_invalid(self, value):
        assert parse_host(value) is None


class TestBuildAllowedHosts:
    def test_defaults(self):
        # コンテナどうしの名前はここに入らない (ポートごと見るので check_request が扱う)
        assert build_allowed_hosts({}) == {"localhost", "127.0.0.1", "::1"}

    def test_env_forms(self):
        hosts = build_allowed_hosts({
            "CRUCIBLE_ALLOWED_HOSTS": "a.example, b.example:8080 ,http://C.example:9/x,fd00::2,d.example/,",
            "CRUCIBLE_BASE_URL": "http://user:pass@10.0.0.1/",
            "CRUCIBLE_HOST": "fd00::1",
        })
        assert {
            "a.example", "b.example", "c.example", "d.example", "fd00::2", "10.0.0.1", "fd00::1",
        } <= hosts

    @pytest.mark.parametrize("value", ["localhost@evil.example", "evil.example/x", "http//evil.example", "/"])
    def test_unreadable_entries_are_ignored(self, value):
        assert build_allowed_hosts({"CRUCIBLE_ALLOWED_HOSTS": value}) == build_allowed_hosts({})

    @pytest.mark.parametrize("value", ["0.0.0.0", "::", ""])
    def test_unspecified_crucible_host_is_ignored(self, value):
        assert build_allowed_hosts({"CRUCIBLE_HOST": value}) == build_allowed_hosts({})


class TestCheckRequest:
    def test_missing_host(self):
        assert _check("GET", host=None) == (403, "Host not allowed (see CRUCIBLE_ALLOWED_HOSTS)")

    def test_forwarded_headers_are_ignored(self):
        assert _check("GET", host="evil.example", x_forwarded_host="localhost") == (
            403, "Host not allowed (see CRUCIBLE_ALLOWED_HOSTS)",
        )

    def test_same_authority_origin(self):
        assert _check(origin="http://localhost:8080") is None
        # scheme は比べない
        assert _check(origin="https://LOCALHOST:8080") is None
        assert _check(origin="http://localhost:9999")[0] == 403

    @pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
    def test_every_write_method_needs_an_allowed_origin(self, method):
        assert _check(method, origin="https://evil.example")[0] == 403
        assert _check(method, origin="http://localhost:8080") is None

    def test_origin_that_only_starts_with_the_host_is_rejected(self):
        headers = {
            "host": "registry.example.com",
            "origin": "https://registry.example.com.evil.example",
        }
        assert check_request("POST", headers, {"registry.example.com"}, ORIGINS)[0] == 403

    @pytest.mark.parametrize("site,allowed", [
        ("same-origin", True), ("none", True), ("same-site", False), ("cross-site", False),
    ])
    def test_sec_fetch_site_without_origin(self, site, allowed):
        assert (_check(sec_fetch_site=site) is None) is allowed

    def test_transfer_encoding_requires_json(self):
        assert _check(transfer_encoding="chunked")[0] == 415
        assert _check(transfer_encoding="chunked", content_type="application/json") is None

    def test_empty_body_needs_no_content_type(self):
        assert _check(content_length="0") is None

    @pytest.mark.parametrize("content_type", ["text/json", "application/jsonx"])
    def test_similar_content_types_are_rejected(self, content_type):
        assert _check(content_length="2", content_type=content_type)[0] == 415

    def test_unreadable_length_counts_as_a_body(self):
        assert _check(content_length="abc")[0] == 415


# ============================================================
# TestClient を通した結合テスト
# ============================================================

@pytest.fixture()
def client(api_client, monkeypatch, tmp_registry_file):
    """鍵を設定していない API。鍵があるときは TestApiKey で見る。"""
    import main

    monkeypatch.setattr(main, "_allowed_hosts", build_allowed_hosts({}))
    monkeypatch.setattr(main, "_cors_origins", ORIGINS)
    monkeypatch.setattr(main.deployer, "refresh_statuses", lambda: None)
    return api_client


@pytest.fixture()
def register_spy(monkeypatch):
    """登録の処理が呼ばれたかを見る。"""
    import main

    spy = MagicMock()
    monkeypatch.setattr(main.deployer, "register_simple", spy)
    monkeypatch.setattr(main.deployer, "deploy", spy)
    return spy


REGISTER_BODY = (
    '{"tool_type": "cli_library", "name": "sample-tool",'
    ' "github_url": "https://github.com/owner/repo"}'
)


def _register(client, headers):
    return client.post("/api/servers", content=REGISTER_BODY, headers=headers)


def _assert_not_registered(register_spy):
    import main

    assert main._jobs == {}
    register_spy.assert_not_called()


class TestHostRule:
    @pytest.mark.parametrize("host", ["evil.example:8080", "0.0.0.0:8080", "registry.example.com"])
    def test_rejected(self, client, host):
        resp = client.get("/api/servers", headers={"Host": host})
        assert resp.status_code == 403
        assert resp.json() == {"detail": "Host not allowed (see CRUCIBLE_ALLOWED_HOSTS)"}
        assert resp.headers["x-content-type-options"] == "nosniff"

    @pytest.mark.parametrize("host", [
        "localhost:8080", "127.0.0.1:8080", "[::1]:8080",
        "api:8000", "crucible-api:8000", "mcp-registry-api:8000", "API:8000",
    ])
    def test_allowed(self, client, host):
        resp = client.get("/api/servers", headers={"Host": host})
        assert resp.status_code == 200
        assert resp.headers["x-content-type-options"] == "nosniff"

    # コンテナどうしの名前は、コンテナ内のポートで届いたときだけ受ける
    @pytest.mark.parametrize("host", [
        "api", "api:8080", "api:80", "crucible-api:8080", "mcp-registry-api", "api:08000", "api:8000.",
    ])
    def test_container_name_on_other_port_is_rejected(self, client, host):
        resp = client.get("/api/servers", headers={"Host": host})
        assert resp.status_code == 403
        resp = client.post(
            "/api/cli/run", json={"command": "true"},
            headers={"Host": host, "Origin": f"http://{host}"},
        )
        assert resp.status_code == 403

    def test_container_name_listed_by_operator_is_allowed_on_any_port(self, client, monkeypatch):
        import main

        monkeypatch.setattr(main, "_allowed_hosts", build_allowed_hosts({"CRUCIBLE_ALLOWED_HOSTS": "api"}))
        assert client.get("/api/servers", headers={"Host": "api:8080"}).status_code == 200

    @pytest.mark.parametrize("env,host", [
        ({"CRUCIBLE_ALLOWED_HOSTS": "registry.example.com"}, "registry.example.com"),
        ({"CRUCIBLE_BASE_URL": "http://10.0.0.1"}, "10.0.0.1:8080"),
    ])
    def test_allowed_by_env(self, client, monkeypatch, env, host):
        import main

        assert client.get("/health", headers={"Host": host}).status_code == 403
        monkeypatch.setattr(main, "_allowed_hosts", build_allowed_hosts(env))
        assert client.get("/health", headers={"Host": host}).status_code == 200


class TestOriginRule:
    @pytest.mark.parametrize("headers", [
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
        {"Sec-Fetch-Site": "cross-site"},
    ])
    def test_rejected_before_handler(self, client, register_spy, headers):
        resp = _register(client, {"Content-Type": "application/json", **headers})
        assert resp.status_code == 403
        _assert_not_registered(register_spy)

    @pytest.mark.parametrize("headers", [{"Origin": "http://localhost:8081"}, {}])
    def test_allowed(self, client, register_spy, headers):
        resp = _register(client, {"Content-Type": "application/json", **headers})
        assert resp.status_code == 202


class TestContentTypeRule:
    @pytest.mark.parametrize("content_type", [
        None, "text/plain", "application/x-www-form-urlencoded",
    ])
    def test_rejected(self, client, register_spy, content_type):
        headers = {"Content-Type": content_type} if content_type else {}
        resp = _register(client, headers)
        assert resp.status_code == 415
        _assert_not_registered(register_spy)

    def test_json_with_charset(self, client, register_spy):
        resp = _register(client, {"Content-Type": "application/json; charset=utf-8"})
        assert resp.status_code == 202

    def test_empty_body_post(self, client):
        resp = client.post("/api/servers/x/stop")
        assert resp.status_code == 404


class TestPreflight:
    def test_preflight_passes(self, client):
        resp = client.options("/api/servers", headers={
            "Origin": "http://localhost:8081",
            "Access-Control-Request-Method": "POST",
        })
        assert resp.status_code == 200
        assert "POST" in resp.headers["access-control-allow-methods"]

    @pytest.mark.parametrize("origin,status", [("http://localhost:8081", 200), ("https://evil.example", 400)])
    def test_cors_answers_under_any_name(self, client, origin, status):
        resp = client.options("/api/servers", headers={
            "Host": "registry-api:9000",
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
        })
        assert resp.status_code == status
        assert ("access-control-allow-origin" in resp.headers) == (status == 200)

    @pytest.mark.parametrize("method,missing", [
        ("OPTIONS", "Origin"), ("OPTIONS", "Access-Control-Request-Method"), ("GET", None), ("POST", None),
    ])
    def test_anything_else_needs_a_known_host(self, client, method, missing):
        headers = {
            "Host": "evil.example",
            "Origin": "http://localhost:8081",
            "Access-Control-Request-Method": "POST",
        }
        headers.pop(missing, None)
        assert client.request(method, "/api/servers", headers=headers).status_code == 403


def _asgi_status(app, headers, method="GET"):
    """ヘッダーをそのまま渡して ASGI アプリを呼び、応答のステータスを返す。"""
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http", "method": method, "path": "/health", "raw_path": b"/health",
        "query_string": b"", "headers": headers, "scheme": "http",
        "http_version": "1.1", "root_path": "",
    }
    asyncio.run(app(scope, receive, send))
    return sent[0]["status"]


async def _ok_app(scope, receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b""})


class TestApiKey:
    """正しい鍵が付いた要求には、規則を当てない。"""

    KEY = "0123456789abcdef"  # 短すぎないとみなす下限の長さ
    # どれも、鍵が無ければ断られる要求
    HOST = (b"host", b"registry-api:9000")
    ORIGIN = (b"origin", b"https://dash.example")
    BODY = ((b"content-length", b"2"), (b"content-type", b"text/plain"))
    REFUSED = [
        ("GET", [HOST], 403),
        ("POST", [(b"host", b"localhost"), ORIGIN], 403),
        ("POST", [(b"host", b"localhost"), *BODY], 415),
        ("POST", [HOST, ORIGIN, *BODY], 403),
    ]

    @staticmethod
    def _status(setting, sent, method, headers):
        guard = RequestGuardMiddleware(_ok_app, lambda: {"localhost"}, lambda: [], lambda: setting)
        key = [] if sent is None else [(b"x-api-key", sent)]
        return _asgi_status(guard, [*headers, *key], method)

    @pytest.mark.parametrize("method,headers,refused", REFUSED)
    def test_right_key(self, method, headers, refused):
        assert self._status(self.KEY, self.KEY.encode(), method, headers) == 200

    @pytest.mark.parametrize("method,headers,refused", REFUSED)
    @pytest.mark.parametrize("setting,sent", [
        (KEY, None), (KEY, b""), (KEY, b"0123456789abcde"), (KEY, b"0123456789abcdef0"), (KEY, b"0123456789ABCDEF"),
        # 鍵が未設定なら、何が付いていても当てる
        ("", None), ("", b""), ("", KEY.encode()),
        # 短い鍵は、合っていても当てる
        (KEY[:-1], KEY[:-1].encode()),
    ])
    def test_anything_else(self, setting, sent, method, headers, refused):
        assert self._status(setting, sent, method, headers) == refused

    @pytest.mark.parametrize("method,headers,refused", REFUSED)
    def test_example_key_does_not_count(self, method, headers, refused):
        """見本の値はだれでも読めるので、合っていても当てる。"""
        template = (Path(__file__).resolve().parents[2] / ".env.example").read_text(encoding="utf-8")
        example = re.search(r"^REGISTRY_API_KEY=(.+)$", template, re.M).group(1)
        assert self._status(example, example.encode(), method, headers) == refused

    def test_duplicated_host_is_refused_even_with_the_key(self):
        assert self._status(self.KEY, self.KEY.encode(), "GET", [self.HOST, self.HOST]) == 400

    def test_key_is_the_one_the_api_checks(self, client, monkeypatch):
        import main

        monkeypatch.setattr(main, "_REGISTRY_API_KEY", self.KEY)
        assert client.get("/api/servers", headers={"X-API-Key": "wrong"}).status_code == 401
        for key, status in [("wrong", 403), (self.KEY, 200)]:
            resp = client.get("/api/servers", headers={"Host": "registry-api:9000", "X-API-Key": key})
            assert resp.status_code == status


class TestMiddleware:
    @pytest.mark.parametrize("name", [b"host", b"origin", b"content-type"])
    def test_duplicated_header(self, name):
        import main

        headers = [(b"host", b"localhost"), (name, b"localhost")]
        if name != b"host":
            headers.append((name, b"localhost"))
        assert _asgi_status(main.app, headers) == 400

    def test_allowed_hosts_come_from_the_environment(self):
        """起動時の環境変数が、実際に使う一覧に入る。"""
        result = subprocess.run(
            [sys.executable, "-c", "import main; print(*main._allowed_hosts)"],
            cwd=Path(__file__).resolve().parent.parent,
            env={**os.environ, "CRUCIBLE_ALLOWED_HOSTS": "registry.example.com"},
            capture_output=True, text=True, check=True,
        )
        assert "registry.example.com" in result.stdout.split()

    def test_lifespan_passes_through(self, monkeypatch):
        import main

        monkeypatch.setattr(main, "_AUTO_UPDATE_INTERVAL", 0)
        monkeypatch.setattr(main, "_update_scheduler_stop", MagicMock())
        with TestClient(main.app, base_url="http://localhost:8000") as c:
            assert c.get("/health").status_code in (200, 401)


class TestRejectionLog:
    @pytest.fixture()
    def refuse(self, monkeypatch):
        """localhost だけを受ける検査を 1 つ作り、断られる要求を送る。時刻は clock で動かす。"""
        clock = [1000.0]
        monkeypatch.setattr(request_guard.time, "monotonic", lambda: clock[0])
        guard = RequestGuardMiddleware(None, lambda: {"localhost"}, lambda: [])

        def send(*headers, method="GET"):
            assert _asgi_status(guard, list(headers), method) in (403, 415)

        send.clock = clock
        return send

    def test_line_shows_what_arrived(self, refuse, caplog):
        refuse((b"host", b"registry.example.com\x1b[2J\x9b2J"))
        refuse((b"host", b"localhost"), (b"origin", b"https://evil.example"), method="POST")
        assert [record.getMessage() for record in caplog.records] == [
            "Refused: Host not allowed (see CRUCIBLE_ALLOWED_HOSTS)."
            " Host: registry.example.com?[2J?2J, Origin: -. Accepted hosts: localhost",
            "Refused: Origin not allowed (see CRUCIBLE_CORS_ORIGINS)."
            " Host: localhost, Origin: https://evil.example",
        ]

    def test_long_value_is_cut(self, refuse, caplog):
        refuse((b"host", b"a" * 5000))
        assert f"Host: {'a' * 100}, Origin" in caplog.records[0].getMessage()

    def test_same_line_once_and_ten_lines_per_minute(self, refuse, caplog):
        for _ in range(3):
            refuse((b"host", b"same.example"))
        assert len(caplog.records) == 1
        for i in range(30):
            refuse((b"host", f"h{i}.example".encode()))
        assert len(caplog.records) == 10
        # 1 分たつと、また残る
        refuse.clock[0] += 60
        refuse((b"host", b"same.example"))
        assert len(caplog.records) == 11
