[English](README.md)

[![Tests & Coverage](https://github.com/kumagallium/Crucible/actions/workflows/test.yml/badge.svg)](https://github.com/kumagallium/Crucible/actions/workflows/test.yml)

# Crucible

> **チームの AI ツール棚 — サーバーをデプロイ、CLI ライブラリやスキルを登録・管理。**
> ビルド、デプロイ、管理をすべて一箇所で。

**Crucible** は 3 種類の AI ツールを管理するセルフホスト型プラットフォームです：

- **Servers** — GitHub URL からビルド・デプロイ。Docker で自動コンテナ化し、SSE エンドポイントとして公開。MCP サーバーにも対応
- **CLI / Libraries** — pip/npm パッケージを Docker なしで登録。インストールコマンドとメタデータをデプロイ済みサーバーと一緒に管理
- **Skills** — マークダウンベースの手順書やプロンプトテンプレートを登録。デプロイ不要の軽量エントリ

チームの共有ツール棚としても、個人のサンドボックスとしても使えます。Crucible はリポジトリの依存関係からツール種別を自動検出し、適切な登録パスに振り分けます。

## 特徴

- **3 層ツールモデル** — サーバー、CLI ライブラリ、スキルを一箇所で管理。種別ごとのフィルタリングと表示
- **CLI 実行エンジン** — 登録済み CLI/Library ツールを API 経由で直接実行（`POST /api/cli/run`）。プロセス分離・タイムアウト・同時実行制限で安全に動作
- **GitHub URL からビルド** — リポジトリ URL を貼るだけでサーバーを自動ビルド＆デプロイ。Dockerfile がなくても自動生成
- **軽量登録** — CLI ライブラリとスキルは Docker デプロイなしで即座に登録。メタデータとインストールコマンドのみ
- **プライベートリポジトリ対応** — プライベート GitHub リポジトリに対応。非公開のまま開発・デプロイ可能
- **ツール種別の自動検出** — 依存関係を検査してツール種別（MCP サーバー、CLI ライブラリ等）を自動分類
- **即座にイテレーション** — GitHub に push して再デプロイするだけ。コードから動作確認までのフィードバックループが最短に
- **読み取り専用ボリューム** — イメージに焼けないホスト側のデータ（カタログ・設定ファイル等）を `volumes` で deploy 先に渡せる。マウントは常に `:ro`。Docker socket や `/etc` などは拒否
- **自動更新** — `auto_update` を有効にすると、GitHub の新しいコミットを定期チェックして自動再デプロイ
- **stdio → SSE 自動変換** — stdio のみのサーバーも自動的に SSE エンドポイントとして公開
- **管理 UI** — 全ツールをダッシュボードで一覧管理。ステータス・種別でフィルタリング
- **セキュア＆セルフホスト** — すべてあなたのインフラ上で動作。Docker Socket Proxy で最小権限に制限

### スクリーンショット

<table>
  <tr>
    <td><b>サーバーダッシュボード</b></td>
    <td><b>サーバーカード</b></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/servers-dashboard.png" alt="サーバーダッシュボード" width="400" /></td>
    <td><img src="docs/screenshots/server-card-running.png" alt="サーバーカード" width="400" /></td>
  </tr>
  <tr>
    <td><b>e4m カタログインポート</b></td>
    <td><b>ガイド</b></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/catalog-import.png" alt="カタログインポート" width="400" /></td>
    <td><img src="docs/screenshots/guide.png" alt="ガイド" width="400" /></td>
  </tr>
</table>

## こんな方に

- **AI ツール開発者** — `git push` から数秒でサーバーを動かしたい方。パッケージ公開や Dockerfile 作成は不要
- **研究チーム・組織** — AI ツールの共有ライブラリを構築したい環境に。サーバーで重い自動化、CLI ツールで軽いユーティリティ、スキルで再利用可能なプロンプトを管理
- **GitHub で AI ツールを探している方** — サーバーでも pip パッケージでも、URL を貼るだけで登録・管理できる

> [詳しいユースケースとシナリオはウェブサイトをご覧ください](https://kumagallium.github.io/Crucible/)

## アーキテクチャ

```mermaid
graph TB
    subgraph Crucible [" "]
        UI["🖥️ UI<br/><i>Next.js</i>"]
        API["⚡ API<br/><i>FastAPI</i>"]
        Proxy["🔒 Socket Proxy<br/><i>Docker 操作</i>"]
        subgraph MCP ["Servers (Docker)"]
            MCP_A["MCP-A"]
            MCP_B["MCP-B"]
        end
        subgraph Light ["CLI/Lib & Skills (メタデータのみ)"]
            CLI_A["📦 CLI-A"]
            Skill_A["📝 Skill-A"]
        end
    end

    UI <--> API
    API --> Proxy
    API --> Light
    Proxy --> MCP_A
    Proxy --> MCP_B

    style Crucible fill:transparent,stroke:#4B7A52,stroke-width:2px,color:#2d4a32
    style UI fill:#e8f0f8,stroke:#5b8fb9,color:#2d4a6e
    style API fill:#edf5ee,stroke:#4B7A52,color:#2d4a32
    style Proxy fill:#f5f0e8,stroke:#c08b3e,color:#6b5a2e
    style MCP fill:transparent,stroke:#b8d4bb,stroke-width:1px,color:#3d6844
    style Light fill:transparent,stroke:#c4b8d4,stroke-width:1px,color:#5a4a6e
    style MCP_A fill:#f0f5ef,stroke:#b8d4bb,color:#3d6844
    style MCP_B fill:#f0f5ef,stroke:#b8d4bb,color:#3d6844
    style CLI_A fill:#f5f0e8,stroke:#c08b3e,color:#6b5a2e
    style Skill_A fill:#ede8f5,stroke:#8b7ab5,color:#4a3d6e
```

## クイックスタート

### 前提条件

- Docker & Docker Compose
- Git

### セットアップ

```bash
# 1. クローン
git clone https://github.com/kumagallium/Crucible.git
cd Crucible

# 2. セットアップスクリプトを実行（.env 自動生成 + git hooks 設定）
./setup.sh

# 3. 起動
docker compose up -d
```

#### Dify 連携を使う場合

同じホストで Dify を動かしている場合、自動ツール登録を有効にできます:

```bash
docker compose -f docker-compose.yml -f docker-compose.dify.yml up -d
```

### アクセス

- **UI**: http://127.0.0.1:8081
- **API**: http://127.0.0.1:8080

### 更新

```bash
git pull
docker compose up -d --build
```

起動のときと同じ `-f` を付けてください（`docker-compose.dify.yml` を使う場合など）。`setup-server.sh` で入れた場合は、`docker compose` に `sudo` を付けます。

## サーバーデプロイ

**Ubuntu 22.04 LTS** でテスト済み。セットアップスクリプトが Docker のインストール、セキュリティ強化、Crucible の起動を一括で行います。

```bash
git clone https://github.com/kumagallium/Crucible.git
cd Crucible
sudo bash setup-server.sh
```

### `setup-server.sh` が行うこと

| ステップ | 内容 |
|---------|------|
| Docker | Docker CE + Compose plugin をインストール |
| SSH | 鍵認証のみ、root ログイン禁止 |
| ファイアウォール (UFW) | インバウンド deny（SSH / 8080 / 8081 のみ許可） |
| fail2ban | SSH 5回失敗で24時間 BAN |
| Docker iptables | Socket Proxy への外部アクセスをブロック、UDP フラッド対策 |
| 自動更新 | セキュリティパッチを自動適用 |

### オプション

```bash
# SSH ポートを変更（本番環境では推奨）
SSH_PORT=<your-port> sudo bash setup-server.sh
```

## 環境変数

| 変数名 | デフォルト | 説明 |
|--------|-----------|------|
| `CRUCIBLE_HOST` | `127.0.0.1` | ポートバインド先 IP |
| `CRUCIBLE_API_PORT` | `8080` | API 公開ポート |
| `CRUCIBLE_UI_PORT` | `8081` | UI 公開ポート |
| `CRUCIBLE_BASE_URL` | `http://127.0.0.1` | サーバーの SSE ベース URL |
| `CRUCIBLE_CORS_ORIGINS` | *(localhost)* | CORS 許可オリジン（カンマ区切り） |
| `CRUCIBLE_ALLOWED_HOSTS` | *(なし)* | UI と API が追加で受け付けるホスト名（カンマ区切り） |
| `REGISTRY_API_KEY` | *(なし)* | API 認証キー |
| `TOKEN_ENCRYPTION_KEY` | *(なし)* | GitHub Token 暗号化キー |
| `AUTO_UPDATE_INTERVAL` | `3600` | 自動更新チェック間隔（秒、0 で無効化） |

詳細は [.env.example](.env.example) を参照してください。

## リモートアクセス（オプション）

別のマシンから Crucible にアクセスしたい場合は、環境変数でバインド先 IP を変更してください。

```env
# 例: VPN 経由でアクセスする場合
CRUCIBLE_HOST=10.0.0.1
CRUCIBLE_BASE_URL=http://10.0.0.1
CRUCIBLE_CORS_ORIGINS=http://10.0.0.1:8081,http://localhost:8081
```

UI にログインはなく、中継する要求には UI が API キーを付けます。ポートに届く人はだれでも Registry を使えるので、VPN のアドレスに割り当て、公開のアドレスや `0.0.0.0` にはしないでください。別のマシン 1 台から UI を開くだけなら、`CRUCIBLE_HOST` は既定のまま、SSH のトンネルを使えます。`ssh -L 8081:127.0.0.1:8081 <サーバー>` を実行して、`http://localhost:8081` を開きます。

UI と API は、次の名前あての要求にだけ答えます。ほかの名前には `403 Host not allowed` を返します。

- `localhost`・`127.0.0.1`・`[::1]`
- `CRUCIBLE_HOST` と `CRUCIBLE_BASE_URL` のホスト（`0.0.0.0` は数えません）
- `CRUCIBLE_ALLOWED_HOSTS` に書いた名前（そのままの名前。`*` は使えません）
- ほかのコンテナから（API だけ）: ポート 8000 の `api`・`crucible-api`・`mcp-registry-api`

API は、正しい `X-API-Key` が付いた要求なら、どの名前あてでも受けます。鍵を使うプログラムのために設定を足す必要はありません。これが当てはまるのは 16 文字以上の鍵です。`.env.example` の見本の値は、だれでも読めるので含みません。

| こういうとき | すること |
|------------|---------|
| 別の名前や IP で UI を開く | その名前を `CRUCIBLE_ALLOWED_HOSTS` に足す |
| 手前にリバースプロキシを置く | 公開する名前を `CRUCIBLE_ALLOWED_HOSTS` に足し、`Host` をポートも含めてそのまま渡す（nginx では `proxy_set_header Host $http_host;`）。そのまま渡さないと、UI が開かないか、開いてもボタンが効かない。名前の確認も効かないことがある |
| スクリプトやコマンドから使う | `X-API-Key` を付けて API を呼ぶ（UI が変更を受け付けるのは自分の画面からだけ） |
| 別のオリジンの画面から API を呼ぶ | そのオリジンを `CRUCIBLE_CORS_ORIGINS` に書く |
| 自分で書いた compose を使う | `CRUCIBLE_HOST`・`CRUCIBLE_BASE_URL`・`CRUCIBLE_ALLOWED_HOSTS` を、UI と API の両方のコンテナに渡す |
| `REGISTRY_API_KEY` を設定していない、または短い鍵や見本の値を使っている | API を呼ぶときの名前（`host.docker.internal` や、上の 3 つと違うサービス名など）を `CRUCIBLE_ALLOWED_HOSTS` に足し、本文は `application/json` で送る。`CRUCIBLE_CORS_ORIGINS=*` が効くのは読み取りだけ。UI の `API_BASE_URL` の名前が抜けていると、UI の一覧が空になる |

`.env` を変えたら、起動のときと同じ `-f` を付けて `docker compose up -d` で反映します（`restart` では前の値のままです）。断られた理由は `docker compose logs ui api` で見られます。

ローカルで利用する場合（デフォルト）は設定不要です。

## クライアントからの接続

Crucible にデプロイしたサーバーは SSE エンドポイント経由で接続できます。CLI/Library と Skill はメタデータのみの登録で、エンドポイントは公開されません。

### Claude Code

```bash
claude mcp add --transport sse <サーバー名> http://<host>:<port>/sse
```

### Cursor / Windsurf

設定画面から SSE URL を追加するだけで接続できます。

### Claude Desktop

Claude Desktop は SSE に直接対応していないため、[mcp-remote](https://www.npmjs.com/package/mcp-remote) を使って stdio-SSE 変換を行います。詳しくは UI の **Guide** タブを参照してください。

## Integrations（オプション）

### Dify

Crucible はデプロイしたサーバーを Dify にツールとして自動登録できます。
`.env` に `DIFY_EMAIL` と `DIFY_PASSWORD` を設定して有効化してください。

## 技術スタック

| 要素 | 技術 |
|------|------|
| API | Python / FastAPI |
| UI | TypeScript / Next.js / shadcn/ui |
| コンテナ管理 | Docker / Docker Socket Proxy |
| MCP SDK | `@modelcontextprotocol/sdk` / `mcp` (Python) |

## ドキュメント & ウェブサイト

- [ウェブサイト（詳細なユースケース）](https://kumagallium.github.io/Crucible/)

## 関連プロジェクト

Crucible はエコシステムの一部として機能します：

```mermaid
graph LR
    Registry["🔧 <b>Crucible</b><br/><i>AI ツール管理・<br/>デプロイ・実行</i>"]
    Graphium["📝 <b>Graphium</b><br/><i>プロヴェナンス<br/>追跡エディタ</i>"]

    Registry -- "ツール検出<br/>+ CLI 実行" --> Graphium

    style Registry fill:#edf5ee,stroke:#4B7A52,stroke-width:2px,color:#2d4a32
    style Graphium fill:#e8f0f8,stroke:#5b8fb9,stroke-width:2px,color:#2d4a6e
```

| リポジトリ | 役割 | リンク |
|-----------|------|--------|
| **Crucible** | AI ツール管理・デプロイ・実行 | *(このリポジトリ)* |
| **Graphium** | PROV-DM プロヴェナンス追跡エディタ | [kumagallium/Graphium](https://github.com/kumagallium/Graphium) |

Crucible が AI ツール（サーバー、CLI ライブラリ、スキル）の管理と実行を担い、Graphium がツール検出・CLI 実行の API を通じて連携しながら、プロヴェナンス追跡付きの AI エディタを提供します。

## ライセンス

[MIT License](LICENSE)
