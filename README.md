[日本語](README.ja.md)

[![Tests & Coverage](https://github.com/kumagallium/Crucible/actions/workflows/test.yml/badge.svg)](https://github.com/kumagallium/Crucible/actions/workflows/test.yml)

# Crucible

> **Your team's AI tool shelf — deploy servers, register CLI libraries and skills.**
> Build, deploy, and manage all your AI tools in one place.

**Crucible** is a self-hosted platform that manages three types of AI tools:

- **Servers** — Build and deploy from GitHub URLs. Automatically containerized with Docker and exposed as SSE endpoints. Supports MCP servers out of the box.
- **CLI / Libraries** — Register pip/npm packages without Docker. Track install commands and metadata alongside your deployed servers.
- **Skills** — Register markdown-based prompts and procedures. Lightweight entries that require no deployment.

Use it as your team's shared tool shelf or as a personal sandbox. Crucible auto-detects the tool type from repository dependencies and routes it to the appropriate registration path.

## Key Features

- **Three-layer tool model** — Manage servers, CLI libraries, and skills in one place with type-aware filtering and display.
- **CLI execution engine** — Run registered CLI/Library tools directly via API (`POST /api/cli/run`). Process-isolated with timeouts and concurrency limits.
- **Build from any GitHub URL** — Paste a repository URL and Crucible builds and deploys servers automatically. Dockerfile auto-generated if missing.
- **Lightweight registration** — CLI libraries and skills are registered instantly without Docker deployment. Just metadata and install commands.
- **Private repository support** — Works with private GitHub repositories. Develop behind closed doors and deploy without ever making them public.
- **Auto-detect tool type** — Crucible inspects dependencies to classify tools automatically (MCP servers, CLI libraries, etc.).
- **Instant iteration** — Push to GitHub, redeploy from Crucible. The feedback loop from code to running server is as short as it gets.
- **Read-only volumes** — Hand a deployed server host paths it cannot bake into its image (catalogs, config, credentials-free data) with `volumes`. Always mounted `:ro`, and paths like the Docker socket or `/etc` are refused.
- **Auto-update** — Enable `auto_update` on a server and Crucible will periodically check its GitHub repository for new commits and redeploy automatically.
- **Automatic stdio → SSE** — stdio-only servers are automatically exposed as SSE endpoints.
- **Management UI** — See all your tools in one dashboard. Filter by status and type. Start, stop, remove — keep your environment clean.
- **Secure & self-hosted** — Runs entirely on your infrastructure. Docker Socket Proxy limits Docker operations to minimum privileges.

### Screenshots

<table>
  <tr>
    <td><b>Server dashboard</b></td>
    <td><b>Server card</b></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/servers-dashboard.png" alt="Server dashboard" width="400" /></td>
    <td><img src="docs/screenshots/server-card-running.png" alt="Server card" width="400" /></td>
  </tr>
  <tr>
    <td><b>e4m catalog import</b></td>
    <td><b>Guide</b></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/catalog-import.png" alt="Catalog import" width="400" /></td>
    <td><img src="docs/screenshots/guide.png" alt="Guide" width="400" /></td>
  </tr>
</table>

## Who is Crucible for?

- **AI tool developers** who want to go from `git push` to a running server in seconds — without publishing packages or writing Dockerfiles first.
- **Research teams and organizations** building a shared library of AI tools — servers for heavy automation, CLI tools for quick utilities, skills for reusable prompts.
- **Anyone exploring GitHub** for AI tools — paste the URL and register it, whether it's a server, a pip package, or something in between.

> [See detailed use cases and scenarios on our website](https://kumagallium.github.io/Crucible/)

## Architecture

```mermaid
graph TB
    subgraph Crucible [" "]
        UI["🖥️ UI<br/><i>Next.js</i>"]
        API["⚡ API<br/><i>FastAPI</i>"]
        Proxy["🔒 Socket Proxy<br/><i>Docker ops</i>"]
        subgraph MCP ["Servers (Docker)"]
            MCP_A["MCP-A"]
            MCP_B["MCP-B"]
        end
        subgraph Light ["CLI/Lib & Skills (metadata only)"]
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

## Quick Start

### Prerequisites

- Docker & Docker Compose
- Git

### Setup

```bash
# 1. Clone
git clone https://github.com/kumagallium/Crucible.git
cd Crucible

# 2. Run setup script (generates .env with auto-generated keys, configures git hooks)
./setup.sh

# 3. Start
docker compose up -d
```

#### With Dify integration

If you run Dify on the same host and want automatic tool registration:

```bash
docker compose -f docker-compose.yml -f docker-compose.dify.yml up -d
```

### Access

- **UI**: http://127.0.0.1:8081
- **API**: http://127.0.0.1:8080

### Updating

```bash
git pull
docker compose up -d --build
```

Use the same `-f` options as when you start it, for example with `docker-compose.dify.yml`. If you installed with `setup-server.sh`, run `docker compose` with `sudo`.

## Server Deployment

Tested on **Ubuntu 22.04 LTS**. The setup script installs Docker, configures security hardening, and starts Crucible.

```bash
git clone https://github.com/kumagallium/Crucible.git
cd Crucible
sudo bash setup-server.sh
```

### What `setup-server.sh` does

| Step | Description |
|------|-------------|
| Docker | Installs Docker CE + Compose plugin |
| SSH | Key-only auth, root login disabled |
| Firewall (UFW) | Inbound deny (SSH / 8080 / 8081 only), outbound allowlist |
| fail2ban | Auto-ban after 5 failed SSH attempts (24h) |
| Docker iptables | Blocks external access to Socket Proxy, UDP flood protection |
| Auto-update | Unattended security patches |

### Options

```bash
# Change SSH port (recommended for production)
SSH_PORT=<your-port> sudo bash setup-server.sh
```

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `CRUCIBLE_HOST` | `127.0.0.1` | IP address to bind ports to |
| `CRUCIBLE_API_PORT` | `8080` | API port |
| `CRUCIBLE_UI_PORT` | `8081` | UI port |
| `CRUCIBLE_BASE_URL` | `http://127.0.0.1` | Base URL for server SSE endpoints |
| `CRUCIBLE_CORS_ORIGINS` | *(localhost)* | Allowed CORS origins (comma-separated) |
| `CRUCIBLE_ALLOWED_HOSTS` | *(none)* | Additional host names the UI and API answer to (comma-separated) |
| `REGISTRY_API_KEY` | *(none)* | API authentication key |
| `TOKEN_ENCRYPTION_KEY` | *(none)* | Encryption key for GitHub tokens |
| `AUTO_UPDATE_INTERVAL` | `3600` | Auto-update check interval in seconds (0 to disable) |

See [.env.example](.env.example) for details.

## Remote Access (Optional)

To access Crucible from another machine, update the bind address in your environment variables:

```env
# Example: access via VPN
CRUCIBLE_HOST=10.0.0.1
CRUCIBLE_BASE_URL=http://10.0.0.1
CRUCIBLE_CORS_ORIGINS=http://10.0.0.1:8081,http://localhost:8081
```

The UI has no login, and it adds the API key to the requests it passes on. Anyone who can reach its port can use the Registry, so bind it to a VPN address, never to a public address or `0.0.0.0`. If you only want to open the UI from one other machine, leave `CRUCIBLE_HOST` at its default and use an SSH tunnel: run `ssh -L 8081:127.0.0.1:8081 <server>`, then open `http://localhost:8081`.

The UI and API answer requests addressed to the names below, and refuse all others with `403 Host not allowed`:

- `localhost`, `127.0.0.1` and `[::1]`
- the hosts in `CRUCIBLE_HOST` and `CRUCIBLE_BASE_URL` (`0.0.0.0` does not count)
- the names in `CRUCIBLE_ALLOWED_HOSTS` (exact names, no wildcards)
- from other containers, API only: `api`, `crucible-api` and `mcp-registry-api` on port 8000

Requests to the API that carry the right `X-API-Key` are accepted under any name, so programs that use the key need no extra setting. This holds for keys of at least 16 characters, and not for the example value in `.env.example`, which anyone can read.

| If you… | Then… |
|---------|-------|
| open the UI under another name or address | add that name to `CRUCIBLE_ALLOWED_HOSTS` |
| put a reverse proxy in front | add its public name to `CRUCIBLE_ALLOWED_HOSTS`, and have it pass the `Host` header through unchanged, including the port (in nginx: `proxy_set_header Host $http_host;`). Otherwise the UI does not open, or it opens but its buttons do nothing, and the check on the name may not protect you |
| use scripts or the command line | call the API with `X-API-Key`; the UI accepts changes from its own pages only |
| call the API from a page on another origin | list that exact origin in `CRUCIBLE_CORS_ORIGINS` |
| use your own compose file | pass `CRUCIBLE_HOST`, `CRUCIBLE_BASE_URL` and `CRUCIBLE_ALLOWED_HOSTS` to both the UI and the API container |
| run without `REGISTRY_API_KEY`, or with a short key or the example value | add the names used to call the API to `CRUCIBLE_ALLOWED_HOSTS` (such as `host.docker.internal`, or a service name other than the three above), and send bodies as `application/json`. `CRUCIBLE_CORS_ORIGINS=*` allows reading only. If the name in the UI's `API_BASE_URL` is missing, the UI shows an empty list |

Apply changes to `.env` with `docker compose up -d` and the `-f` options you start it with (`restart` keeps the old values). When a request is refused, `docker compose logs ui api` shows the reason.

No configuration is needed for local-only use (default).

## Connecting from Clients

Servers deployed on Crucible are accessible via SSE endpoints. CLI/Library and Skill entries are metadata-only and don't expose endpoints.

### Claude Code

```bash
claude mcp add --transport sse <server-name> http://<host>:<port>/sse
```

### Cursor / Windsurf

Add the SSE URL from the settings screen.

### Claude Desktop

Claude Desktop does not natively support SSE. Use [mcp-remote](https://www.npmjs.com/package/mcp-remote) for stdio-to-SSE bridging. See the **Guide** tab in the UI for details.

## Integrations (Optional)

### Dify

Crucible can automatically register deployed servers as tools in Dify.
Set `DIFY_EMAIL` and `DIFY_PASSWORD` in your `.env` to enable.

## Tech Stack

| Component | Technology |
|-----------|------------|
| API | Python / FastAPI |
| UI | TypeScript / Next.js / shadcn/ui |
| Container management | Docker / Docker Socket Proxy |
| MCP SDK | `@modelcontextprotocol/sdk` / `mcp` (Python) |

## Documentation & Website

- [Website (detailed use cases)](https://kumagallium.github.io/Crucible/)

## Related Projects

Crucible is part of a broader ecosystem:

```mermaid
graph LR
    Registry["🔧 <b>Crucible</b><br/><i>AI tool management,<br/>deployment & execution</i>"]
    Graphium["📝 <b>Graphium</b><br/><i>Provenance<br/>tracking editor</i>"]

    Registry -- "tool discovery<br/>+ CLI execution" --> Graphium

    style Registry fill:#edf5ee,stroke:#4B7A52,stroke-width:2px,color:#2d4a32
    style Graphium fill:#e8f0f8,stroke:#5b8fb9,stroke-width:2px,color:#2d4a6e
```

| Repository | Role | Link |
|------------|------|------|
| **Crucible** | AI tool management, deployment & execution | *(this repo)* |
| **Graphium** | PROV-DM provenance tracking editor | [kumagallium/Graphium](https://github.com/kumagallium/Graphium) |

Crucible manages and executes AI tools (servers, CLI libraries, skills). Graphium connects to Crucible for tool discovery and execution, while providing a provenance-tracking editor with built-in AI capabilities.

## License

[MIT License](LICENSE)
