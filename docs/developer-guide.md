# INA Ground Control API Developer Guide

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

### 4. (Optional) Create an example project with video tasks and plugins

`.dev/exemple/` contains a minimal project — one "span" step with two
`listitems` plugins (and their children), reproducing
`../develop/project-configuration/toolbox-ia-transcription-summary` — and
the script that creates it, `create_example.py`. It only uses `requests`
(no internal INA package) and authenticates directly against the local
Keycloak. Drop a video file named `demo.mp4` in `front/videos/` first, or
pass `--video <filename>`.

Run it inside the already-built backend image — no local Python/uv needed,
and it avoids any local network/proxy restrictions entirely since the image's
dependencies are already installed (image name is `ground-control-full-stack-app` after
`full-stack.yml`, or `ground-control-app` after `app.yml` alone):

```bash
docker run --rm -v "$(pwd)/.dev/exemple:/exemple:ro" --network host \
  --entrypoint /app/.venv/bin/python ground-control-full-stack-app \
  /exemple/create_example.py --replace --activate
```

On Windows Git Bash, MSYS path conversion mangles the `-v`/`--entrypoint`
paths above — disable it and use a `//c/...`-style absolute path instead:
`MSYS_NO_PATHCONV=1 docker run --rm -v "//c/Users/<you>/projects/backend/.dev/exemple:/exemple:ro" ...`.
This applies to every `docker run -v ...` below too; without it the bind
mount silently resolves to a Git-install path instead of your intended
folder.

Calling `uv run .dev/exemple/create_example.py --replace --activate` directly
only works if your local Python/uv has working TLS to PyPI — behind a
restrictive corporate proxy it reliably fails with `invalid peer certificate:
UnknownIssuer` while resolving dependencies, so prefer the Docker command
above.

Each task points to `http://localhost/videos/demo.mp4`, served by the
frontend's Nginx+VOD stack (`front/.dev/app.yml`, see the
[frontend developer guide](https://github.com/ina-foss/ground-control-frontend/blob/main/.docs/developer-guide.md#video-content-management)).
That stack's build clones `nginx-vod-module` from GitHub over plain `git`,
which can fail behind a restrictive corporate proxy (`fatal: could not read
Username for 'https://github.com'`). If it fails, fall back to a plain `nginx:alpine`
container serving `front/videos/` directly on port 8099, and point the
example script at it with `--video-base-url http://localhost:8099/videos` —
see the `run-full-stack` skill (`.claude/skills/run-full-stack/SKILL.md`) for
the exact fallback command.

**Note**: the local admin (`admin@localhost.com`) is seeded by the Alembic
migration with the full `ADMIN_ROLES` set (project, task, plugin,
annotation and access-control permissions), so this works out of the box on
a fresh stack.

### Limitations

- **No hot reload (backend)**: the source code is copied into the image. Rebuild after each change
  (`docker compose -f .dev/app.yml up -d --build app`).
- **Tests, linting and new migrations** (`alembic revision`) still require the local Python setup
  described below.

---

## Local Python Setup

### Prerequisites

- Python 3.10 or higher
- [UV package manager](https://docs.astral.sh/uv/) (installed and configured for this project)
- PostgreSQL database server
- Git for version control

### Initial Setup

```shell script
# Clone the repository
git clone <repository-url>

cd backend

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

**Note:** If you're behind a proxy or facing connection issues, try running:

```bash
HTTP_PROXY='' HTTPS_PROXY='' http_proxy='' https_proxy='' \
uv run uvicorn ina_ground_control.main:app --reload --host 0.0.0.0 --port 8000
```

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
