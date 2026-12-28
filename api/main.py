"""
MCP Registry API — FastAPI バックエンド

エンドポイント一覧:
  GET    /api/servers                      — サーバー一覧
  POST   /api/servers                      — 新規登録 (デプロイジョブ起動)
  GET    /api/servers/{name}               — サーバー詳細
  DELETE /api/servers/{name}               — サーバー削除
  POST   /api/servers/{name}/stop          — サーバー停止
  POST   /api/servers/{name}/restart       — サーバー再起動
  POST   /api/servers/{name}/update        — サーバー更新 (GitHub の最新コミットで再ビルド)
  POST   /api/servers/{name}/dify-connect  — Dify 接続・再接続
  POST   /api/servers/update-check         — 全サーバーの自動更新チェック
  GET    /api/jobs/{job_id}                — ジョブ状態取得
  GET    /api/jobs/{job_id}/logs            — ログポーリング (offset パラメータ付き)
  POST   /api/cli/run                      — CLI/Library ツールの実行
"""
from __future__ import annotations

import hmac
import logging
import os
import threading
import time
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Security
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security.api_key import APIKeyHeader

import deployer
import registry
from cli_executor import cli_executor
from models import (
    CliRunRequest,
    CliRunResponse,
    DeployJob,
    LogsResponse,
    RegisterRequest,
    ServerRecord,
)
from request_guard import RequestGuardMiddleware, build_allowed_hosts

logger = logging.getLogger(__name__)

# ==============================================================================
# API キー認証
# ==============================================================================
_REGISTRY_API_KEY = os.environ.get("REGISTRY_API_KEY", "")
_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

if not _REGISTRY_API_KEY:
    logger.warning(
        "REGISTRY_API_KEY が未設定です。Registry API は無認証で動作します。"
        " 本番環境では必ず .env に REGISTRY_API_KEY を設定してください。"
    )


async def _verify_api_key(key: str = Security(_api_key_header)) -> None:
    """X-API-Key ヘッダーを検証する。REGISTRY_API_KEY 未設定時はスキップ。"""
    if _REGISTRY_API_KEY and not hmac.compare_digest(
        (key or "").encode(), _REGISTRY_API_KEY.encode()
    ):
        raise HTTPException(status_code=401, detail="APIキーが無効です")


# ==============================================================================
# 自動更新スケジューラ
# ==============================================================================
# 環境変数で更新チェック間隔を設定 (秒、デフォルト: 3600 = 1時間)
_AUTO_UPDATE_INTERVAL = int(os.environ.get("AUTO_UPDATE_INTERVAL", "3600"))

_update_scheduler_stop = threading.Event()


def _auto_update_loop() -> None:
    """バックグラウンドで定期的に auto_update 有効サーバーの更新をチェックする。"""
    while not _update_scheduler_stop.wait(timeout=_AUTO_UPDATE_INTERVAL):
        try:
            deployer.check_and_update_all(lambda msg: logger.info(f"[auto-update] {msg}"))
        except Exception:
            logger.exception("[auto-update] 更新チェック中にエラーが発生しました")


@asynccontextmanager
async def _lifespan(app: FastAPI):
    # 起動時: スケジューラスレッドを開始
    if _AUTO_UPDATE_INTERVAL > 0:
        thread = threading.Thread(target=_auto_update_loop, daemon=True)
        thread.start()
        logger.info(f"自動更新スケジューラを開始しました (間隔: {_AUTO_UPDATE_INTERVAL}秒)")
    yield
    # シャットダウン時: スケジューラを停止
    _update_scheduler_stop.set()


# ==============================================================================
# アプリ初期化
# ==============================================================================
app = FastAPI(
    title="MCP Registry API",
    description="Crucible — MCP サーバーの登録・管理 API",
    version="1.0.0",
    dependencies=[Depends(_verify_api_key)],
    lifespan=_lifespan,
)

# CORS 設定: 環境変数 CRUCIBLE_CORS_ORIGINS でカスタマイズ可能
# 未設定時はデフォルトのオリジンを使用
_cors_env = os.environ.get("CRUCIBLE_CORS_ORIGINS", "")
_cors_origins = (
    [o.strip() for o in _cors_env.split(",") if o.strip()]
    if _cors_env
    else ["http://localhost:8081", "http://127.0.0.1:8081"]
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["X-API-Key", "Content-Type"],
)

# 要求の受け付け規則 (request_guard.py)
# あとから足したミドルウェアが外側になるので、CORSMiddleware より後に足す
_allowed_hosts = build_allowed_hosts(os.environ)
app.add_middleware(
    RequestGuardMiddleware,
    get_allowed_hosts=lambda: _allowed_hosts,
    get_allowed_origins=lambda: _cors_origins,
    get_api_key=lambda: _REGISTRY_API_KEY,
)

# ジョブストア (メモリ内; 再起動で消える)
_jobs: dict[str, DeployJob] = {}
_jobs_lock = threading.Lock()
_JOBS_TTL_SECONDS = int(os.environ.get("JOBS_TTL_SECONDS", "3600"))


# ==============================================================================
# ユーティリティ
# ==============================================================================
def _cleanup_old_jobs() -> None:
    """完了済みジョブで TTL を超えたものを削除する。"""
    now = datetime.now(UTC)
    with _jobs_lock:
        expired = [
            jid
            for jid, job in _jobs.items()
            if job.status in ("success", "error")
            and job.finished_at
            and (
                now - datetime.fromisoformat(job.finished_at.replace("Z", "+00:00"))
            ).total_seconds()
            > _JOBS_TTL_SECONDS
        ]
        for jid in expired:
            del _jobs[jid]


def _get_job(job_id: str) -> DeployJob:
    with _jobs_lock:
        if job_id not in _jobs:
            raise HTTPException(status_code=404, detail=f"ジョブが見つかりません: {job_id}")
        return _jobs[job_id]


def _append_log(job_id: str, message: str) -> None:
    ts = datetime.now(UTC).strftime("%H:%M:%S")
    line = f"[{ts}] {message}"
    with _jobs_lock:
        if job_id in _jobs:
            _jobs[job_id].logs.append(line)


def _set_job_status(
    job_id: str,
    status: str,
    error_message: Optional[str] = None,
) -> None:
    with _jobs_lock:
        if job_id in _jobs:
            _jobs[job_id].status = status  # type: ignore[assignment]
            _jobs[job_id].finished_at = datetime.now(UTC).isoformat().replace("+00:00", "Z")
            if error_message:
                _jobs[job_id].logs.append(f"[ERROR] {error_message}")


# ==============================================================================
# サーバー一覧・詳細
# ==============================================================================
@app.get("/api/servers", response_model=list[ServerRecord])
def list_servers() -> list[ServerRecord]:
    """登録済み MCP サーバーの一覧を返す。"""
    deployer.refresh_statuses()
    return registry.get_all()


@app.get("/api/servers/{name}", response_model=ServerRecord)
def get_server(name: str) -> ServerRecord:
    """指定名のサーバー詳細を返す。"""
    record = registry.get(name)
    if not record:
        raise HTTPException(status_code=404, detail=f"サーバーが見つかりません: {name}")
    return record


# ==============================================================================
# サーバー登録 (非同期デプロイ)
# ==============================================================================
@app.post("/api/servers", response_model=DeployJob, status_code=202)
def register_server(req: RegisterRequest) -> DeployJob:
    """
    新規 MCP サーバーを登録する。
    デプロイはバックグラウンドで実行され、job_id でステータスを確認できる。
    """
    # 名前が指定されている場合のみ重複チェック（未指定時は mcp.json から解決）
    # error / deploying 状態のレコードは再デプロイを許可する
    if req.name and registry.exists(req.name):
        existing = registry.get(req.name)
        if existing and existing.status not in ("error", "deploying"):
            raise HTTPException(
                status_code=409, detail=f"サーバー名 '{req.name}' は既に登録されています"
            )

    # 古いジョブをクリーンアップしてから新規作成
    _cleanup_old_jobs()
    job_id = str(uuid.uuid4())
    job = DeployJob(
        job_id=job_id,
        server_name=req.name or "(pending)",
        status="pending",
    )
    with _jobs_lock:
        _jobs[job_id] = job

    # デプロイをバックグラウンドスレッドで実行
    def _run_deploy() -> None:
        _set_job_status(job_id, "running")
        log_fn = lambda msg: _append_log(job_id, msg)

        try:
            # CLI/Library・Skill は Docker デプロイなしの軽量登録
            if req.tool_type in ("cli_library", "skill"):
                deployer.register_simple(req, log_fn)
            else:
                deployer.deploy(req, log_fn)
            # 名前解決後にジョブの server_name を更新
            with _jobs_lock:
                if job_id in _jobs:
                    _jobs[job_id].server_name = req.name or "(pending)"
            _set_job_status(job_id, "success")
        except Exception as e:
            # エラー時はレジストリのステータスを更新（名前が解決済みの場合）
            if req.name:
                rec = registry.get(req.name)
                if rec:
                    rec.status = "error"
                    rec.error_message = str(e)
                    registry.upsert(rec)
            _set_job_status(job_id, "error", str(e))

    thread = threading.Thread(target=_run_deploy, daemon=True)
    thread.start()

    with _jobs_lock:
        return _jobs[job_id]


# ==============================================================================
# サーバー削除
# ==============================================================================
@app.delete("/api/servers/{name}", status_code=202)
def delete_server(name: str) -> DeployJob:
    """指定サーバーを停止・削除する。"""
    if not registry.exists(name):
        raise HTTPException(status_code=404, detail=f"サーバーが見つかりません: {name}")

    _cleanup_old_jobs()
    job_id = str(uuid.uuid4())
    job = DeployJob(job_id=job_id, server_name=name, status="pending")
    with _jobs_lock:
        _jobs[job_id] = job

    def _run_remove() -> None:
        _set_job_status(job_id, "running")
        log_fn = lambda msg: _append_log(job_id, msg)
        try:
            deployer.remove(name, log_fn)
            _set_job_status(job_id, "success")
        except Exception as e:
            _set_job_status(job_id, "error", str(e))

    threading.Thread(target=_run_remove, daemon=True).start()

    with _jobs_lock:
        return _jobs[job_id]


# ==============================================================================
# サーバー停止
# ==============================================================================
@app.post("/api/servers/{name}/stop", status_code=202)
def stop_server(name: str) -> DeployJob:
    """指定サーバーを停止する（レコードは保持）。"""
    if not registry.exists(name):
        raise HTTPException(status_code=404, detail=f"サーバーが見つかりません: {name}")

    _cleanup_old_jobs()
    job_id = str(uuid.uuid4())
    job = DeployJob(job_id=job_id, server_name=name, status="pending")
    with _jobs_lock:
        _jobs[job_id] = job

    def _run_stop() -> None:
        _set_job_status(job_id, "running")
        log_fn = lambda msg: _append_log(job_id, msg)
        try:
            deployer.stop(name, log_fn)
            _set_job_status(job_id, "success")
        except Exception as e:
            _set_job_status(job_id, "error", str(e))

    threading.Thread(target=_run_stop, daemon=True).start()

    with _jobs_lock:
        return _jobs[job_id]


# ==============================================================================
# サーバー再起動
# ==============================================================================
@app.post("/api/servers/{name}/restart", status_code=202)
def restart_server(name: str) -> DeployJob:
    """指定サーバーを再起動する。"""
    if not registry.exists(name):
        raise HTTPException(status_code=404, detail=f"サーバーが見つかりません: {name}")

    _cleanup_old_jobs()
    job_id = str(uuid.uuid4())
    job = DeployJob(job_id=job_id, server_name=name, status="pending")
    with _jobs_lock:
        _jobs[job_id] = job

    def _run_restart() -> None:
        _set_job_status(job_id, "running")
        log_fn = lambda msg: _append_log(job_id, msg)
        try:
            deployer.restart(name, log_fn)
            _set_job_status(job_id, "success")
        except Exception as e:
            _set_job_status(job_id, "error", str(e))

    threading.Thread(target=_run_restart, daemon=True).start()

    with _jobs_lock:
        return _jobs[job_id]


# ==============================================================================
# サーバー更新 (GitHub の最新コミットで再ビルド)
# ==============================================================================
@app.post("/api/servers/{name}/update", status_code=202)
def update_server(name: str) -> DeployJob:
    """指定サーバーを GitHub の最新コミットで再ビルド・再起動する。"""
    if not registry.exists(name):
        raise HTTPException(status_code=404, detail=f"サーバーが見つかりません: {name}")

    _cleanup_old_jobs()
    job_id = str(uuid.uuid4())
    job = DeployJob(job_id=job_id, server_name=name, status="pending")
    with _jobs_lock:
        _jobs[job_id] = job

    def _run_update() -> None:
        _set_job_status(job_id, "running")
        log_fn = lambda msg: _append_log(job_id, msg)
        try:
            deployer.update(name, log_fn)
            _set_job_status(job_id, "success")
        except Exception as e:
            rec = registry.get(name)
            if rec:
                rec.status = "error"
                rec.error_message = f"更新失敗: {e}"
                registry.upsert(rec)
            _set_job_status(job_id, "error", str(e))

    threading.Thread(target=_run_update, daemon=True).start()

    with _jobs_lock:
        return _jobs[job_id]


# ==============================================================================
# Dify 接続・再接続
# ==============================================================================
@app.post("/api/servers/{name}/dify-connect", status_code=202)
def dify_connect_server(name: str) -> DeployJob:
    """指定サーバーを Dify に登録（または再登録）する。"""
    if not registry.exists(name):
        raise HTTPException(status_code=404, detail=f"サーバーが見つかりません: {name}")

    _cleanup_old_jobs()
    job_id = str(uuid.uuid4())
    job = DeployJob(job_id=job_id, server_name=name, status="pending")
    with _jobs_lock:
        _jobs[job_id] = job

    def _run_dify_connect() -> None:
        _set_job_status(job_id, "running")
        log_fn = lambda msg: _append_log(job_id, msg)
        try:
            deployer.dify_connect(name, log_fn)
            _set_job_status(job_id, "success")
        except Exception as e:
            _set_job_status(job_id, "error", str(e))

    threading.Thread(target=_run_dify_connect, daemon=True).start()

    with _jobs_lock:
        return _jobs[job_id]


# ==============================================================================
# 全サーバーの自動更新チェック
# ==============================================================================
@app.post("/api/servers/update-check", status_code=202)
def update_check_all() -> DeployJob:
    """auto_update が有効な全サーバーの更新をチェックし、更新があれば再デプロイする。"""
    _cleanup_old_jobs()
    job_id = str(uuid.uuid4())
    job = DeployJob(job_id=job_id, server_name="(update-check)", status="pending")
    with _jobs_lock:
        _jobs[job_id] = job

    def _run_check() -> None:
        _set_job_status(job_id, "running")
        log_fn = lambda msg: _append_log(job_id, msg)
        try:
            updated = deployer.check_and_update_all(log_fn)
            log_fn(f"更新されたサーバー: {updated}" if updated else "更新なし")
            _set_job_status(job_id, "success")
        except Exception as e:
            _set_job_status(job_id, "error", str(e))

    threading.Thread(target=_run_check, daemon=True).start()

    with _jobs_lock:
        return _jobs[job_id]


# ==============================================================================
# ジョブ状態・ログ
# ==============================================================================
@app.get("/api/jobs/{job_id}", response_model=DeployJob)
def get_job(job_id: str) -> DeployJob:
    """ジョブの現在の状態を返す。"""
    return _get_job(job_id)


@app.get("/api/jobs/{job_id}/logs", response_model=LogsResponse)
def get_job_logs(
    job_id: str,
    offset: int = Query(0, ge=0, description="取得開始インデックス"),
) -> LogsResponse:
    """
    ジョブのログを offset から取得する。
    Streamlit 側でポーリングして使う。
    """
    job = _get_job(job_id)
    with _jobs_lock:
        all_logs = list(job.logs)
        status = job.status

    new_logs = all_logs[offset:]
    return LogsResponse(
        job_id=job_id,
        status=status,
        logs=new_logs,
        total=len(all_logs),
    )


# ==============================================================================
# CLI/Library ツール実行
# ==============================================================================
@app.post("/api/cli/run", response_model=CliRunResponse)
async def run_cli_tool(req: CliRunRequest) -> CliRunResponse:
    """登録済み CLI/Library ツールを実行する。

    子プロセスで隔離実行し、タイムアウト・同時実行制限で
    Registry 本体への影響を防ぐ。
    """
    # ツールの登録情報を取得
    record = registry.get(req.name)
    if not record:
        raise HTTPException(status_code=404, detail=f"ツールが見つかりません: {req.name}")
    if record.tool_type != "cli_library":
        raise HTTPException(
            status_code=400,
            detail=f"ツール '{req.name}' は cli_library ではありません (tool_type={record.tool_type})",
        )

    # インストール
    install_cmd = (
        record.cli_execution.get("install_command", "")
        or record.install_command
    )
    install_message = ""
    if install_cmd:
        install_message = await cli_executor.ensure_installed(req.name, install_cmd)

    # 実行コマンドの決定
    if req.command:
        # リクエストで直接コマンドが指定された場合
        output = await cli_executor.execute(req.name, req.command)
    elif record.cli_execution.get("run_command"):
        # 登録時の run_command テンプレートを使用
        output = await cli_executor.execute_with_template(
            req.name, record.cli_execution["run_command"], req.args,
        )
    else:
        raise HTTPException(
            status_code=400,
            detail=f"実行コマンドが指定されていません。"
            f" request.command または cli_execution.run_command が必要です。",
        )

    success = not output.startswith("エラー") and not output.startswith("コマンドがタイムアウト")
    return CliRunResponse(
        name=req.name,
        success=success,
        output=output,
        install_message=install_message,
    )


# ==============================================================================
# ヘルスチェック
# ==============================================================================
@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "mcp-registry-api"}


# ==============================================================================
# 公開設定（UI がベース URL 等を取得するため）
# ==============================================================================
_CRUCIBLE_BASE_URL = os.environ.get("CRUCIBLE_BASE_URL", "http://127.0.0.1")


@app.get("/api/settings")
def get_settings() -> dict:
    """UI が表示に使う公開設定を返す。"""
    return {"base_url": _CRUCIBLE_BASE_URL}
