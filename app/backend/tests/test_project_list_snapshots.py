from app.backend.app.repository import ProjectRepository


def check_legacy_analysis_snapshot_visibility(repo):
    with_history = repo.create_project({"project": {"project_name": "Legacy snapshot with history"}})["id"]
    without_history = repo.create_project({"project": {"project_name": "Legacy snapshot without history"}})["id"]
    recorded = repo.record_analysis(with_history, {"report": {"calculations": {"estimated_duration_days": 18}}})
    with repo._backend._transaction() as connection:
        connection.execute("UPDATE projects SET last_analysis_run_id = NULL WHERE id = ?", (with_history,))

    assert repo.get_latest_analysis_run(with_history)["id"] == recorded["last_analysis_run_id"]
    assert repo.get_latest_analysis_run(without_history) is None

    expected = {with_history: (True, 18, None), without_history: (False, None, None)}
    for status in ("active", "archived"):
        archived = status == "archived"
        if archived:
            for project_id in expected:
                repo.archive_project(project_id)

        for rows in (
            repo.list_projects(include_archived=archived),
            repo.query_projects(q="Legacy snapshot", status=status)["projects"],
        ):
            assert {
                row["id"]: (row["has_analysis_snapshot"], row["duration_days"], row["last_analysis_run_id"])
                for row in rows if row["id"] in expected
            } == expected

        for project_id, (has_snapshot, _, run_id) in expected.items():
            detail = repo.get_project(project_id, include_archived=archived)
            assert detail["has_analysis_snapshot"] is has_snapshot
            assert detail["last_analysis_run_id"] == run_id


def test_legacy_analysis_snapshot_is_visible_in_project_lists_and_details(tmp_path):
    check_legacy_analysis_snapshot_visibility(ProjectRepository(str(tmp_path / "legacy.sqlite3")))


def check_listed_analysis_duration(repo):
    project_id = repo.create_project({"project": {"project_name": "Tied analysis timestamps"}})["id"]
    first = repo.record_analysis(project_id, {"report": {"calculations": {"estimated_duration_days": 18}}})
    current = repo.record_analysis(project_id, {"report": {"calculations": {"estimated_duration_days": 6}}})
    # Imported runs can share a timestamp. Give the earlier run the larger ID to exercise the tie.
    with repo._backend._transaction() as connection:
        connection.execute(
            "UPDATE analysis_runs SET id = ?, created_at = ? WHERE id = ?",
            (f"z-{project_id}", current["last_analysis_at"], first["last_analysis_run_id"]),
        )

    def listed_pairs():
        lists = (repo.list_projects(), repo.query_projects(q="Tied analysis timestamps")["projects"])
        return [
            (row["last_analysis_run_id"], row["duration_days"])
            for rows in lists for row in rows if row["id"] == project_id
        ]

    assert listed_pairs() == [(current["last_analysis_run_id"], 6)] * 2

    # Older workspaces can carry history without the optional last-run link.
    with repo._backend._transaction() as connection:
        connection.execute("UPDATE projects SET last_analysis_run_id = NULL WHERE id = ?", (project_id,))
    assert listed_pairs() == [(None, 18)] * 2


def test_listed_duration_belongs_to_the_saved_analysis(tmp_path):
    check_listed_analysis_duration(ProjectRepository(str(tmp_path / "duration.sqlite3")))


def check_listed_planned_durations(repo):
    sequential = {
        "sequential_adjusted_sample_size": 60,
        "sequential_total_sample_size": 120,
        "sequential_duration_days": 24,
    }
    scenarios = (
        ("Complete", sequential, 12, 12, 24),
        ("Missing per variant", {**sequential, "sequential_adjusted_sample_size": None}, 8, 44, 8),
        ("Missing total", {**sequential, "sequential_total_sample_size": None}, 16, 43, 16),
        ("Missing duration", {"sequential_adjusted_sample_size": 60, "sequential_total_sample_size": 120}, 22, 42, 22),
        ("Report only", {}, None, 11, 11),
        ("Unanalyzed", {}, None, None, None),
    )
    expected = {}
    for name, sequential_fields, fixed_days, report_days, expected_days in scenarios:
        project = repo.create_project({"project": {"project_name": f"Planned duration {name}"}})
        project_id = project["id"]
        expected[project_id] = expected_days
        if report_days is None:
            continue
        analysis = {"report": {"calculations": {"estimated_duration_days": report_days}}}
        if fixed_days is not None:
            analysis["calculations"] = {
                **sequential_fields,
                "results": {"estimated_duration_days": fixed_days},
            }
        repo.record_analysis(project_id, analysis)
        if fixed_days is not None:
            run, = repo.get_project_history(project_id)["analysis_runs"]
            assert run["summary"]["estimated_duration_days"] == expected_days

    listed = {row["id"]: row["duration_days"] for row in repo.list_projects() if row["id"] in expected}
    assert listed == expected

    for direction, days in (("asc", [8, 11, 16, 22, 24, None]), ("desc", [24, 22, 16, 11, 8, None])):
        pages = [
            repo.query_projects(q="Planned duration", sort_by="duration_days", sort_dir=direction, limit=1, offset=offset)
            for offset in range(len(scenarios))
        ]
        assert [page["projects"][0]["duration_days"] for page in pages] == days


def test_listed_planned_durations_match_history_and_determine_page_order(tmp_path):
    check_listed_planned_durations(ProjectRepository(str(tmp_path / "planned.sqlite3")))


def check_tied_project_pages(repo):
    # Restoring the same backup preserves the original name and timestamps on every copy.
    project_ids = [
        repo.create_project({"project": {"project_name": "Identical restored design"}})["id"]
        for _ in range(8)
    ]
    with repo._backend._transaction() as connection:
        connection.execute(
            "UPDATE projects SET updated_at = ? WHERE project_name = ?",
            ("2026-12-01T12:00:00+00:00", "Identical restored design"),
        )
    for sort_by in ("duration_days", "name"):
        pages = [
            repo.query_projects(q="Identical restored design", sort_by=sort_by, limit=1, offset=offset)
            for offset in range(len(project_ids))
        ]
        listed = [page["projects"][0]["id"] for page in pages]
        assert listed == sorted(project_ids, reverse=True)


def test_tied_project_pages_use_the_same_id_order_as_the_date_sorts(tmp_path):
    check_tied_project_pages(ProjectRepository(str(tmp_path / "tied.sqlite3")))
