"""Create in Ground Control the example project described by this folder.

This script only uses `requests`, already a backend dependency, and
authenticates directly against the local Keycloak.

It creates a project with, for each sub-folder containing a `step.json`, a
step, its plugins (every `*.json` at the root of the folder except
`step.json`, children included) and one task per file of `data/`, pointing to
a local MP4 file served by the frontend's Nginx VOD (`../front/.dev/app.yml`,
`http://localhost/videos/<file>`). It is used to check that a video task
opens and plays in the annotation interface.

Prerequisites:
- The backend stack is running (`docker compose -f .dev/app.yml up -d`).
- The frontend "Nginx + VOD" stack is running, with the video file dropped in
  `front/videos/` (see `front/.docs/developer-guide.md`, section
  "Video Content Management").
- `.dev/realm-config/ground_control-realm.json` must have
  `directAccessGrantsEnabled: true` on the `web_app` client (the default in
  this repository): this is what lets this script log in without a browser.

    uv run .dev/exemple/create_example.py
    uv run .dev/exemple/create_example.py --replace
    uv run .dev/exemple/create_example.py --video other-file.mp4 --activate

The local admin account (`admin@localhost.com`) already has, through the
Alembic migration (`ADMIN_ROLES`), all the required permissions: nothing to
grant.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parent
PROJECT_FILE = ROOT / "project.json"
TIMEOUT_S = 30

class GroundControlApi:
    """Minimal Ground Control API client, relying on `requests` only."""

    def __init__(self, api_base_url: str) -> None:
        self.api_base_url = api_base_url.rstrip("/")
        self.session = requests.Session()

    def authenticate(
        self, sso_base_url: str, realm: str, client_id: str, email: str, password: str
    ) -> None:
        response = self.session.post(
            f"{sso_base_url.rstrip('/')}/realms/{realm}/protocol/openid-connect/token",
            data={
                "grant_type": "password",
                "client_id": client_id,
                "username": email,
                "password": password,
            },
            timeout=TIMEOUT_S,
        )
        if response.status_code != 200:
            sys.exit(
                f"Authentication refused ({response.status_code}): {response.text}\n"
                "Check that `directAccessGrantsEnabled` is enabled for the "
                f"client '{client_id}' in the realm '{realm}'."
            )
        token = response.json()["access_token"]
        self.session.headers["Authorization"] = f"Bearer {token}"

    def _request(self, method: str, path: str, description: str, **kwargs: Any) -> Any:
        response = self.session.request(
            method, f"{self.api_base_url}{path}", timeout=TIMEOUT_S, **kwargs
        )
        if not response.ok:
            sys.exit(f"{description}: HTTP {response.status_code} {response.text[:500]}")
        return response.json() if response.content else None

    def find_projects(self, title: str, created_by: str) -> list[int]:
        projects = self._request(
            "GET",
            "/projects/summary",
            f"searching projects '{title}'",
            params={
                "search": title,
                "search_mode": "exact",
                "search_fields": "title",
                "created_by": created_by,
            },
        )
        return [p["id"] for p in projects if p["title"] == title]

    def delete_project(self, project_id: int) -> None:
        self._request("DELETE", f"/project/{project_id}", f"deleting project {project_id}")

    def create_project(self, body: dict[str, Any]) -> int:
        return self._request("POST", "/project", "creating the project", json=body)["id"]

    def step_ids(self, project_id: int) -> set[int]:
        steps = self._request(
            "GET", f"/projects/{project_id}/steps", f"steps of project {project_id}"
        )
        return {step["id"] for step in steps}

    def create_step(self, body: dict[str, Any]) -> int:
        """Create the step and return its id.

        `POST /step` answers with a `StepCreate`, without id: it is found by
        comparing the steps of the project before and after the creation.
        """
        project_id = body["project_id"]
        before = self.step_ids(project_id)
        self._request("POST", "/step", f"creating step '{body['title']}'", json=body)
        created = self.step_ids(project_id) - before
        if len(created) != 1:
            sys.exit(
                f"Unable to identify the created step '{body['title']}' "
                f"(new steps of the project: {sorted(created)})"
            )
        return created.pop()

    def create_plugin(self, body: dict[str, Any]) -> int:
        return self._request(
            "POST", "/plugin", f"creating plugin '{body['name']}'", json=body
        )["id"]

    def inject_task(self, step_id: int, body: dict[str, Any], activate: bool) -> int:
        return self._request(
            "POST",
            f"/step/{step_id}",
            f"injecting task '{body['task']['name']}'",
            params={"activate": activate},
            json=body,
        )["id"]


def with_step_id(plugin: dict[str, Any], step_id: int) -> dict[str, Any]:
    """Inject step_id at every level: PluginCreate also requires it on each child."""
    result = {**plugin, "step_id": step_id}
    if isinstance(plugin.get("children"), list):
        result["children"] = [
            with_step_id(c, step_id) if isinstance(c, dict) else c
            for c in plugin["children"]
        ]
    return result


def build_task_body(
    task_file: dict[str, Any], video_base_url: str, step_id: int, user_email: str
) -> dict[str, Any]:
    video_url = f"{video_base_url.rstrip('/')}/{task_file['asset']['filename']}"
    # The player (AtomVideoAmalia) reads its source from `annotation.result.asset.url`,
    # not from `media.url`: the asset embedded in the annotation must therefore have
    # its own resolved `url`, in addition to the `media_type` declared in data/*.json.
    asset = {**task_file["asset"], "url": video_url}
    return {
        "task": {
            "name": task_file["name"],
            "data_type": "ldd",
            "status": "draft",
            "lead_time": None,
            "step_id": step_id,
            "media_id": 0,
        },
        "media": {
            "type": asset["media_type"],
            "url": video_url,
            "player_parameters": {},
            "details": {},
        },
        "annotation": {
            "annotation": {
                "user_email": user_email,
                "annotation_status": "draft",
                "version": 0,
                "result": {"asset": asset, "data": task_file["data"]},
            },
            "association": {"annotation_id": 0, "task_id": 0, "direction": "in"},
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--api-base-url", default="http://localhost:8000")
    parser.add_argument("--sso-base-url", default="http://localhost:9080")
    parser.add_argument("--realm", default="ground_control")
    parser.add_argument("--client-id", default="web_app")
    parser.add_argument("--email", default="admin@localhost.com")
    parser.add_argument("--password", default="admin")
    parser.add_argument(
        "--video-base-url",
        default="http://localhost/videos",
        help="base URL served by the frontend's Nginx VOD (front/.dev/app.yml)",
    )
    parser.add_argument(
        "--video",
        help="force the video filename for every task, instead of "
        "the one declared in each data/*.json",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="first delete the projects of --email that have the title of project.json",
    )
    parser.add_argument("--activate", action="store_true", help="activate the created tasks")
    args = parser.parse_args()

    project = json.loads(PROJECT_FILE.read_text(encoding="utf-8"))
    step_dirs = sorted(d for d in ROOT.iterdir() if (d / "step.json").is_file())

    api = GroundControlApi(args.api_base_url)
    api.authenticate(args.sso_base_url, args.realm, args.client_id, args.email, args.password)

    if args.replace:
        for project_id in api.find_projects(project["title"], args.email):
            api.delete_project(project_id)
            print(f"Project {project_id} deleted")

    project_id = api.create_project({**project, "created_by": args.email})
    print(f"Project created: {project_id} ({args.api_base_url}/project/{project_id})")

    for step_dir in step_dirs:
        step = json.loads((step_dir / "step.json").read_text(encoding="utf-8"))
        step_id = api.create_step({**step, "project_id": project_id})
        print(f"  Step '{step['title']}' created: {step_id}")

        for plugin_file in sorted(step_dir.glob("*.json")):
            if plugin_file.name == "step.json":
                continue
            content = json.loads(plugin_file.read_text(encoding="utf-8"))
            for plugin in content if isinstance(content, list) else [content]:
                plugin_id = api.create_plugin(with_step_id(plugin, step_id))
                print(f"    Plugin '{plugin['name']}' ({plugin_file.name}) created: {plugin_id}")

        data_dir = step_dir / "data"
        if not data_dir.is_dir():
            continue
        for data_file in sorted(data_dir.glob("*.json")):
            task_file = json.loads(data_file.read_text(encoding="utf-8"))
            if args.video:
                task_file["asset"]["filename"] = args.video
            body = build_task_body(task_file, args.video_base_url, step_id, args.email)
            task_id = api.inject_task(step_id, body, args.activate)
            video_url = body["media"]["url"]
            print(f"    Task '{task_file['name']}' created: {task_id} (video: {video_url})")

    print(
        f"\nOpen http://localhost:3000/projects/{project_id} in the frontend to check "
        "that the task plays in the annotation interface."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
