---
name: run-full-stack
description: Start or stop the Ground Control backend API and frontend dev server together via Docker Compose, using .dev/full-stack.yml. Use when asked to run/start/launch "both back and front", "the full stack", or "everything" for local development.
---

# Run Full Stack (Backend + Frontend)

Starts the whole local dev stack with a single Docker Compose command — backend API,
PostgreSQL, Keycloak, observability (Grafana/Prometheus/Loki/Tempo), and the frontend dev
server with hot-reload — via `.dev/full-stack.yml`, which `include`s `.dev/app.yml` (backend)
and `../front/.dev/app.dev.yml` (frontend).

## Prerequisites

- Docker Desktop (or Docker Engine + Compose v2) running.
- The frontend repo checked out as a sibling directory of this one: `../front`.
- No other instance of the backend-only stack already running (same `container_name`s would
  conflict) — check with `docker compose ls` and `docker compose -f .dev/app.yml down` first
  if needed.
- Windows (Git Bash) only: `SSL_CERT_FILE` must point to a real CA bundle, since the Linux
  default doesn't exist:
  ```bash
  export SSL_CERT_FILE="C:\Program Files\Git\usr\ssl\certs\ca-bundle.crt"
  ```

## Start

From the backend repo root, start detached so the step below can run right after:

```bash
docker compose -f .dev/full-stack.yml up --build -d
```

| Service | URL |
|---|---|
| API / Swagger | `http://localhost:8000/docs` |
| Frontend (hot-reload) | `http://localhost:3000` |
| Keycloak admin console | `http://localhost:9080` (`admin` / `admin`) |
| Grafana | `http://localhost:3001` |

Follow logs: `docker compose -f .dev/full-stack.yml logs -f`.

## Create the example project (step, plugins, video task)

Always do this right after the stack is up — it's part of this skill, not a
separate manual step. It populates the example project from `.dev/exemple/`
— one "span" step with two `listitems` plugins (and their children), one video
task, mirroring `../develop/project-configuration/toolbox-ia-transcription-summary`.

Needs a video file named `demo.mp4` in `front/videos/` first.

**Default method — run inside the already-built backend image** (no local
Python/uv needed, and avoids any local network/proxy restrictions entirely
since the image's own dependencies are already installed). Image name is
`ground-control-full-stack-app` after `full-stack.yml`, or
`ground-control-app` after `app.yml` alone:

```bash
docker run --rm -v "$(pwd)/.dev/exemple:/exemple:ro" --network host \
  --entrypoint /app/.venv/bin/python ground-control-full-stack-app \
  /exemple/create_example.py --replace --activate
```

On Windows Git Bash, MSYS path conversion mangles `-v`/`--entrypoint` paths —
disable it and use a `//c/...`-style absolute path instead:

```bash
MSYS_NO_PATHCONV=1 docker run --rm \
  -v "//c/Users/<you>/projects/backend/.dev/exemple:/exemple:ro" --network host \
  --entrypoint /app/.venv/bin/python ground-control-full-stack-app \
  /exemple/create_example.py --replace --activate
```

Only try `uv run .dev/exemple/create_example.py --replace --activate` directly
if you have a local Python/uv with working TLS to PyPI — behind a restrictive
corporate proxy this reliably fails with `invalid peer certificate:
UnknownIssuer` while resolving dependencies, so default to the Docker method
above rather than troubleshooting it first.

By default the task points to `http://localhost/videos/demo.mp4`, served by
the frontend's Nginx+VOD stack — **not** part of `full-stack.yml` (which only
runs the Nuxt dev server, `front/.dev/app.dev.yml`). Start it separately:

```bash
docker compose -f ../front/.dev/app.yml up -d --build
```

If that Nginx+VOD build fails with a TLS error (`curl: TLS connect error`
downloading nginx.org / cloning `nginx-vod-module`) — can happen behind a
restrictive corporate proxy, since unlike the backend's Dockerfile it doesn't
mount a CA bundle — fall back to a plain `nginx:alpine` container serving the
file with range support, and point the script at it instead:

```bash
MSYS_NO_PATHCONV=1 docker run -d --rm --name demo-video-server -p 8099:8099 \
  -v "//c/Users/<you>/projects/front/videos:/videos:ro" nginx:alpine \
  sh -c 'printf "events{}\nhttp{include /etc/nginx/mime.types;server{listen 8099;location /videos/{alias /videos/;mp4;add_header Access-Control-Allow-Origin * always;}}}" > /etc/nginx/nginx.conf && nginx -g "daemon off;"'

MSYS_NO_PATHCONV=1 docker run --rm \
  -v "//c/Users/<you>/projects/backend/.dev/exemple:/exemple:ro" --network host \
  --entrypoint /app/.venv/bin/python ground-control-full-stack-app \
  /exemple/create_example.py --replace --activate \
  --video-base-url http://localhost:8099/videos
```

On Windows Git Bash, always use `MSYS_NO_PATHCONV=1` with a `//c/...` path for
every `docker run -v ...` here, not just the example-project one — without it,
`-v` paths starting with `/` silently get rewritten to a Git-install path
(e.g. `/videos:ro` → `C:\Program Files\Git\videos;ro`), the bind mount ends up
empty, and Nginx returns `404` with no obvious error. Verify the mount worked
before moving on: `MSYS_NO_PATHCONV=1 docker exec demo-video-server ls /videos/`
should list `demo.mp4`.

The script prints the project URL to open in the frontend to check the task.
See `.dev/exemple/create_example.py`'s docstring for all options
(`--video <filename>`, `--video-base-url`, `--email`, ...).

## Stop

```bash
docker compose -f .dev/full-stack.yml down
```

## Notes

- The frontend has hot-reload (source bind-mounted); the backend doesn't — rebuild after backend
  code changes (`docker compose -f .dev/full-stack.yml up -d --build app`).
- See `docs/developer-guide.md` ("Run the whole stack, backend + frontend") and the root
  `README.md` ("Running with Docker") for the full write-up.
