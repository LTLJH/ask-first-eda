"""Matrix runner: options, resuming interrupted runs, and stopping at a usage limit."""

import importlib.util
import json
from pathlib import Path
import sys

import pytest


pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="The evaluation tools require POSIX fcntl")

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def batch(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    spec = importlib.util.spec_from_file_location("batch_run_under_test", ROOT / "evals/batch_run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "ROOT", tmp_path / "repo")
    monkeypatch.setattr(module, "RETRY_DELAY", 0)
    (tmp_path / "repo/case").mkdir(parents=True)
    return module


def item(**changes):
    return {"case_dir": "case", "flow": "B", "condition": "skill", "opening_style": "current",
            "reps": 2, "run_id_prefix": "t", **changes}


def matrix(tmp_path, *items):
    path = tmp_path / "matrix.json"
    path.write_text(json.dumps(list(items)))
    return path


def write_meta(run, **changes):
    run.mkdir(parents=True, exist_ok=True)
    (run / "meta.json").write_text(json.dumps({
        "end_reason": "simulator_end", "backend": "claude",
        "models": {"analyst": "claude-opus-5-6"}, "efforts": {"analyst": "medium"}, **changes}))


class FakeScripts:
    """Stand in for run_case.py and grade_run.py; `failures` maps (script, run ID) to error texts."""

    def __init__(self, batch, failures=None):
        self.batch, self.failures, self.calls = batch, failures or {}, []

    def __call__(self, args):
        script = Path(args[2]).name
        run_id = args[args.index("--run-id") + 1] if "--run-id" in args else Path(
            args[args.index("--run") + 1]).name
        self.calls.append((script, run_id))
        run = self.batch.ROOT / "evals/runs" / run_id
        cache = self.batch.evaluation_cache(run_id)
        texts = self.failures.get((script, run_id))
        error = texts.pop(0) if texts else None
        if script == "run_case.py":
            assert not run.exists() and not cache.exists(), "run_case.py refuses an existing run ID"
            cache.mkdir(parents=True)
            write_meta(run, end_reason="error" if error else "simulator_end")
        elif script == "grade_run.py" and not error:
            (run / "grade.json").write_text(json.dumps(
                {"grader": {"backend": "claude", "model": "claude-opus-5-6", "effort": "high"}}))
        return (1, error) if error else (0, "")


def run_batch(batch, monkeypatch, path, scripts, *options):
    monkeypatch.setattr(batch, "run_script", scripts)
    return batch.main(["--matrix", str(path), "--jobs", "1", "--batch", "b", *options])


def test_options_reach_the_runner_and_the_grader(batch, tmp_path):
    options = {"backend": "claude", "analyst_model": "m1", "analyst_effort": "e1",
               "simulator_model": "m2", "simulator_effort": "e2",
               "grader_model": "m3", "grader_effort": "e3"}
    job, *_ = batch.load_matrix(matrix(tmp_path, item()), options)

    run, grade = batch.command(job, "run_case.py"), batch.command(job, "grade_run.py")

    for flag, value in (("--backend", "claude"), ("--analyst-model", "m1"), ("--analyst-effort", "e1"),
                        ("--simulator-model", "m2"), ("--simulator-effort", "e2")):
        assert run[run.index(flag) + 1] == value
        assert flag not in grade
    for flag, value in (("--grader-model", "m3"), ("--grader-effort", "e3")):
        assert grade[grade.index(flag) + 1] == value
        assert flag not in run


def test_a_matrix_item_can_name_one_repetition(batch, tmp_path):
    jobs = batch.load_matrix(matrix(tmp_path, item(rep=2, reps=None), item(condition="noskill")), {})

    assert [job["run_id"] for job in jobs] == [
        "t_case_B_skill_current_2", "t_case_B_noskill_current_1", "t_case_B_noskill_current_2"]


def test_duplicate_run_ids_are_rejected(batch, tmp_path):
    with pytest.raises(ValueError, match="Duplicate"):
        batch.load_matrix(matrix(tmp_path, item(), item(rep=1)), {})


def test_resume_reuses_finished_work_and_reruns_interrupted_runs(batch, tmp_path, monkeypatch):
    runs = batch.ROOT / "evals/runs"
    prefix = "t_case_B_skill_current_"
    write_meta(runs / f"{prefix}1")
    (runs / f"{prefix}1/grade.json").write_text("{}")
    write_meta(runs / f"{prefix}2")
    write_meta(runs / f"{prefix}3", end_reason="error")
    (runs / f"{prefix}4").mkdir()
    batch.evaluation_cache(f"{prefix}4").mkdir(parents=True)
    batch.evaluation_cache(f"{prefix}5").mkdir(parents=True)
    scripts = FakeScripts(batch)

    assert run_batch(batch, monkeypatch, matrix(tmp_path, item(reps=6)), scripts) == 0

    assert scripts.calls == [
        ("grade_run.py", f"{prefix}2"),
        *((script, f"{prefix}{rep}") for rep in (3, 4, 5, 6) for script in ("run_case.py", "grade_run.py")),
    ]
    saved = batch.ROOT / "_private/tmp/batches/b/interrupted"
    kept = [path.relative_to(saved) for path in saved.rglob("meta.json")]
    assert [path.parts[0].startswith(f"{prefix}3") for path in kept] == [True]


def test_an_active_run_is_never_moved(batch, tmp_path, monkeypatch):
    run_id = "t_case_B_skill_current_1"
    run, cache = batch.ROOT / "evals/runs" / run_id, batch.evaluation_cache(run_id)
    run.mkdir(parents=True)
    cache.mkdir(parents=True)
    scripts = FakeScripts(batch)

    with batch.lock_role_homes(cache):
        assert run_batch(batch, monkeypatch, matrix(tmp_path, item(rep=1)), scripts) == 1

    assert not scripts.calls
    assert run.is_dir() and cache.is_dir()


def test_usage_limit_stops_the_batch_and_the_same_command_finishes_it(batch, tmp_path, monkeypatch):
    prefix = "t_case_B_skill_current_"
    scripts = FakeScripts(batch, {("run_case.py", f"{prefix}2"): ["You've hit your limit"]})
    path = matrix(tmp_path, item(reps=4))

    assert run_batch(batch, monkeypatch, path, scripts) == 1
    assert scripts.calls == [("run_case.py", f"{prefix}1"), ("grade_run.py", f"{prefix}1"),
                             ("run_case.py", f"{prefix}2")]

    scripts.calls.clear()
    assert run_batch(batch, monkeypatch, path, scripts) == 0
    assert scripts.calls == [(script, f"{prefix}{rep}") for rep in (2, 3, 4)
                             for script in ("run_case.py", "grade_run.py")]


def test_a_transient_error_is_retried_once(batch, tmp_path, monkeypatch):
    run_id = "t_case_B_skill_current_1"
    scripts = FakeScripts(batch, {("run_case.py", run_id): ["API error 529 overloaded"] * 2})

    assert run_batch(batch, monkeypatch, matrix(tmp_path, item(rep=1)), scripts) == 1

    assert scripts.calls == [("run_case.py", run_id)] * 2


def test_a_grading_failure_does_not_repeat_the_analysis(batch, tmp_path, monkeypatch):
    run_id = "t_case_B_skill_current_1"
    scripts = FakeScripts(batch, {("grade_run.py", run_id): ["timeout"]})

    assert run_batch(batch, monkeypatch, matrix(tmp_path, item(rep=1)), scripts) == 0

    assert scripts.calls == [("run_case.py", run_id), ("grade_run.py", run_id), ("grade_run.py", run_id)]


@pytest.mark.parametrize("options", [
    ("--analyst-model", "other"), ("--backend", "codex"), ("--grader-model", "other"),
])
def test_resume_refuses_runs_made_with_other_settings(batch, tmp_path, monkeypatch, options):
    run_id = "t_case_B_skill_current_1"
    path = matrix(tmp_path, item(rep=1))
    scripts = FakeScripts(batch)
    assert run_batch(batch, monkeypatch, path, scripts) == 0
    scripts.calls.clear()

    with pytest.raises(SystemExit, match=run_id):
        run_batch(batch, monkeypatch, path, scripts, *options)

    assert not scripts.calls


def test_dry_run_starts_nothing_and_moves_nothing(batch, tmp_path, monkeypatch, capsys):
    run = batch.ROOT / "evals/runs/t_case_B_skill_current_1"
    write_meta(run, end_reason="error")
    scripts = FakeScripts(batch)

    assert run_batch(batch, monkeypatch, matrix(tmp_path, item()), scripts, "--dry-run") == 0

    assert not scripts.calls
    assert run.is_dir()
    output = capsys.readouterr().out
    assert "interrupted t_case_B_skill_current_1" in output
    assert "new t_case_B_skill_current_2" in output


def test_missing_cleaning_check_runs_without_regrading(batch, tmp_path, monkeypatch):
    run_id = "t_case_B_skill_current_1"
    (batch.ROOT / "case/cleaning_expected.json").write_text("{}")
    run = batch.ROOT / "evals/runs" / run_id
    write_meta(run)
    (run / "grade.json").write_text("{}")
    scripts = FakeScripts(batch)

    assert run_batch(batch, monkeypatch, matrix(tmp_path, item(rep=1)), scripts) == 0

    assert scripts.calls == [("cleaning_check.py", run_id)]
