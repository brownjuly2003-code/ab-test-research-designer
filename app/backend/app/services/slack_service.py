from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, cast

import httpx

from app.backend.app.errors import ApiError
from app.backend.app.slack.blocks import escape_slack_text, project_status_blocks

if TYPE_CHECKING:
    from app.backend.app.repository import ProjectRepository


class SlackService:
    def __init__(
        self,
        repository: ProjectRepository,
        *,
        bot_token: str | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.repository = repository
        self.bot_token = bot_token
        self._client = client
        self._owns_client = client is None

    @property
    def client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=10.0, follow_redirects=False)
        return self._client

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()

    def save_installation(
        self,
        *,
        team_id: str,
        team_name: str | None,
        bot_token: str,
        user_token: str | None,
    ) -> dict[str, Any]:
        return cast(
            dict[str, Any],
            self.repository.upsert_slack_installation(
                team_id=team_id,
                team_name=team_name,
                bot_token=bot_token,
                user_token=user_token,
            ),
        )

    def get_installation(self, team_id: str) -> dict[str, Any] | None:
        return cast("dict[str, Any] | None", self.repository.get_slack_installation(team_id))

    def is_installed(self) -> bool:
        return self.repository.get_latest_slack_installation() is not None

    def send_message(
        self,
        channel: str,
        *,
        text: str,
        blocks: list[dict[str, Any]] | None = None,
        token: str | None = None,
    ) -> dict[str, Any]:
        resolved_token = token or self.bot_token
        if not resolved_token:
            raise ApiError("Slack bot token is not configured", error_code="slack_not_configured", status_code=503)
        payload: dict[str, Any] = {"channel": channel, "text": text}
        if blocks is not None:
            payload["blocks"] = blocks
        response = self.client.post(
            "https://slack.com/api/chat.postMessage",
            content=json.dumps(payload, separators=(",", ":")),
            headers={
                "Authorization": f"Bearer {resolved_token}",
                "Content-Type": "application/json; charset=utf-8",
            },
        )
        data = cast(dict[str, Any], response.json())
        if not data.get("ok"):
            raise ApiError(str(data.get("error") or "Slack API error"), error_code="slack_api_error", status_code=502)
        return data

    def build_projects_response(self) -> dict[str, Any]:
        projects = self.repository.query_projects(status="active", limit=10)["projects"]
        if not projects:
            return {"response_type": "ephemeral", "text": "No active projects found."}
        lines = [
            f"*{escape_slack_text(project['project_name'])}* `{project['id']}`"
            for project in projects
        ]
        return {"response_type": "ephemeral", "text": "\n".join(lines)}

    def build_status_response(self, project_id: str) -> dict[str, Any]:
        with self.repository.read_snapshot():
            project = self.repository.get_project(project_id)
            if project is None:
                return {"response_type": "ephemeral", "text": f"Project `{project_id}` was not found."}
            analysis_run = self.repository.get_latest_analysis_run(project_id)
        return {
            "response_type": "ephemeral",
            "text": f"Status for {escape_slack_text(project['project_name'])}",
            "blocks": project_status_blocks(project, analysis_run),
        }

    def handle_command(self, text: str) -> dict[str, Any]:
        parts = text.strip().split()
        command = parts[0].lower() if parts else "projects"
        if command == "projects":
            return self.build_projects_response()
        if command == "status" and len(parts) >= 2:
            return self.build_status_response(parts[1])
        if command == "run" and len(parts) >= 2:
            project_id = parts[1]
            if self.repository.get_project(project_id) is None:
                return {"response_type": "ephemeral", "text": f"Project `{project_id}` was not found."}
            return {
                "response_type": "ephemeral",
                "text": "Open the project in the web app, go to *Review*, and select *Run analysis*.",
            }
        return {
            "response_type": "ephemeral",
            "text": "Usage: `/ab-test projects`, `/ab-test status <project_id>`, or `/ab-test run <project_id>`.",
        }
