"""Run and grade a JSON matrix of evaluations. Repeat the same command to resume it."""

import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time


# Allow the CLI to run with Python -I while importing the sibling tools.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_case import (BACKENDS, DEFAULT_BACKEND, ROOT, evaluation_cache, identifier,
                      lock_role_homes, role_settings)


PYTHON = ROOT / ".venv/bin/python"
RETRY_DELAY = 120
TRANSIENT = re.compile(r"rate limit|\b(?:429|500|502|503|529)\b|overloaded|timeout|timed out", re.I)
USAGE_LIMIT = re.compile(r"hit your\b.*\blimit|(?:usage|session|weekly|5-hour) limit|limit reached", re.I)
REQUIRED = ("case_dir", "flow", "condition", "opening_style", "run_id_prefix")
RUN_OPTIONS = ("backend", "analyst_model", "analyst_effort", "simulator_model", "simulator_effort",
               "max_turns", "prior_summary")
GRADE_OPTIONS = ("grader_model", "grader_effort")


def load_matrix(path, options):
    """Expand the matrix into jobs. `rep` names one repetition; `reps` asks for 1 to N."""
    items = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise ValueError("The matrix must be a JSON array of objects")
    jobs = []
    for item in items:
        if missing := [key for key in REQUIRED if key not in item]:
            raise ValueError(f"Missing matrix fields: {', '.join(missing)}")
        count = item.get("rep") or item.get("reps")
        if type(count) is not int or count < 1:
            raise ValueError("Each matrix item needs a positive integer rep or reps")
        for rep in [count] if item.get("rep") else range(1, count + 1):
            run_id = identifier("_".join(str(part) for part in (
                item["run_id_prefix"], Path(item["case_dir"]).name, item["flow"], item["condition"],
                item["opening_style"], rep)))
            jobs.append({**item, **options, "rep": rep, "run_id": run_id})
    run_ids = [job["run_id"] for job in jobs]
    if duplicates := sorted({run_id for run_id in run_ids if run_ids.count(run_id) > 1}):
        raise ValueError(f"Duplicate run IDs: {', '.join(duplicates)}")
    return jobs


def run_dir(job):
    return ROOT / "evals/runs" / job["run_id"]


def command(job, script):
    args = [str(PYTHON), "-I", str(ROOT / "evals" / script)]
    options = ()
    if script == "run_case.py":
        args += ["--case-dir", str((ROOT / job["case_dir"]).resolve()), "--flow", job["flow"],
                 "--condition", job["condition"], "--opening-style", job["opening_style"],
                 "--run-id", job["run_id"]]
        options = RUN_OPTIONS
    else:
        args += ["--run", str(run_dir(job))]
        if script == "grade_run.py":
            options = GRADE_OPTIONS
    for key in options:
        if job.get(key) is not None:
            args += [f"--{key.replace('_', '-')}", str(job[key])]
    return args


def read_object(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def job_state(job):
    run = run_dir(job)
    if (run / "grade.json").is_file():
        needs_cleaning = (ROOT / job["case_dir"] / "cleaning_expected.json").is_file()
        return "clean" if needs_cleaning and not (run / "cleaning_check.json").is_file() else "done"
    # The runner writes meta.json last, so its absence means that the process was killed.
    if read_object(run / "meta.json").get("end_reason", "error") != "error":
        return "grade"
    return "interrupted" if run.exists() or evaluation_cache(job["run_id"]).exists() else "new"


def setting_conflicts(job):
    """Compare finished work with this command so that one matrix never mixes settings."""
    meta = read_object(run_dir(job) / "meta.json")
    if not meta or job_state(job) == "interrupted":
        return []
    backend = job.get("backend") or DEFAULT_BACKEND
    pairs = [("backend", backend, meta.get("backend") or "codex")]
    for role in ("analyst", "simulator"):
        model, effort = role_settings(backend, role, job.get(f"{role}_model"), job.get(f"{role}_effort"))
        pairs += [(f"{role} model", model, meta.get("models", {}).get(role)),
                  (f"{role} effort", effort, meta.get("efforts", {}).get(role))]
    model, effort = role_settings(backend, "grader", job.get("grader_model"), job.get("grader_effort"))
    grader = read_object(run_dir(job) / "grade.json").get("grader") or {}
    pairs += [("grader model", model, grader.get("model")), ("grader effort", effort, grader.get("effort"))]
    return [f"{job['run_id']}: {name} is {found}, not {wanted}"
            for name, wanted, found in pairs if found is not None and found != wanted]


def set_aside(job, folder):
    """Keep the record of an interrupted run and free its ID. Raise BlockingIOError if it is active."""
    run, cache = run_dir(job), evaluation_cache(job["run_id"])
    number = 1
    while (target := folder / f"{job['run_id']}-{number}").exists():
        number += 1

    def move():
        target.mkdir(parents=True)
        for name, source in (("run", run), ("cache", cache)):
            if source.exists():
                source.rename(target / name)

    if cache.exists():
        with lock_role_homes(cache, nonblocking=True):
            move()
    else:
        move()


def run_script(args):
    result = subprocess.run(args, cwd=ROOT, text=True, capture_output=True, check=False)
    return result.returncode, result.stdout + result.stderr


def execute(job, interrupted):
    """Return an empty string on success, or the error text."""
    for attempt in (1, 2):
        try:
            state = job_state(job)
            if state == "interrupted":
                set_aside(job, interrupted)
                state = "new"
        except BlockingIOError:
            return "Another process is using this run"
        except OSError as error:
            return f"Could not set the interrupted run aside: {error}"
        scripts = {"new": ["run_case.py", "grade_run.py"], "grade": ["grade_run.py"]}.get(state, [])
        if (ROOT / job["case_dir"] / "cleaning_expected.json").is_file() and state != "done":
            scripts.append("cleaning_check.py")
        for script in scripts:
            code, text = run_script(command(job, script))
            if code:
                break
        else:
            return ""
        if attempt == 2 or USAGE_LIMIT.search(text) or not TRANSIENT.search(text):
            return text[-4000:] or f"{script} exited with code {code}"
        time.sleep(RETRY_DELAY)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", required=True, type=Path)
    parser.add_argument("--jobs", type=int, default=3, help="Runs at the same time")
    parser.add_argument("--batch", default=time.strftime("%Y%m%d-%H%M%S"),
                        help="Log folder name under _private/tmp/batches")
    parser.add_argument("--backend", choices=BACKENDS)
    for key in (*RUN_OPTIONS[1:5], *GRADE_OPTIONS):
        parser.add_argument(f"--{key.replace('_', '-')}")
    parser.add_argument("--max-turns", type=int)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.jobs < 1 or (args.max_turns is not None and args.max_turns < 1):
        parser.error("--jobs and --max-turns must be at least 1")
    options = {key: getattr(args, key) for key in (*RUN_OPTIONS[:6], *GRADE_OPTIONS)
               if getattr(args, key) is not None}
    jobs = load_matrix(args.matrix, options)
    if conflicts := [line for job in jobs for line in setting_conflicts(job)]:
        raise SystemExit("Existing runs use other settings:\n" + "\n".join(conflicts))
    states = {job["run_id"]: job_state(job) for job in jobs}
    pending = [job for job in jobs if states[job["run_id"]] != "done"]
    if args.dry_run:
        for job in jobs:
            print(f"{states[job['run_id']]} {job['run_id']}")
        for job in pending[:1]:
            for script in ("run_case.py", "grade_run.py"):
                print(f"Example: {shlex.join(command(job, script))}")
        print(f"Dry run: {len(pending)} to do, {len(jobs) - len(pending)} done")
        return 0

    folder = ROOT / "_private/tmp/batches" / identifier(args.batch)
    folder.mkdir(parents=True, exist_ok=True)
    queue, active = iter(pending), {}
    finished = failed = 0
    stopped = None
    with ThreadPoolExecutor(max_workers=args.jobs) as pool, (folder / "progress.jsonl").open(
        "a", encoding="utf-8"
    ) as progress:
        while True:
            while not stopped and len(active) < args.jobs and (job := next(queue, None)):
                active[pool.submit(execute, job, folder / "interrupted")] = job
            if not active:
                break
            for future in wait(active, return_when=FIRST_COMPLETED).done:
                job, error = active.pop(future), future.result()
                finished += 1
                failed += bool(error)
                print(json.dumps({"run_id": job["run_id"], "status": "failed" if error else "complete",
                                  "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "error": error or None},
                                 ensure_ascii=False), file=progress, flush=True)
                print(f"{'FAIL' if error else 'COMPLETE'} {job['run_id']}", flush=True)
                if USAGE_LIMIT.search(error):
                    stopped = "Usage limit reached"
                elif failed > 1 and failed / finished > 0.10:
                    stopped = stopped or "Too many failures"
    left = len(pending) - finished
    if stopped:
        print(f"{stopped}. Repeat the same command to resume.")
    print(f"Finished {finished}, failed {failed}, not started {left}")
    return 1 if failed or left else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        sys.exit(f"Batch failed: {error}")
