"""
要求の受け付け規則のテスト
"""
from __future__ import annotations

import asyncio
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from request_guard import build_allowed_hosts, check_request, parse_host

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
            "CRUCIBLE_ALLOWED_HOSTS": "a.example, b.example:8080 ,http://C.example:9/x,fd00::2,",
            "CRUCIBLE_BASE_URL": "http://10.0.0.1",
            "CRUCIBLE_HOST": "fd00::1",
        })
        assert {"a.example", "b.example", "c.example", "fd00::2", "10.0.0.1", "fd00::1"} <= hosts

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


# ============================================================
# TestClient を通した結合テスト
# ============================================================

@pytest.fixture(params=["no_key", "with_key"])
def client(request, api_client, monkeypatch, tmp_registry_file):
    """キーなし・ありの両方で同じ結果になることを確かめる。"""
    import main

    if request.param == "with_key":
        monkeypatch.setattr(main, "_REGISTRY_API_KEY", "test-secret-key")
        api_client.headers["X-API-Key"] = "test-secret-key"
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

    def test_bad_origin_is_rejected_without_key(self, client):
        """守りはキーの検査より前。"""
        client.headers.pop("X-API-Key", None)
        resp = client.post("/api/servers/x/stop", headers={"Origin": "https://evil.example"})
        assert resp.status_code == 403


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

    def test_preflight_with_unknown_host(self, client):
        resp = client.options("/api/servers", headers={
            "Host": "evil.example",
            "Origin": "http://localhost:8081",
            "Access-Control-Request-Method": "POST",
        })
        assert resp.status_code == 403


class TestMiddleware:
    @pytest.mark.parametrize("name", [b"host", b"origin", b"content-type"])
    def test_duplicated_header(self, name):
        import main

        headers = [(b"host", b"localhost"), (name, b"localhost")]
        if name != b"host":
            headers.append((name, b"localhost"))
        sent = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            sent.append(message)

        scope = {
            "type": "http", "method": "GET", "path": "/health", "raw_path": b"/health",
            "query_string": b"", "headers": headers, "scheme": "http",
            "http_version": "1.1", "root_path": "",
        }
        asyncio.run(main.app(scope, receive, send))
        assert sent[0]["status"] == 400

    def test_lifespan_passes_through(self, monkeypatch):
        import main

        monkeypatch.setattr(main, "_AUTO_UPDATE_INTERVAL", 0)
        monkeypatch.setattr(main, "_update_scheduler_stop", MagicMock())
        with TestClient(main.app, base_url="http://localhost:8000") as c:
            assert c.get("/health").status_code in (200, 401)
