import sys
import uuid
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.backend.app.repository import ProjectRepository
from app.backend.app.services.slack_service import SlackService


def _repository() -> ProjectRepository:
    temp_dir = Path(__file__).resolve().parent / ".tmp"
    temp_dir.mkdir(exist_ok=True)
    return ProjectRepository(str(temp_dir / f"{uuid.uuid4()}.sqlite3"))


def test_slack_installation_crud() -> None:
    repository = _repository()
    service = SlackService(repository, bot_token="xoxb-token")

    saved = service.save_installation(
        team_id="T123",
        team_name="Example",
        bot_token="xoxb-installed",
        user_token=None,
    )

    assert saved["team_id"] == "T123"
    assert saved["team_name"] == "Example"
    assert saved["bot_token"] == "xoxb-installed"
    assert service.get_installation("T123")["bot_token"] == "xoxb-installed"
    assert service.is_installed() is True


@pytest.mark.parametrize("link,expected_days,expected_sample", [("early", 7, 120), (None, 19, 840)])
def test_slack_status_uses_the_restored_project_snapshot(tmp_path, link, expected_days, expected_sample) -> None:
    repo = ProjectRepository(str(tmp_path / "status.sqlite3"))
    early = "2026-02-01T12:00:00Z"
    late = "2026-02-02T12:00:00Z"
    repo.import_workspace({
        "schema_version": 1,
        "projects": [{
            "id": "demo", "project_name": "Restored demo", "payload": {"project": {"project_name": "Restored demo"}},
            "created_at": early, "updated_at": late, "last_analysis_run_id": link,
        }],
        "analysis_runs": [
            {
                "id": run_id, "project_id": "demo", "created_at": created_at,
                "analysis": {"calculations": {"results": {"estimated_duration_days": days, "total_sample_size": size}}},
            }
            for run_id, created_at, days, size in [("early", early, 7, 120), ("late", late, 19, 840)]
        ],
    })
    project_id = repo.list_projects()[0]["id"]
    with httpx.Client() as client:
        response = SlackService(repo, client=client).handle_command(f"status {project_id}")
    fields = [field["text"] for field in response["blocks"][0]["fields"]]
    assert f"*Duration*\n{expected_days} days" in fields
    assert f"*Sample size*\n{expected_sample}" in fields
    assert f"*Last analysis*\n{early if link else late}" in fields


@pytest.mark.parametrize("command", ["projects", "status"])
def test_slack_commands_preserve_literal_project_names(tmp_path, command) -> None:
    repo = ProjectRepository(str(tmp_path / "names.sqlite3"))
    project = repo.create_project({"project": {"project_name": "R&D <Phase 'A'>"}})
    name = "R&amp;D &lt;Phase 'A'&gt;"
    with httpx.Client() as client:
        service = SlackService(repo, client=client)
        if command == "projects":
            assert service.handle_command(command)["text"] == f"*{name}* `{project['id']}`"
        else:
            status = service.handle_command(f"status {project['id']}")
            assert status["blocks"][0]["fields"][0]["text"] == f"*Project*\n{name}"
            assert status["text"] == f"Status for {name}"


def test_local_slack_operations_do_not_open_an_http_client(tmp_path, monkeypatch) -> None:
    repo = ProjectRepository(str(tmp_path / "local.sqlite3"))
    created = []
    client_class = httpx.Client

    def track_client(*args, **kwargs):
        client = client_class(*args, **kwargs)
        created.append(client)
        return client

    monkeypatch.setattr(httpx, "Client", track_client)
    service = SlackService(repo)
    try:
        service.save_installation(team_id="T1", team_name="Demo", bot_token="test", user_token=None)
        assert service.handle_command("projects")["text"] == "No active projects found."
    finally:
        service.close()
    assert not created


def test_slack_send_message_posts_json() -> None:
    repository = _repository()
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = request.content.decode("utf-8")
        return httpx.Response(200, json={"ok": True, "ts": "123.456"})

    service = SlackService(
        repository,
        bot_token="xoxb-token",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    response = service.send_message("C123", text="Hello", blocks=[{"type": "section"}])

    assert response["ok"] is True
    assert captured["url"] == "https://slack.com/api/chat.postMessage"
    assert captured["headers"]["authorization"] == "Bearer xoxb-token"
    assert '"channel":"C123"' in captured["body"]
    assert '"text":"Hello"' in captured["body"]
