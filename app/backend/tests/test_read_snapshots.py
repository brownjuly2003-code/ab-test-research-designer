from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from contextvars import copy_context
from types import SimpleNamespace

import pytest

from app.backend.app.errors import ApiError
from app.backend.app.repository import ProjectRepository


@contextmanager
def commit_before_sql(repo, monkeypatch, write, before):
    """Commit a real change on another connection immediately before the given statement."""
    backend = type(repo._backend)
    transaction = backend._transaction
    committed = False

    @contextmanager
    def interleaved_transaction(self):
        with transaction(self) as connection:
            def execute(sql, *args):
                nonlocal committed
                if not committed and before in " ".join(sql.split()):
                    committed = True
                    write()
                return connection.execute(sql, *args)

            yield SimpleNamespace(execute=execute)

    with monkeypatch.context() as scoped:
        scoped.setattr(backend, "_transaction", interleaved_transaction)
        yield

    assert committed, f"The transaction did not reach {before!r}"


def check_snapshot(repo, monkeypatch, read, write, *, before="LIMIT ?"):
    initial = read()
    with commit_before_sql(repo, monkeypatch, write, before):
        during = read()
    refreshed = read()
    assert refreshed != initial, "The concurrent write must change the next read"
    assert during == initial
    return initial, refreshed


def check_audit_page_during_insert(repo, monkeypatch, existing):
    filters = {"project_id": f"audit-snapshot-{existing}", "action": "project.update", "key_id": "operator"}
    event = {**filters, "actor": "operator", "ip_address": None, "ts": "2026-12-23T12:00:00Z"}
    if existing:
        repo.log_audit_entry(**event, request_id="before")

    page, refreshed = check_snapshot(
        repo, monkeypatch,
        lambda: repo.list_audit_entries(**filters, limit=1),
        lambda: repo.log_audit_entry(**event, request_id="during"),
    )
    assert refreshed["total"] == existing + 1
    assert [row["request_id"] for row in refreshed["entries"]] == ["during"]
    assert page["total"] == existing
    assert [row["request_id"] for row in page["entries"]] == (["before"] if existing else [])


@pytest.mark.parametrize("existing", [0, 1])
def test_sqlite_audit_page_reads_one_snapshot(tmp_path, monkeypatch, existing):
    with closing(ProjectRepository(str(tmp_path / "audit.sqlite3"))) as repo:
        check_audit_page_during_insert(repo, monkeypatch, existing)


def check_independent_readers(repo, *, after_close):
    filters = {"project_id": f"independent-readers-{after_close}"}

    def count():
        return repo.list_audit_entries(**filters)["total"]

    with ThreadPoolExecutor(max_workers=1) as worker:
        with pytest.raises(ValueError, match="abort the read"):
            with repo.read_snapshot():
                assert count() == 0
                context = copy_context()
                worker.submit(
                    repo.log_audit_entry, **filters, action="project.update", actor="operator",
                    request_id=None, ip_address=None,
                ).result(timeout=10)
                # AnyIO copies context variables when it dispatches synchronous jobs.
                if not after_close:
                    assert worker.submit(context.run, count).result(timeout=10) == 1
                assert count() == 0
                raise ValueError("abort the read")
        assert count() == 1
        if after_close:
            assert context.run(count) == 1


@pytest.mark.parametrize("after_close", [False, True], ids=["worker", "after-error"])
def test_sqlite_independent_readers(tmp_path, after_close):
    with closing(ProjectRepository(str(tmp_path / "readers.sqlite3"))) as repo:
        check_independent_readers(repo, after_close=after_close)


def test_nested_repositories_keep_their_own_read_snapshots(tmp_path):
    database = str(tmp_path / "nested.sqlite3")
    with closing(ProjectRepository(database)) as first, closing(ProjectRepository(database)) as second:
        with first.read_snapshot():
            assert first.list_audit_entries()["total"] == 0
            second.log_audit_entry(action="project.update", actor="operator", request_id=None, ip_address=None)
            with second.read_snapshot():
                assert second.list_audit_entries()["total"] == 1
                assert first.list_audit_entries()["total"] == 0
        assert first.list_audit_entries()["total"] == 1


def check_nested_reads(database):
    with (
        closing(ProjectRepository(database, pool_size=1)) as reader,
        closing(ProjectRepository(database, pool_size=1)) as writer,
    ):
        if reader.backend_name == "postgres":
            reader._backend._pool.timeout = 1.0

        def visible():
            return {
                "csv": "snapshot-event" in reader.export_audit_entries_csv(project_id=project["id"]),
                "audit": reader.get_audit_entry(event["id"]) is not None,
                "key": any(row["id"] == key["id"] for row in reader.list_api_keys()["keys"]),
                "project": any(row["id"] == project["id"] for row in reader.list_projects()),
                "subscriptions": any(
                    row["id"] == subscription["id"] for row in reader.list_webhook_subscriptions()["subscriptions"]
                ),
                "delivery": reader.get_webhook_delivery(delivery["id"]) is not None,
                "template": reader.get_template(template["id"]) is not None,
                "templates": any(row["id"] == template["id"] for row in reader.list_templates()),
                "slack": reader.get_slack_installation("snapshot-team") is not None,
                "latest_slack": (reader.get_latest_slack_installation() or {}).get("team_id") == "snapshot-team",
            }

        with reader.read_snapshot():
            reader.list_audit_entries()  # Establish the snapshot before the other connection commits.
            project = writer.create_project({"project": {"project_name": "Snapshot"}})
            event = writer.log_audit_entry(
                project_id=project["id"], action="snapshot-event", actor="admin", request_id=None, ip_address=None,
            )
            key = writer.create_api_key(name="Snapshot", scope="read")
            subscription = writer.create_webhook_subscription(
                name="Snapshot", target_url="https://127.0.0.1/hook", secret="s" * 32,
                format="generic", event_filter=["snapshot-event"], scope="global",
            )
            delivery = writer.create_webhook_delivery(
                subscription_id=subscription["id"], event_id=event["id"], enqueue=False,
            )
            template = writer.create_template(name="Snapshot", category="Test", description="", tags=[], payload={})
            writer.upsert_slack_installation(team_id="snapshot-team", team_name="Snapshot", bot_token="test")
            during = visible()
            assert not any(during.values()), [name for name, seen in during.items() if seen]
            if reader.backend_name == "postgres":
                assert reader.read_applied_schema_version() == reader.schema_version
        after = visible()
        assert all(after.values()), [name for name, seen in after.items() if not seen]


def test_sqlite_nested_reads_use_the_same_snapshot(tmp_path):
    check_nested_reads(str(tmp_path / "nested-reads.sqlite3"))


@contextmanager
def _change_after_commit(repo, monkeypatch, change):
    """Another editor writes immediately after the first transaction releases its locks."""
    backend = repo._backend
    transaction = backend._transaction
    changed = False

    @contextmanager
    def interleaved():
        nonlocal changed
        with transaction() as connection:
            yield connection
        if not changed:
            changed = True
            change()

    with monkeypatch.context() as scoped:
        scoped.setitem(vars(backend), "_transaction", interleaved)
        yield
    assert changed


def archive(repo, monkeypatch):
    project_id = repo.create_project({"project": {"project_name": "Archive"}})["id"]
    with _change_after_commit(repo, monkeypatch, lambda: repo.restore_project(project_id)):
        result = repo.archive_project(project_id)
    assert result["archived_at"] and repo.get_project(project_id)["archived_at"] is None


def restore(repo, monkeypatch):
    project_id = repo.create_project({"project": {"project_name": "Restore"}})["id"]
    repo.archive_project(project_id)
    with _change_after_commit(repo, monkeypatch, lambda: repo.archive_project(project_id)):
        result = repo.restore_project(project_id)
    assert result["archived_at"] is None and repo.get_project(project_id) is None


def slack_install(repo, monkeypatch):
    def install(name):
        return repo.upsert_slack_installation(team_id="own-write", team_name=name, bot_token="test")

    with _change_after_commit(repo, monkeypatch, lambda: install("Second")):
        result = install("First")
    assert result["team_name"] == "First" and repo.get_slack_installation("own-write")["team_name"] == "Second"


def create_subscription(repo, monkeypatch):
    def disable():
        row = next(s for s in repo.list_webhook_subscriptions()["subscriptions"] if s["name"] == "Own write")
        repo.update_webhook_subscription(row["id"], enabled=False)

    with _change_after_commit(repo, monkeypatch, disable):
        result = repo.create_webhook_subscription(
            name="Own write", target_url="https://example.invalid/hook", secret="test",
            format="generic", event_filter=[], scope="global",
        )
    assert result["enabled"] and result["secret"] == "test"
    assert not repo.get_webhook_subscription(result["id"])["enabled"]


def patch_subscription(repo, monkeypatch):
    subscription_id = _delivery(repo)["subscription_id"]
    with _change_after_commit(repo, monkeypatch, lambda: repo.delete_webhook_subscription(subscription_id)):
        result = repo.update_webhook_subscription(subscription_id, enabled=False)
    assert result is not None and not result["enabled"] and result["secret"] is None
    assert repo.get_webhook_subscription(subscription_id) is None


def protect_template(repo, monkeypatch):
    fields = {"name": "Protected", "category": "Test", "description": "", "tags": [], "payload": {}}
    template_id = repo.create_template(**fields)["id"]

    def publish():
        repo.upsert_template(template_id=template_id, built_in=True, **fields)

    with commit_before_sql(repo, monkeypatch, publish, "DELETE FROM project_templates"):
        with pytest.raises(ApiError, match="Built-in templates"):
            repo.delete_template(template_id)
    assert repo.get_template(template_id)["built_in"]


def nested_diagnostics(repo, monkeypatch):
    with repo.audited_write():
        project = repo.create_project({"project": {"project_name": "Diagnostic probe"}})
        summary = repo.get_diagnostics_summary()
        assert summary["write_probe_ok"], summary["write_probe_detail"]
    assert repo.get_project(project["id"]) is not None


def nested_ingestion(repo, monkeypatch):
    project = repo.create_project({"project": {"project_name": "Nested ingestion"}})
    with pytest.raises(ValueError, match="abort ingestion"):
        with repo.audited_write():
            repo.record_exposures(project["id"], [{"user_id": "a", "variation_index": 0}])
            assert repo.get_ingestion_summary(project["id"])["exposures_total"] == 1
            raise ValueError("abort ingestion")
    assert repo.get_ingestion_summary(project["id"])["exposures_total"] == 0


def removed_recipient_key(repo, monkeypatch):
    key_id = repo.create_api_key(name="Removed key", scope="read")["id"]
    repo.revoke_api_key(key_id)
    with commit_before_sql(repo, monkeypatch, lambda: repo.delete_api_key(key_id), "INSERT INTO webhook_subscriptions"):
        with pytest.raises(ApiError, match="API key not found"):
            repo.create_webhook_subscription(
                name="Key scoped", target_url="https://example.invalid/hook", secret="test",
                format="generic", event_filter=[], scope="api_key", api_key_id=key_id,
            )


WRITE_RESULTS = [
    archive, restore, slack_install, create_subscription, patch_subscription, protect_template,
    nested_diagnostics, nested_ingestion, removed_recipient_key,
]


@pytest.mark.parametrize("scenario", WRITE_RESULTS)
def test_sqlite_write_result(tmp_path, monkeypatch, scenario):
    with closing(ProjectRepository(str(tmp_path / "write-result.sqlite3"))) as repo:
        scenario(repo, monkeypatch)


def project_list(repo, monkeypatch):
    name = "Created between project count and page"
    check_snapshot(
        repo, monkeypatch,
        lambda: repo.query_projects(q=name, limit=1),
        lambda: repo.create_project({"project": {"project_name": name}}),
    )


def history(repo, monkeypatch):
    project_id = repo.create_project({"project": {"project_name": "History"}})["id"]

    def save_report():
        run = repo.record_analysis(project_id, {"report": {}})
        repo.record_export(project_id, "pdf", run["last_analysis_run_id"])

    _, refreshed = check_snapshot(repo, monkeypatch, lambda: repo.get_project_history(project_id), save_report)
    assert refreshed["analysis_total"] == refreshed["export_total"] == 1
    assert refreshed["analysis_runs"][0]["id"] == refreshed["export_events"][0]["analysis_run_id"]


def revisions(repo, monkeypatch):
    project_id = repo.create_project({"project": {"project_name": "Original"}})["id"]
    check_snapshot(
        repo, monkeypatch,
        lambda: repo.get_project_revisions(project_id, offset=1),
        lambda: repo.update_project(project_id, {"project": {"project_name": "Edited"}}),
    )


def comparison(repo, monkeypatch):
    project_id = repo.create_project({"project": {"project_name": "Comparison"}})["id"]
    repo.record_analysis(project_id, {"report": {}})
    initial, refreshed = check_snapshot(
        repo, monkeypatch,
        lambda: repo.get_comparison_run(project_id),
        lambda: repo.delete_project(project_id),
        before="SELECT payload_json, created_at FROM project_revisions",
    )
    assert initial["design"] and refreshed is None


def project_counts(repo, monkeypatch):
    project_id = repo.create_project({"project": {"project_name": "Archiving"}})["id"]

    def counts():
        summary = repo.get_diagnostics_summary()
        return summary["projects_total"], summary["archived_projects_total"]

    active, archived = check_snapshot(
        repo, monkeypatch, counts, lambda: repo.archive_project(project_id),
        before="SELECT COUNT(*) FROM projects WHERE archived_at IS NOT NULL",
    )
    assert sum(active) == sum(archived)


def _delivery(repo):
    subscription = repo.create_webhook_subscription(
        name="Snapshot", target_url="https://example.invalid/hook", secret="s" * 32,
        format="generic", event_filter=[], scope="global",
    )
    event = repo.log_audit_entry(action="project.update", actor="admin", request_id=None, ip_address=None)
    return {"subscription_id": subscription["id"], "event_id": event["id"]}


def deliveries(repo, monkeypatch):
    delivery = _delivery(repo)
    check_snapshot(
        repo, monkeypatch,
        lambda: repo.list_webhook_deliveries(delivery["subscription_id"], status="pending"),
        lambda: repo.create_webhook_delivery(**delivery, enqueue=False),
    )


def queue_stats(repo, monkeypatch):
    delivery = _delivery(repo)

    def counts():
        stats = repo.get_webhook_queue_stats()
        return stats["pending"], stats["oldest_due_age_seconds"] is not None

    check_snapshot(
        repo, monkeypatch, counts, lambda: repo.create_webhook_delivery(**delivery),
        before="SELECT MIN(next_attempt_at)",
    )


WORKSPACE_READS = [project_list, history, revisions, comparison, project_counts, deliveries, queue_stats]


@pytest.mark.parametrize("scenario", WORKSPACE_READS)
def test_sqlite_workspace_read_snapshot(tmp_path, monkeypatch, scenario):
    with closing(ProjectRepository(str(tmp_path / "workspace.sqlite3"))) as repo:
        scenario(repo, monkeypatch)


def _experiment(repo):
    project = repo.create_project({"project": {"project_name": "Concurrent ingestion"}})
    exp = project["id"]
    repo.record_exposures(exp, [
        {"user_id": "a", "variation_index": 0}, {"user_id": "b", "variation_index": 1},
    ])
    repo.record_conversions(exp, [{"user_id": "a", "metric": "purchase", "value": 5.0}])
    return exp


def ingestion(repo, monkeypatch):
    exp = _experiment(repo)
    initial, refreshed = check_snapshot(
        repo, monkeypatch, lambda: repo.get_ingestion_summary(exp), lambda: repo.delete_project(exp),
        before="SELECT metric, COUNT(*)",
    )
    assert initial["exposures_total"] == 2 and initial["conversions_total"] == 1
    assert refreshed is None


def cuped(repo, monkeypatch):
    exp = _experiment(repo)
    repo.record_pre_period_values(exp, [{"user_id": "a", "value": 10.0}])

    def moments():
        arm = repo.get_cuped_aggregates(exp, "purchase")["variations"][0]
        return arm["sum_y"], arm["sum_xy"][0]

    initial, refreshed = check_snapshot(
        repo, monkeypatch, moments,
        lambda: repo.record_conversions(exp, [{"user_id": "a", "metric": "purchase", "value": 4.0}]),
        before="SUM(uc.value * cv.y) AS sum_xy",
    )
    assert initial == (5.0, 50.0) and refreshed == (9.0, 90.0)


def strata(repo, monkeypatch):
    exp = _experiment(repo)
    repo.record_exposures(exp, [{"user_id": "c", "variation_index": 0}])
    repo.record_strata(exp, [{"user_id": "a", "stratum": "desktop"}])
    added = [{"user_id": "b", "stratum": "mobile"}, {"user_id": "c", "stratum": "desktop"}]
    initial, refreshed = check_snapshot(
        repo, monkeypatch, lambda: repo.get_stratified_aggregates(exp, "purchase"),
        lambda: repo.record_strata(exp, added), before="JOIN strata_resolved",
    )
    assert initial["num_strata"] == 1 and refreshed["num_strata"] == 2


def identities(repo, monkeypatch):
    exp = _experiment(repo)
    _, refreshed = check_snapshot(
        repo, monkeypatch, lambda: repo.get_identity_resolution_summary(exp),
        lambda: repo.record_identities(exp, [{"anonymous_id": "a", "canonical_id": "b"}]),
        before="FROM exposures e JOIN identity_map",
    )
    assert refreshed["linked_identities"] == 1 and refreshed["canonicalized_events"] == 2


def population(repo, monkeypatch):
    exp = _experiment(repo)

    def counts():
        summary = repo.get_analytical_population_diagnostics(exp, "purchase")
        return summary["treated_users"], summary["manual_excluded"]

    initial, refreshed = check_snapshot(
        repo, monkeypatch, counts, lambda: repo.record_exclusions(exp, [{"user_id": "a"}]),
        before="AS manual_filtered,",
    )
    assert initial == (2, 0) and refreshed == (1, 1)


def _delete_after_existence_check(method, *args):
    def scenario(repo, monkeypatch):
        exp = _experiment(repo)
        repo.record_holdout(exp, [{"user_id": "h"}])
        repo.record_exclusions(exp, [{"user_id": "b"}])
        read = getattr(repo, method)
        initial, refreshed = check_snapshot(
            repo, monkeypatch, lambda: read(exp, *args), lambda: repo.delete_project(exp),
            before="WITH ",
        )
        assert initial is not None and refreshed is None

    return pytest.param(scenario, id=method)


EXECUTION_READS = [
    ingestion, cuped, strata, identities, population,
    _delete_after_existence_check("get_experiment_analysis_aggregates", "purchase"),
    _delete_after_existence_check("get_ratio_aggregates", "purchase", "views"),
    _delete_after_existence_check("get_holdout_aggregates", "purchase"),
    _delete_after_existence_check("get_event_timing_summary", "purchase", 7),
    _delete_after_existence_check("get_exclusion_summary", "purchase"),
]


@pytest.mark.parametrize("scenario", EXECUTION_READS)
def test_sqlite_execution_read_snapshot(tmp_path, monkeypatch, scenario):
    with closing(ProjectRepository(str(tmp_path / "experiment.sqlite3"))) as repo:
        scenario(repo, monkeypatch)
