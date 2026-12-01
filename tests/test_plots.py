"""Tests the starter workspaces for `sbatchman visualize` (benchmarks/blink and benchmarks/qe).

SbatchMan loads plots.json from the working directory and fills one sqlite table per key the
parser returns. The tests rebuild that database in memory from the real (trimmed) Leonardo
results in tests/fixtures/results/ and run every tab's SQL against it. Standard library and pytest.
"""

import importlib.util
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parent.parent
BENCHMARKS = REPO / "benchmarks"
RESULTS = Path(__file__).resolve().parent / "fixtures" / "results" / "leonardo"

# Verified against sbatchman 2.0.4: GET /api/plot_types, and the register_plot(...) calls in
# sbatchman/visualize/utils/plots.py.
PLOT_TYPES = {"line", "bar", "scatter", "histogram", "box", "violin", "heatmap", "pie"}
STATE_CASE = "CASE WHEN experiment LIKE '%noise' THEN 'noise' ELSE 'baseline' END"

# folder -> the job folders (tag, config, job id, variables) its fixtures hold
JOBS = {
    "blink": [
        (
            RESULTS / "crab_run_4" / "blink-noise-4n-1048576B" / "20261110_104331",
            "blink-noise-4n-1048576B",
            "crab_run_4",
            1000001,
            {"nodes": 4, "msgsize": 1048576},
        ),
    ],
    "qe": [
        (
            RESULTS / "crab_qe_2" / "qe-alone-2n" / "20261110_104333",
            "qe-alone-2n",
            "crab_qe_2",
            1000002,
            {"nodes": 2},
        ),
    ],
}

# Real QE experiment names and the state each one has: "" (one experiment, qe-alone), run,
# r1_baseline and r1_noise (qe-noise), and names a user picks (a_baseline, f_ppn2_baseline).
QE_STATES = {
    "": "baseline",
    "run": "baseline",
    "r1_baseline": "baseline",
    "r2_baseline": "baseline",
    "r3_baseline": "baseline",
    "a_baseline": "baseline",
    "f_ppn2_baseline": "baseline",
    "r1_noise": "noise",
    "r2_noise": "noise",
    "r3_noise": "noise",
    "b_incast_2MiB": "noise",
    "e_corun_alltoall": "noise",
    "g_ppn2_incast_2MiB": "noise",
}

# QE job shapes that are not in JOBS (the tests above count the rows of JOBS), as (folder, tag,
# config, job id). Each folder is in tests/fixtures/results/leonardo/crab_qe_4:
# - qe-noise-4n: the six experiments of qe-noise.yaml.
# - qe-user-4n: experiments a user named, one of them with a second app that has its own CSV.
# - qe-partial-4n: three experiments failed and left no CSV, one of them has only data_app_1.csv.
# - qe-failed-4n: every experiment failed.
SCENARIOS = {
    "qe-noise": ("qe-noise-4n", "20261201_100001", 1000003),
    "qe-user": ("qe-user-4n", "20261201_100002", 1000004),
    "qe-partial": ("qe-partial-4n", "20261201_100003", 1000005),
    "qe-failed": ("qe-failed-4n", "20261201_100004", 1000006),
}


class RealJob:
    def __init__(self, base: Path, tag: str, config: str, job_id: int, variables: dict) -> None:
        self.status = "COMPLETED"
        self.tag = tag
        self.config_name = config
        self.job_id = job_id
        self.variables = variables
        self._base = base

    def get_job_base_path(self) -> Path:
        return self._base


def _parse() -> Any:
    spec = importlib.util.spec_from_file_location("sbatchman_parser", BENCHMARKS / "parser.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.parse


def _sql_type(value: Any) -> str:
    if isinstance(value, int):
        return "INTEGER"
    if isinstance(value, float):
        return "REAL"
    return "TEXT"


def _jobs(folder: str, scenario: str | None) -> list[tuple[Path, str, str, int, dict]]:
    if scenario is None:
        return JOBS[folder]
    name, timestamp, job_id = SCENARIOS[scenario]
    return [(RESULTS / "crab_qe_4" / name / timestamp, name, "crab_qe_4", job_id, {"nodes": 4})]


def _database(folder: str, scenario: str | None = None) -> sqlite3.Connection:
    """In-memory copy of what `sbatchman visualize` builds: one table per parse key."""
    parse = _parse()
    tables: dict[str, list[dict[str, Any]]] = {}
    for base, tag, config, job_id, variables in _jobs(folder, scenario):
        for name, rows in (parse(RealJob(base, tag, config, job_id, variables)) or {}).items():
            tables.setdefault(name, []).extend(rows)
    connection = sqlite3.connect(":memory:")
    for name, rows in tables.items():
        columns = ", ".join(f'"{key}" {_sql_type(value)}' for key, value in rows[0].items())
        connection.execute(f"CREATE TABLE {name} ({columns})")
        marks = ", ".join("?" for _ in rows[0])
        connection.executemany(
            f"INSERT INTO {name} VALUES ({marks})", [tuple(r.values()) for r in rows]
        )
    return connection


def _workspace(folder: str) -> dict[str, Any]:
    return json.loads((BENCHMARKS / folder / "plots.json").read_text())


def _tabs() -> list[tuple[str, int]]:
    return [(folder, i) for folder in JOBS for i in range(len(_workspace(folder)["tabs"]))]


def _ids(pairs: list[tuple[str, int]]) -> list[str]:
    return [f"{folder}-{i}" for folder, i in pairs]


def _run(
    folder: str, sql: str, scenario: str | None = None
) -> tuple[list[str], list[tuple[Any, ...]]]:
    cursor = _database(folder, scenario).execute(sql)
    return [column[0] for column in cursor.description], cursor.fetchall()


def _dicts(columns: list[str], rows: list[tuple[Any, ...]]) -> list[dict[str, Any]]:
    return [dict(zip(columns, row, strict=True)) for row in rows]


def _seeded(rows: list[tuple[str, str, float]]) -> sqlite3.Connection:
    """An app_0 table with the columns the QE plots read; one (tag, experiment, wall time) per row."""
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE app_0 (run_id INTEGER, msg_size INTEGER, "
        '"0_wall_time_seconds" REAL, tag TEXT, experiment TEXT)'
    )
    connection.executemany(
        "INSERT INTO app_0 VALUES (?, 0, ?, ?, ?)",
        [(i + 1, wall, tag, experiment) for i, (tag, experiment, wall) in enumerate(rows)],
    )
    return connection


def _seeded_tab(index: int, rows: list[tuple[str, str, float]]) -> list[dict[str, Any]]:
    cursor = _seeded(rows).execute(_workspace("qe")["tabs"][index]["sql"])
    return _dicts([column[0] for column in cursor.description], cursor.fetchall())


@pytest.mark.parametrize("folder", list(JOBS))
def test_workspace_has_the_visualize_shape(folder: str) -> None:
    workspace = _workspace(folder)

    assert workspace["version"] == 3
    assert workspace["activeTabIndex"] == 0
    assert workspace["style"] == {}
    assert workspace["script_paths"] == []
    assert len(workspace["tabs"]) >= 2


@pytest.mark.parametrize(("folder", "index"), _tabs(), ids=_ids(_tabs()))
def test_tab_is_a_complete_labelled_plot(folder: str, index: int) -> None:
    tab = _workspace(folder)["tabs"][index]

    assert tab["database"] == "data"
    assert tab["sql"].strip()
    assert tab["plotType"] in PLOT_TYPES
    for key in ("label", "chartTitle", "xLabel", "yLabel"):
        assert isinstance(tab[key], str) and tab[key].strip(), key
    assert isinstance(tab["x"], str) and tab["x"]
    assert isinstance(tab["y"], list) and tab["y"]
    assert isinstance(tab["group"], list)


@pytest.mark.parametrize(("folder", "index"), _tabs(), ids=_ids(_tabs()))
def test_tab_sql_runs_on_the_real_results(folder: str, index: int) -> None:
    tab = _workspace(folder)["tabs"][index]

    columns, rows = _run(folder, tab["sql"])

    assert len(rows) >= 1
    assert len(columns) == len(set(columns))


@pytest.mark.parametrize(("folder", "index"), _tabs(), ids=_ids(_tabs()))
def test_tab_columns_exist_in_the_query_result(folder: str, index: int) -> None:
    tab = _workspace(folder)["tabs"][index]

    columns, _ = _run(folder, tab["sql"])

    named = [tab["x"], *tab["y"], *tab["group"]]
    assert [name for name in named if name not in columns] == []


@pytest.mark.parametrize(("folder", "index"), _tabs(), ids=_ids(_tabs()))
def test_tab_plots_numbers_on_y(folder: str, index: int) -> None:
    tab = _workspace(folder)["tabs"][index]

    columns, rows = _run(folder, tab["sql"])

    for name in tab["y"]:
        values = [row[columns.index(name)] for row in rows]
        assert all(isinstance(v, int | float) for v in values), name


def test_state_expression_labels_blink_baseline_and_noise() -> None:
    connection = _database("blink")

    states = {v for (v,) in connection.execute(f"SELECT DISTINCT {STATE_CASE} FROM app_0")}

    assert states == {"baseline", "noise"}


def test_state_expression_labels_qe_alone_as_baseline() -> None:
    connection = _database("qe")

    states = {v for (v,) in connection.execute(f"SELECT DISTINCT {STATE_CASE} FROM app_0")}

    assert states == {"baseline"}


def test_every_blink_tab_uses_the_state_expression() -> None:
    for tab in _workspace("blink")["tabs"]:
        assert STATE_CASE in tab["sql"], tab["label"]


def test_every_qe_tab_has_a_state_column() -> None:
    for tab in _workspace("qe")["tabs"]:
        columns, _ = _run("qe", tab["sql"])
        assert "state" in columns, tab["label"]
        assert "state" in tab["group"] or "kind" in tab["group"], tab["label"]


def test_the_qe_state_is_baseline_for_run_and_any_name_with_baseline_else_noise() -> None:
    wall = _seeded_tab(0, [("job", name, 10.0) for name in QE_STATES])

    # a job with one experiment has experiment "" (the parser): the plot calls it "run"
    assert {row["experiment_name"]: row["state"] for row in wall} == {
        (name or "run"): state for name, state in QE_STATES.items()
    }


@pytest.mark.parametrize(
    ("scenario", "experiments"),
    [
        ("qe-noise", ["r1_baseline", "r1_noise", "r2_baseline", "r2_noise", "r3_baseline", "r3_noise"]),
        (
            "qe-user",
            ["a_baseline", "b_incast_2MiB", "e_corun_alltoall", "f_ppn2_baseline", "g_ppn2_incast_2MiB"],
        ),
        ("qe-partial", ["f_ppn2_baseline"]),
    ],
)
def test_the_qe_wall_time_tab_classifies_each_experiment_of_a_real_job(
    scenario: str, experiments: list[str]
) -> None:
    tab = _workspace("qe")["tabs"][0]

    columns, rows = _run("qe", tab["sql"], scenario)

    seen = {row["experiment_name"]: row["state"] for row in _dicts(columns, rows)}
    assert sorted(seen) == sorted(experiments)
    assert seen == {name: QE_STATES[name] for name in experiments}


def test_the_qe_average_tab_keeps_a_users_variants_apart_and_merges_repetitions() -> None:
    rows = [
        ("job", "f_ppn2_baseline", 10.0),
        ("job", "a_baseline", 20.0),
        ("job", "r1_baseline", 30.0),
        ("job", "r2_baseline", 50.0),
        ("job", "r1_noise", 60.0),
        ("job", "r2_noise", 80.0),
        ("other", "r1_baseline", 1.0),
    ]

    averages = {
        (row["tag"], row["kind"]): (row["state"], row["avg_wall_time_s"])
        for row in _seeded_tab(1, rows)
    }

    assert averages == {
        ("job", "f_ppn2_baseline"): ("baseline", 10.0),
        ("job", "a_baseline"): ("baseline", 20.0),
        ("job", "baseline"): ("baseline", 40.0),
        ("job", "noise"): ("noise", 70.0),
        ("other", "baseline"): ("baseline", 1.0),
    }


def test_the_qe_average_tab_of_a_qe_noise_job_has_one_baseline_and_one_noise_bar() -> None:
    tab = _workspace("qe")["tabs"][1]

    columns, rows = _run("qe", tab["sql"], "qe-noise")

    result = _dicts(columns, rows)
    assert {(row["tag"], row["state"]) for row in result} == {
        ("qe-noise-4n", "baseline"),
        ("qe-noise-4n", "noise"),
    }
    assert len(result) == 2


@pytest.mark.parametrize("scenario", ["qe-noise", "qe-user", "qe-partial"])
@pytest.mark.parametrize("index", [0, 1])
def test_the_qe_tabs_run_on_every_job_shape_and_plot_the_wall_time(scenario: str, index: int) -> None:
    tab = _workspace("qe")["tabs"][index]

    columns, rows = _run("qe", tab["sql"], scenario)

    assert rows
    for name in tab["y"]:
        assert all(isinstance(row[columns.index(name)], float) for row in rows)
    named = [tab["x"], *tab["y"], *tab["group"]]
    assert [name for name in named if name not in columns] == []


def test_the_parser_keeps_an_experiment_that_has_only_data_app_1() -> None:
    name, timestamp, job_id = SCENARIOS["qe-partial"]
    base = RESULTS / "crab_qe_4" / name / timestamp

    tables = _parse()(RealJob(base, name, "crab_qe_4", job_id, {"nodes": 4}))

    assert {row["experiment"] for row in tables["app_0"]} == {"f_ppn2_baseline"}
    assert {row["experiment"] for row in tables["app_1"]} == {"e_corun_alltoall"}
    assert "1_Avg-Duration_s" in tables["app_1"][0]


def test_the_parser_returns_nothing_for_a_job_whose_experiments_all_failed(
    capsys: pytest.CaptureFixture[str],
) -> None:
    name, timestamp, job_id = SCENARIOS["qe-failed"]
    base = RESULTS / "crab_qe_4" / name / timestamp

    assert _parse()(RealJob(base, name, "crab_qe_4", job_id, {"nodes": 4})) is None
    assert capsys.readouterr().err == ""
    assert _database("qe", "qe-failed").execute("SELECT name FROM sqlite_master").fetchall() == []


def test_blink_baseline_vs_noise_tab_gives_both_states_in_milliseconds() -> None:
    tab = _workspace("blink")["tabs"][0]

    columns, rows = _run("blink", tab["sql"])

    by_state = {row[columns.index("state")]: row[columns.index(tab["y"][0])] for row in rows}
    assert set(by_state) == {"baseline", "noise"}
    # the real Avg-Duration is about 0.001 s: a millisecond value is about 1, never 0.001
    assert all(0.1 < value < 10 for value in by_state.values())
    assert tab["x"] == "msg_size"
    assert "state" in tab["group"]


def test_blink_per_repetition_tab_has_the_three_repetitions_for_each_state() -> None:
    tab = _workspace("blink")["tabs"][1]

    columns, rows = _run("blink", tab["sql"])

    pairs = {(row[columns.index("state")], row[columns.index("rep")]) for row in rows}
    assert pairs == {(s, r) for s in ("baseline", "noise") for r in ("r1", "r2", "r3")}
    assert tab["x"] == "rep"
    assert "state" in tab["group"]


def test_qe_wall_time_tab_has_one_point_per_run() -> None:
    tab = _workspace("qe")["tabs"][0]

    columns, rows = _run("qe", tab["sql"])

    assert tab["x"] == "run_id"
    assert tab["y"] == ["wall_time_s"]
    assert {"state", "tag"} <= set(tab["group"])
    assert sorted(row[columns.index("run_id")] for row in rows) == list(range(1, 11))
    assert all(17 < row[columns.index("wall_time_s")] < 19 for row in rows)


def test_qe_average_tab_is_a_bar_chart_of_the_mean_per_tag_and_state() -> None:
    tab = _workspace("qe")["tabs"][1]

    columns, rows = _run("qe", tab["sql"])

    assert tab["plotType"] == "bar"
    assert len(rows) == 1
    row = dict(zip(columns, rows[0], strict=True))
    assert row["tag"] == "qe-alone-2n"
    assert row["state"] == "baseline"
    assert row["avg_wall_time_s"] == pytest.approx(17.78)


def test_blink_baseline_vs_noise_tab_keeps_jobs_apart_by_tag() -> None:
    tab = _workspace("blink")["tabs"][0]
    select, _, rest = tab["sql"].partition(" FROM ")
    group_by = rest.split(" GROUP BY ", 1)[1].split(" ORDER BY ", 1)[0]

    assert "tag" in [part.strip() for part in select.split(",")]
    assert "tag" in [part.strip() for part in group_by.split(",")]
    assert "tag" in tab["group"]


def test_blink_baseline_vs_noise_tab_does_not_average_two_jobs_together() -> None:
    tab = _workspace("blink")["tabs"][0]
    connection = _database("blink")
    connection.execute("CREATE TABLE other AS SELECT * FROM app_0")
    connection.execute("UPDATE other SET tag = 'other-job', \"0_Avg-Duration_s\" = \"0_Avg-Duration_s\" * 100")
    connection.execute("INSERT INTO app_0 SELECT * FROM other")

    cursor = connection.execute(tab["sql"])
    columns = [c[0] for c in cursor.description]
    by_tag: dict[str, list[float]] = {}
    for row in cursor.fetchall():
        by_tag.setdefault(row[columns.index("tag")], []).append(row[columns.index("avg_duration_ms")])

    assert set(by_tag) == {"blink-noise-4n-1048576B", "other-job"}
    assert max(by_tag["blink-noise-4n-1048576B"]) < 10 < min(by_tag["other-job"])


def test_blink_per_repetition_tab_keeps_jobs_apart_by_tag() -> None:
    tab = _workspace("blink")["tabs"][1]
    select, _, rest = tab["sql"].partition(" FROM ")
    group_by = rest.split(" GROUP BY ", 1)[1].split(" ORDER BY ", 1)[0]

    assert "tag" in [part.strip() for part in select.split(",")]
    assert "tag" in [part.strip() for part in group_by.split(",")]
    assert "tag" in tab["group"]


def test_blink_per_repetition_tab_does_not_average_two_jobs_together() -> None:
    tab = _workspace("blink")["tabs"][1]
    connection = _database("blink")
    connection.execute("CREATE TABLE other AS SELECT * FROM app_0")
    connection.execute(
        "UPDATE other SET tag = 'other-job', \"0_Avg-Duration_s\" = \"0_Avg-Duration_s\" * 100"
    )
    connection.execute("INSERT INTO app_0 SELECT * FROM other")

    cursor = connection.execute(tab["sql"])
    columns = [c[0] for c in cursor.description]
    by_tag: dict[str, list[float]] = {}
    for row in cursor.fetchall():
        by_tag.setdefault(row[columns.index("tag")], []).append(
            row[columns.index("avg_duration_ms")]
        )

    assert set(by_tag) == {"blink-noise-4n-1048576B", "other-job"}
    assert max(by_tag["blink-noise-4n-1048576B"]) < 10 < min(by_tag["other-job"])
