"""Crée dans Ground Control le projet d'exemple décrit par ce dossier.

Equivalent local et open-source du `create_project.py` du dépôt `develop` (qui
dépend du package interne `ina-ground-control-client`, non publié hors du
réseau INA) : ce script n'utilise que `requests`, déjà une dépendance du
backend, et s'authentifie directement auprès du Keycloak local.

Crée un projet avec, pour chaque sous-dossier contenant un `step.json`, une
étape, ses plugins (tout `*.json` à la racine du dossier hors `step.json`,
enfants inclus) et une tâche par fichier de `data/`, pointant vers un MP4
local servi par le Nginx VOD du frontend (`../front/.dev/app.yml`,
`http://localhost/videos/<fichier>`). Sert à vérifier qu'une tâche vidéo
s'ouvre et se lit dans l'interface d'annotation.

Prérequis :
- La stack backend tourne (`docker compose -f .dev/app.yml up -d`).
- Le stack frontend "Nginx + VOD" tourne, avec le fichier vidéo déposé dans
  `front/videos/` (voir `front/.docs/developer-guide.md`, section
  "Video Content Management").
- `.dev/realm-config/ground_control-realm.json` doit avoir
  `directAccessGrantsEnabled: true` sur le client `web_app` (c'est le cas par
  défaut dans ce dépôt depuis l'ajout de ce script) : c'est ce qui permet à
  ce script de se connecter sans navigateur.

    uv run .dev/exemple/create_example.py
    uv run .dev/exemple/create_example.py --replace
    uv run .dev/exemple/create_example.py --video other-file.mp4 --activate

Le compte admin local (`admin@localhost.com`) a déjà, via la migration
Alembic (`ADMIN_ROLES`), toutes les permissions nécessaires — rien à
octroyer.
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
    """Client minimal de l'API Ground Control, sans dépendance interne INA."""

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
                f"Authentification refusée ({response.status_code}) : {response.text}\n"
                "Vérifiez que `directAccessGrantsEnabled` est bien activé pour le "
                f"client '{client_id}' dans le realm '{realm}'."
            )
        token = response.json()["access_token"]
        self.session.headers["Authorization"] = f"Bearer {token}"

    def _request(self, method: str, path: str, description: str, **kwargs: Any) -> Any:
        response = self.session.request(
            method, f"{self.api_base_url}{path}", timeout=TIMEOUT_S, **kwargs
        )
        if not response.ok:
            sys.exit(f"{description} : HTTP {response.status_code} {response.text[:500]}")
        return response.json() if response.content else None

    def find_projects(self, title: str, created_by: str) -> list[int]:
        projects = self._request(
            "GET",
            "/projects/summary",
            f"recherche des projets '{title}'",
            params={
                "search": title,
                "search_mode": "exact",
                "search_fields": "title",
                "created_by": created_by,
            },
        )
        return [p["id"] for p in projects if p["title"] == title]

    def delete_project(self, project_id: int) -> None:
        self._request("DELETE", f"/project/{project_id}", f"suppression du projet {project_id}")

    def create_project(self, body: dict[str, Any]) -> int:
        return self._request("POST", "/project", "création du projet", json=body)["id"]

    def step_ids(self, project_id: int) -> set[int]:
        steps = self._request(
            "GET", f"/projects/{project_id}/steps", f"étapes du projet {project_id}"
        )
        return {step["id"] for step in steps}

    def create_step(self, body: dict[str, Any]) -> int:
        """Crée l'étape et retourne son id.

        `POST /step` répond avec un `StepCreate`, sans id : on le retrouve en
        comparant les étapes du projet avant et après la création.
        """
        project_id = body["project_id"]
        before = self.step_ids(project_id)
        self._request("POST", "/step", f"création de l'étape '{body['title']}'", json=body)
        created = self.step_ids(project_id) - before
        if len(created) != 1:
            sys.exit(
                f"Impossible d'identifier l'étape '{body['title']}' créée "
                f"(nouvelles étapes du projet : {sorted(created)})"
            )
        return created.pop()

    def create_plugin(self, body: dict[str, Any]) -> int:
        return self._request(
            "POST", "/plugin", f"création du plugin '{body['name']}'", json=body
        )["id"]

    def inject_task(self, step_id: int, body: dict[str, Any], activate: bool) -> int:
        return self._request(
            "POST",
            f"/step/{step_id}",
            f"injection de la tâche '{body['task']['name']}'",
            params={"activate": activate},
            json=body,
        )["id"]


def with_step_id(plugin: dict[str, Any], step_id: int) -> dict[str, Any]:
    """Injecte step_id à tous les niveaux : PluginCreate l'exige aussi sur chaque enfant."""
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
    # Le player (AtomVideoAmalia) lit sa source depuis `annotation.result.asset.url`,
    # pas depuis `media.url` : l'asset embarqué dans l'annotation doit donc avoir
    # son propre `url` résolu, en plus du `media_type` déclaré dans data/*.json.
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
        help="Base URL servie par le Nginx VOD du frontend (front/.dev/app.yml)",
    )
    parser.add_argument(
        "--video",
        help="Force le nom de fichier vidéo pour toutes les tâches, au lieu de "
        "celui déclaré dans chaque data/*.json",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="supprime d'abord les projets de --email qui portent le titre de project.json",
    )
    parser.add_argument("--activate", action="store_true", help="active les tâches créées")
    args = parser.parse_args()

    project = json.loads(PROJECT_FILE.read_text(encoding="utf-8"))
    step_dirs = sorted(d for d in ROOT.iterdir() if (d / "step.json").is_file())

    api = GroundControlApi(args.api_base_url)
    api.authenticate(args.sso_base_url, args.realm, args.client_id, args.email, args.password)

    if args.replace:
        for project_id in api.find_projects(project["title"], args.email):
            api.delete_project(project_id)
            print(f"Projet {project_id} supprimé")

    project_id = api.create_project({**project, "created_by": args.email})
    print(f"Projet créé : {project_id} ({args.api_base_url}/project/{project_id})")

    for step_dir in step_dirs:
        step = json.loads((step_dir / "step.json").read_text(encoding="utf-8"))
        step_id = api.create_step({**step, "project_id": project_id})
        print(f"  Étape '{step['title']}' créée : {step_id}")

        for plugin_file in sorted(step_dir.glob("*.json")):
            if plugin_file.name == "step.json":
                continue
            content = json.loads(plugin_file.read_text(encoding="utf-8"))
            for plugin in content if isinstance(content, list) else [content]:
                plugin_id = api.create_plugin(with_step_id(plugin, step_id))
                print(f"    Plugin '{plugin['name']}' ({plugin_file.name}) créé : {plugin_id}")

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
            print(f"    Tâche '{task_file['name']}' créée : {task_id} (vidéo : {video_url})")

    print(
        f"\nOuvrez http://localhost:3000/projects/{project_id} dans le frontend pour vérifier "
        "que la tâche se lit dans l'interface d'annotation."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
