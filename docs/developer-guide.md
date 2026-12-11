# INA Ground Control API Developer Guide

- [Quick Start with Docker Only](#quick-start-with-docker-only)
- [Creating an Example Project](#creating-an-example-project)
- [Local Python Setup](#local-python-setup)
- [Plugin Secret Encryption](#plugin-secret-encryption)
- [Troubleshooting](#troubleshooting)

## Quick Start with Docker Only

You can run the backend API with **only Docker** (Docker Engine or Docker Desktop with Compose v2) —
no Python, uv or npm needed on your machine. The application is built inside the image, and the
container applies the database migrations before starting the server.

**Using Claude Code?** Skip the manual steps below — run the `run-full-stack`
skill (type `/run-full-stack`) and it does all of it for you: starts the full
stack (backend + frontend) and creates the example project with its video
task, applying the Windows/proxy workarounds automatically. See
`.claude/skills/run-full-stack/SKILL.md` for what it runs under the hood.

### 1. (Optional) Set the plugin encryption key

Required only to create plugins with a `client_secret`. Generate a key without Python:

```bash
echo "GC_SECRET_ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')" > .dev/.env
```

`.dev/.env` is read automatically by Docker Compose and is git-ignored — never commit it.

### 2. Start the stack

```bash
docker compose -f .dev/app.yml up -d --build
```

Ports 8000, 5432 and 9080 must be free (stop any local `uvicorn` first).
This starts the API, PostgreSQL, Keycloak (with the `ground_control` realm imported) and the
observability stack. The local admin user (`admin@localhost.com`) is created by the migrations.

| Service | URL |
|---|---|
| API / Swagger | `http://localhost:8000/docs` |
| Keycloak admin console | `http://localhost:9080` (`admin` / `admin`) |
| Grafana | `http://localhost:3001` |

Follow the logs with `docker compose -f .dev/app.yml logs -f app`, and stop everything with
`docker compose -f .dev/app.yml down`.

If the image build fails with a certificate error, see
[TLS and CA certificate errors](#tls-and-ca-certificate-errors).

### 3. (Optional) Run the whole stack, backend + frontend

`.dev/full-stack.yml` includes `app.yml` plus the
[frontend](https://github.com/ina-foss/ground-control-frontend)'s own dev compose file
(`front/.dev/app.dev.yml`), so both start together with a single command:

```bash
docker compose -f .dev/full-stack.yml up --build -d
```

This assumes the frontend repo is checked out as a sibling directory of this one (`../front`).
It starts everything from step 2 above, plus the frontend dev server with hot-reload on
`http://localhost:3000`. Stop it the same way: `docker compose -f .dev/full-stack.yml down`.

Once the stack is up, you can populate it with a demonstration project: see
[Creating an Example Project](#creating-an-example-project).

### Limitations

- **No hot reload (backend)**: the source code is copied into the image. Rebuild after each change
  (`docker compose -f .dev/app.yml up -d --build app`).
- **Tests, linting and new migrations** (`alembic revision`) still require the local Python setup
  described below.

---

## Creating an Example Project

`.dev/exemple/` contains a ready-to-use demonstration project and the script that creates it,
`create_example.py`. The script only depends on `requests` and authenticates directly against
the local Keycloak, so it works on any fresh local stack.

The example project is made of:

- one **span** step: the evaluation of an AI-generated summary of a video transcript;
- two `listitems` plugins with their child plugins (structure errors on segments, content
  errors on words);
- one task pointing to a local MP4 video.

### Prerequisites

- The backend stack is running (see [Quick Start with Docker Only](#quick-start-with-docker-only)).
- A video file named `demo.mp4` is in the frontend's `videos/` folder (or pass `--video <filename>`).
- The frontend's Nginx+VOD stack is running and serves that folder on `http://localhost/videos`
  (see the
  [frontend developer guide](https://github.com/ina-foss/ground-control-frontend/blob/main/.docs/developer-guide.md#video-content-management)):

  ```bash
  docker compose -f ../front/.dev/app.yml up -d --build
  ```

### Create the project

Run the script inside the already-built backend image — no local Python/uv needed. The image
is named `ground-control-full-stack-app` after `full-stack.yml`, or `ground-control-app` after
`app.yml` alone:

```bash
docker run --rm -v "$(pwd)/.dev/exemple:/exemple:ro" --network host \
  --entrypoint /app/.venv/bin/python ground-control-full-stack-app \
  /exemple/create_example.py --replace --activate
```

Or, with the [local Python setup](#local-python-setup):

```bash
uv run .dev/exemple/create_example.py --replace --activate
```

The script prints the URL of the created project (`http://localhost:3000/projects/<id>`): open
it in the frontend to check that the task plays in the annotation interface.

If the command fails with a certificate error, or on Windows Git Bash, see
[Troubleshooting](#troubleshooting).

### Options

| Option | Default | Description |
|---|---|---|
| `--replace` | off | Delete the projects of `--email` that have the same title before creating the new one |
| `--activate` | off | Activate the created tasks |
| `--video <filename>` | filename declared in each `data/*.json` | Video file used for every task |
| `--video-base-url` | `http://localhost/videos` | Base URL the video files are served from |
| `--api-base-url` | `http://localhost:8000` | Ground Control API URL |
| `--sso-base-url` | `http://localhost:9080` | Keycloak URL |
| `--realm` | `ground_control` | Keycloak realm |
| `--client-id` | `web_app` | Keycloak client used to log in |
| `--email` / `--password` | `admin@localhost.com` / `admin` | Account that creates the project |

The local admin (`admin@localhost.com`) is seeded by the Alembic migrations with the full
`ADMIN_ROLES` set (project, task, plugin, annotation and access-control permissions), so the
defaults work out of the box on a fresh stack.

### Adapting the example

The script creates whatever the folder describes, so you can edit it or add steps to build your
own example:

```
.dev/exemple/
├── create_example.py
├── project.json                 # the project (title, description, ...)
└── <step-folder>/               # one folder per step
    ├── step.json                # the step (title, annotation type, settings, ...)
    ├── <plugin>.json            # one file per plugin, children included
    └── data/
        └── <task>.json          # one file per task (asset + pre-annotation data)
```

---

## Local Python Setup

### Prerequisites

- Python 3.11 or higher
- [UV package manager](https://docs.astral.sh/uv/) (installed and configured for this project)
- PostgreSQL database server
- Git for version control

### Initial Setup

```shell script
# Clone the repository
git clone https://github.com/ina-foss/ground-control-backend.git

cd ground-control-backend

# Install uv (if not already installed)
curl -LsSf https://astral.sh/uv/install.sh | sh
```

This project uses **uv** as the primary package manager. Key commands:

```shell script
# Install dependencies
uv sync

# Install with development dependencies
uv sync --group dev

# Example:  Add a new dependency
uv add requests

# Add a development dependency
uv add --group dev pytest

# Update dependencies
uv lock --upgrade
```

### Installation

Install dependencies including development tools:

```bash
uv sync
```

This will install all project dependencies plus development tools like pytest, black, isort, and pylint.

### Environment Setup

Copy the example environment file and configure your local settings:

```bash
cp .env.local.example .env.local
```

Edit `.env.local` with your database credentials and other configuration values. See
the [Configuration section in README.md](../README.md#configuration) for available options.

### Docker Services

Start the development stack:

```bash
  docker compose -f .dev/app.yml up -d
```

Stop the development stack:

```bash
  docker compose -f .dev/app.yml down
```

### Running the Application

Start the development server:

```bash
# Apply database migrations
uv run alembic upgrade head

# Start the development server with hot reload
uv run uvicorn ina_ground_control.main:app --reload --host 0.0.0.0 --port 8000
```

**Note:** If you're behind a proxy or facing connection issues, see
[Troubleshooting](#troubleshooting).

The API will be available at:

- **API**: `http://localhost:8000`
- **Interactive Docs**: `http://localhost:8000/docs`
- **OpenAPI Schema**: `http://localhost:8000/docs/openapi.json`

### Testing

Run the complete test suite:

```bash
uv run pytest
```

Run tests with coverage report:

```bash
uv run pytest --cov=ina_ground_control --cov-report=html --cov-report=term-missing
```

Run specific test categories:

```bash
# Unit tests only
uv run pytest -m unit
```

Coverage reports will be generated in `htmlcov/` directory.

### Code Quality & Linting

Format code with Black:

```bash
uv run black .
```

Sort imports with isort:

```bash
uv run isort .
```

Check code style with Pylint:

```bash
uv run pylint ina_ground_control
```

Run all quality checks at once:

```bash
uv run black . && uv run isort . && uv run pylint ina_ground_control
```

### Database Management

Generate new migration after model changes:

```bash
uv run alembic revision --autogenerate -m "Description of changes"
```

Apply migrations to database:

```bash
uv run alembic upgrade head
```

---

## Plugin Secret Encryption

Plugin `client_secret` values (OAuth2 credentials stored in the database) are encrypted at rest using **Fernet** symmetric encryption (AES-128-CBC + HMAC-SHA256) from the `cryptography` package.

### How it works

| Step | Where | What happens |
|---|---|---|
| **Save** | `plugin_service.create_plugin_crud` | `client_secret` is encrypted before the JSON config is written to the database |
| **Use** | `plugin_service.request_auth_token` | Secret is decrypted before being passed to `OAuth2Client` |
| **Use** | `PluginServiceAutoComplete._get_access_token` | Secret is decrypted before being passed to `OAuth2Client` |

Encrypted values are stored with a `fernet:` prefix (e.g. `fernet:gAAAAAB...`). Values without this prefix are passed through unchanged — this ensures **backward compatibility** with secrets already stored in plaintext.

### Setup

Generate a Fernet key:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Add it to `.env.local`:

```
GC_SECRET_ENCRYPTION_KEY=<generated-key>
```

### The `SecretCipher` class

The encryption logic lives in `ina_ground_control/utils/crypto.py`. The class is designed for full testability — it takes the key as a constructor argument, with no dependency on application settings:

```python
from cryptography.fernet import Fernet
from ina_ground_control.utils.crypto import SecretCipher

key = Fernet.generate_key().decode()
cipher = SecretCipher(key)

encrypted = cipher.encrypt("my-secret")   # "fernet:gAAAAAB..."
plain     = cipher.decrypt(encrypted)     # "my-secret"
plain     = cipher.decrypt("legacy")      # "legacy"  ← passthrough, no prefix
```

Use `get_secret_cipher()` in application code to get an instance pre-loaded from settings:

```python
from ina_ground_control.utils.crypto import get_secret_cipher

cipher = get_secret_cipher()
plain  = cipher.decrypt(config.client_secret)
```

### Writing tests

Instantiate `SecretCipher` directly with a test key — no environment variable or settings mock needed:

```python
from cryptography.fernet import Fernet
from ina_ground_control.utils.crypto import SecretCipher

def test_encrypt_decrypt_roundtrip():
    cipher = SecretCipher(Fernet.generate_key().decode())
    secret = "my-test-secret"
    assert cipher.decrypt(cipher.encrypt(secret)) == secret

def test_plaintext_passthrough():
    cipher = SecretCipher(Fernet.generate_key().decode())
    assert cipher.decrypt("legacy-plain") == "legacy-plain"

def test_is_encrypted():
    cipher = SecretCipher(Fernet.generate_key().decode())
    assert SecretCipher.is_encrypted(cipher.encrypt("x")) is True
    assert SecretCipher.is_encrypted("plain") is False
```

---

## Troubleshooting

### TLS and CA certificate errors

These errors typically show up behind a corporate proxy that inspects TLS traffic, or on a
system whose CA bundle is not where the tooling expects it.

**The Docker image build cannot find or trust the CA bundle**

The image build mounts a CA certificate bundle (`.crt`) as a build secret so that `uv` can
download the dependencies. `.dev/app.yml` reads its path from the `SSL_CERT_FILE` environment
variable and defaults to `/etc/ssl/certs/ca-certificates.crt` (Debian/Ubuntu). If that file
does not exist on your system, or if your proxy requires an additional CA, point
`SSL_CERT_FILE` to a bundle that contains it before starting the stack:

```bash
# macOS
export SSL_CERT_FILE=/etc/ssl/cert.pem

# Windows (Git Bash)
export SSL_CERT_FILE="C:\Program Files\Git\usr\ssl\certs\ca-bundle.crt"

docker compose -f .dev/app.yml up -d --build
```

**`uv run` fails with `invalid peer certificate: UnknownIssuer`**

`uv` could not verify the certificate presented by PyPI while resolving the dependencies, which
happens when a proxy re-signs the traffic with a CA that `uv` does not know. Either run the
command inside the already-built image instead (this is why
[Creating an Example Project](#creating-an-example-project) uses `docker run` by default), or
make `uv` use the certificates of your system:

```bash
export UV_NATIVE_TLS=true          # use the system certificate store
# or
export SSL_CERT_FILE=/path/to/your/ca-bundle.crt
```

**The frontend Nginx+VOD image fails to build**

The frontend's Nginx+VOD stack (`front/.dev/app.yml`) clones `nginx-vod-module` from GitHub
during its build, which can fail behind a restrictive proxy (`fatal: could not read Username
for 'https://github.com'`, or a TLS connection error). As a fallback, serve `front/videos/`
with a plain `nginx:alpine` container on port 8099 and point the example script at it with
`--video-base-url http://localhost:8099/videos` — the exact command is in
`.claude/skills/run-full-stack/SKILL.md`.

### Proxy blocks calls to `localhost`

If the application cannot reach the local database or Keycloak because a proxy is configured in
your shell, clear the proxy variables for that command:

```bash
HTTP_PROXY='' HTTPS_PROXY='' http_proxy='' https_proxy='' \
uv run uvicorn ina_ground_control.main:app --reload --host 0.0.0.0 --port 8000
```

### Windows (Git Bash): `docker run -v` mounts the wrong folder

MSYS path conversion rewrites the `-v` and `--entrypoint` paths that start with `/`, so the
bind mount silently resolves to a folder of the Git installation instead of yours. Disable the
conversion and use a `//c/...`-style absolute path:

```bash
MSYS_NO_PATHCONV=1 docker run --rm \
  -v "//c/Users/<you>/projects/backend/.dev/exemple:/exemple:ro" --network host \
  --entrypoint /app/.venv/bin/python ground-control-full-stack-app \
  /exemple/create_example.py --replace --activate
```

This applies to every `docker run -v ...` command of this guide.

### Ports already in use

The stack needs, among others, ports 8000 (API), 5432 (PostgreSQL) and 9080 (Keycloak) — plus
3000 for the frontend with `full-stack.yml`. Stop any local `uvicorn`, PostgreSQL or other
Compose stack using them (`docker compose ls` lists the running stacks).
