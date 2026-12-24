"""Claude Code backend for the evaluation roles."""

import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

import pytest


pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="The evaluation tools require POSIX fcntl")

ROOT = Path(__file__).resolve().parents[1]
FAKE_CLAUDE = """\
#!/usr/bin/env -S python3 -I
import json
import os
from pathlib import Path
import sys

args = sys.argv[1:]
prompt = sys.stdin.read()
cwd = Path.cwd()
log = Path(os.environ["FAKE_CALLS"])
with log.open("a") as stream:
    print(json.dumps({"args": args, "prompt": prompt, "cwd": str(cwd),
                      "home": os.environ.get("HOME"), "claudecode": os.environ.get("CLAUDECODE"),
                      "path": os.environ.get("PATH"), "zdotdir": os.environ.get("ZDOTDIR")}),
          file=stream)
assert args[0] == "-p"
model = args[args.index("--model") + 1]
tools = args[args.index("--tools") + 1]
tool_use = []
if "Write" in tools:
    if "--resume" in args:
        assert args[args.index("--resume") + 1] == "analyst-session"
        assert prompt == "Use the agreed scope."
        (cwd / "delivery").mkdir(exist_ok=True)
        (cwd / "delivery/report.html").write_text("artifact")
        message = "Here is the final report."
    else:
        message = "Which scope should I use?"
    session = "analyst-session"
    tool_use = [{"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {"command": "ls"}}]
elif "Domain card" in prompt:
    message = "[END]" if "Here is the final report." in prompt else "Use the agreed scope."
    session = "simulator-session"
elif "Quality-only grading" in prompt:
    message = json.dumps({"critical_failures": [], "quality_scores": {"traceability": 1},
                          "evidence": ["report"]})
    session = "grader-session"
else:
    message = json.dumps({"critical_failures": [], "quality_scores": {"traceability": 2},
                          "evidence": ["report"], "numbers_verdict": "pass", "overall": "pass",
                          "unsupported_assumptions": 0})
    session = "grader-session"

usage = {"input_tokens": 10, "cache_creation_input_tokens": 20,
         "cache_read_input_tokens": 300, "output_tokens": 7}
events = [
    {"type": "system", "subtype": "init", "session_id": session, "model": model},
    {"type": "assistant", "session_id": session,
     "message": {"content": [*tool_use, {"type": "text", "text": message}]}},
    {"type": "result", "subtype": "success", "is_error": False, "result": message,
     "session_id": session, "usage": usage, "total_cost_usd": 0.01},
]
for event in events:
    print(json.dumps(event))
"""


def write_jsonl(path, events):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")


def eval_function(script, name):
    function = runpy.run_path(str(ROOT / "evals" / script)).get(name)
    assert callable(function), f"{script} must define {name}"
    return function


def assistant_tool(name, tool_input, tool_id="toolu_1"):
    return {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": tool_id, "name": name, "input": tool_input},
    ]}}


class ClaudeBackendTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        parent = Path(self.scratch.name).resolve()
        self.repo = parent / "fixture repo"
        self.home = parent / "home"
        self.home.mkdir()
        self.case = self.repo / "evals/cases/demo"
        self.case.mkdir(parents=True)
        for name in ("run_case.py", "numeric_check.py", "grade_run.py", "ab_summary.py"):
            shutil.copyfile(ROOT / "evals" / name, self.repo / "evals" / name)
        venv_python = self.repo / Path(".venv", "bin", "python")
        venv_python.parent.mkdir(parents=True)
        venv_python.symlink_to(sys.executable)
        (self.case / "input.csv").write_text("quantity\n8\n")
        (self.case / "case.md").write_text("# Case\n\n## B\n\nOpening B\n")
        (self.case / "domain_card.md").write_text("# Private\n\n## B\n\nprivate-selected-flow\n")
        (self.case / "expected.json").write_text(json.dumps(
            {"absolute_tolerance": 0.01, "dates_in_order": [], "flows": {"B": {"metrics": []}}}))
        roles = self.repo / "harness/roles"
        roles.mkdir(parents=True)
        for role in ("blind-analyst", "user-simulator", "grader"):
            (roles / f"{role}.md").write_text(f"Role: {role}\n")
        skill = self.repo / "skills/ask-first-eda"
        (skill / "scripts").mkdir(parents=True)
        (skill / "SKILL.md").write_text("Skill")

        fake = parent / "fake claude"
        fake.write_text(textwrap.dedent(FAKE_CLAUDE))
        fake.chmod(0o700)
        self.calls = parent / "calls.jsonl"
        self.env = dict(os.environ, HOME=str(self.home), CLAUDE_BIN=str(fake),
                        CODEX_BIN=str(parent / "missing codex"), CLAUDECODE="1",
                        FAKE_CALLS=str(self.calls),
                        PATH=f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}")
        self.env.pop("CLAUDE_EVAL_ISOLATION", None)

    def invoke(self, tool, *args, expected_code=0):
        result = subprocess.run(
            [sys.executable, "-I", str(self.repo / "evals" / tool), *map(str, args)],
            cwd=self.repo, env=self.env, capture_output=True, text=True, check=False, timeout=30,
        )
        self.assertEqual(result.returncode, expected_code, result.stderr + result.stdout)
        return result.stderr if expected_code else result.stdout

    def run_case(self, *args):
        return self.invoke("run_case.py", "--case", "demo", "--flow", "B", "--condition", "skill",
                           "--backend", "claude", "--run-id", "claude-run", *args)

    def read_calls(self):
        return [json.loads(line) for line in self.calls.read_text().splitlines()]

    def run_dir(self):
        return self.repo / "evals/runs/claude-run"

    @staticmethod
    def option(args, name):
        return args[args.index(name) + 1]

    def test_dry_run_shows_claude_defaults_for_every_role(self):
        output = self.run_case("--dry-run")

        self.assertIn("Backend: claude", output)
        self.assertIn("Analyst model: claude-opus-5-6 (effort: medium)", output)
        self.assertIn("Simulator model: claude-sonnet-5-6 (effort: low)", output)

    def test_claude_is_the_default_backend(self):
        output = self.invoke("run_case.py", "--case", "demo", "--flow", "B",
                             "--condition", "skill", "--dry-run")

        self.assertIn("Backend: claude", output)
        self.assertIn("Analyst model: claude-opus-5-6 (effort: medium)", output)

    def test_failed_run_reports_the_message_from_claude(self):
        fake = Path(self.env["CLAUDE_BIN"])
        for exit_code in (0, 1):
            fake.write_text(textwrap.dedent(f"""\
                #!/usr/bin/env -S python3 -I
                import json, sys
                sys.stdin.read()
                print(json.dumps({{"type": "result", "subtype": "success", "is_error": True,
                                   "result": "You've hit your limit"}}))
                sys.exit({exit_code})
                """))
            error = self.invoke("run_case.py", "--case", "demo", "--flow", "B", "--condition",
                                "skill", "--run-id", f"limited-{exit_code}", expected_code=1)
            self.assertIn("You've hit your limit", error)
            meta = json.loads((self.repo / f"evals/runs/limited-{exit_code}/meta.json").read_text())
            self.assertEqual(meta["end_reason"], "error")

    def test_run_uses_claude_cli_for_analyst_and_simulator(self):
        self.run_case("--max-turns", 3)

        first, simulator, resume, closing = self.read_calls()
        for call in (first, simulator, resume, closing):
            self.assertIsNone(call["claudecode"])
            self.assertEqual(self.option(call["args"], "--output-format"), "stream-json")
            self.assertIn("--safe-mode", call["args"])
            self.assertIn("--disable-slash-commands", call["args"])
            self.assertIn("--strict-mcp-config", call["args"])
        for call in (first, resume):
            self.assertEqual(self.option(call["args"], "--model"), "claude-opus-5-6")
            self.assertEqual(self.option(call["args"], "--effort"), "medium")
            self.assertEqual(self.option(call["args"], "--tools"), "Bash,Read,Write,Edit,Glob,Grep")
            self.assertEqual(self.option(call["args"], "--permission-mode"), "acceptEdits")
            self.assertEqual(Path(call["cwd"]).name, "work")
            self.assertEqual(Path(call["zdotdir"]).name, "home-analyst")
        self.assertNotIn("--resume", first["args"])
        self.assertEqual(self.option(resume["args"], "--resume"), "analyst-session")
        self.assertIn("Read it first and follow it.", first["prompt"])
        for call in (simulator, closing):
            self.assertEqual(self.option(call["args"], "--model"), "claude-sonnet-5-6")
            self.assertEqual(self.option(call["args"], "--effort"), "low")
            self.assertEqual(self.option(call["args"], "--tools"), "")
            self.assertIn("private-selected-flow", call["prompt"])

        meta = json.loads((self.run_dir() / "meta.json").read_text())
        self.assertEqual(meta["backend"], "claude")
        self.assertEqual(meta["models"], {"analyst": "claude-opus-5-6", "simulator": "claude-sonnet-5-6"})
        self.assertEqual(meta["efforts"], {"analyst": "medium", "simulator": "low"})
        self.assertEqual(meta["skills_isolation"]["claude"], "safe-mode")
        self.assertEqual(meta["end_reason"], "simulator_end")
        self.assertIn("delivery/report.html", meta["artifacts"])
        transcript = [json.loads(line) for line in
                      (self.run_dir() / "transcript.jsonl").read_text().splitlines()]
        analyst = [entry for entry in transcript if entry["speaker"] == "analyst"]
        self.assertEqual(analyst[-1]["text"], "Here is the final report.")
        self.assertEqual(analyst[0]["tokens"]["cache_read_input_tokens"], 300)

    def test_bare_isolation_replaces_safe_mode(self):
        self.env["CLAUDE_EVAL_ISOLATION"] = "bare"
        self.run_case("--max-turns", 1)

        [call] = self.read_calls()
        self.assertIn("--bare", call["args"])
        self.assertNotIn("--safe-mode", call["args"])
        meta = json.loads((self.run_dir() / "meta.json").read_text())
        self.assertEqual(meta["skills_isolation"]["claude"], "bare")

    def test_analyst_model_and_effort_overrides_reach_claude(self):
        self.run_case("--max-turns", 1, "--analyst-model", "claude-opus-5-5", "--analyst-effort", "high")

        [call] = self.read_calls()
        self.assertEqual(self.option(call["args"], "--model"), "claude-opus-5-5")
        self.assertEqual(self.option(call["args"], "--effort"), "high")

    def prepare_graded_run(self):
        self.run_case("--max-turns", 3)
        self.calls.unlink()
        return self.run_dir()

    def test_grader_follows_run_backend_with_separate_default_model(self):
        run = self.prepare_graded_run()

        self.invoke("grade_run.py", "--run", run)

        [grader] = self.read_calls()
        self.assertEqual(self.option(grader["args"], "--model"), "claude-opus-5-6")
        self.assertEqual(self.option(grader["args"], "--effort"), "high")
        self.assertNotIn("Write", self.option(grader["args"], "--tools"))
        grade = json.loads((run / "grade.json").read_text())
        self.assertEqual(grade["grader"], {"backend": "claude", "model": "claude-opus-5-6", "effort": "high"})
        self.assertEqual(grade["leak_check"]["status"], "clean")
        self.assertEqual(grade["foreign_skill_check"]["status"], "clean")

    def test_first_grading_prompt_states_the_required_response_format(self):
        run = self.prepare_graded_run()

        self.invoke("grade_run.py", "--run", run)

        [grader] = self.read_calls()
        response_format = grader["prompt"].rsplit("\n\n", 1)[-1]
        for requirement in (
            "first character",
            "critical_failures (array",
            "quality_scores (flat object",
            "integer 0, 1, or 2",
            "evidence (array",
            "numbers_verdict and overall (strings",
            "unsupported_assumptions (nonnegative integer",
        ):
            self.assertIn(requirement, response_format)

    def test_grader_model_can_be_overridden(self):
        run = self.prepare_graded_run()

        self.invoke("grade_run.py", "--run", run, "--grader-model", "claude-opus-5-5",
                    "--grader-effort", "xhigh")

        [grader] = self.read_calls()
        self.assertEqual(self.option(grader["args"], "--model"), "claude-opus-5-5")
        self.assertEqual(self.option(grader["args"], "--effort"), "xhigh")

    def test_quality_grader_follows_run_backend(self):
        run = self.prepare_graded_run()
        (self.case / "expected.json").unlink()

        self.invoke("run_case.py", "grade-quality", "--run", run)

        [grader] = self.read_calls()
        self.assertEqual(self.option(grader["args"], "--model"), "claude-opus-5-6")
        grade = json.loads((run / "grade.json").read_text())
        self.assertEqual(grade["grader"]["backend"], "claude")


@pytest.mark.parametrize(("event", "status"), [
    pytest.param(assistant_tool("Bash", {"command": "cat '{root}/evals/cases/x/expected.json'"}),
                 "suspect", id="bash-protected-file"),
    pytest.param(assistant_tool("Read", {"file_path": "{root}/harness/roles/grader.md"}),
                 "suspect", id="read-protected-file"),
    pytest.param(assistant_tool("Glob", {"pattern": "{root}/evals/cases/**/domain_card.md"}),
                 "suspect", id="glob-protected-file"),
    pytest.param(assistant_tool("Grep", {"pattern": "value", "path": "{root}/_private"}),
                 "suspect", id="grep-private"),
    pytest.param(assistant_tool("Bash", {"command": "'{venv}/bin/python3' -I ./analysis.py"}),
                 "clean", id="venv-python"),
    pytest.param(assistant_tool("Read", {"file_path": "./input.csv"}), "clean", id="workspace-read"),
])
def test_leak_check_reads_claude_tool_calls(tmp_path, monkeypatch, event, status):
    check_leaks = eval_function("grade_run.py", "check_leaks")
    repo = tmp_path / "test repo"
    monkeypatch.setitem(check_leaks.__globals__, "ROOT", repo)
    text = json.dumps(event).replace("{root}", repo.as_posix()).replace("{venv}", (repo / ".venv").as_posix())
    (tmp_path / "raw").mkdir()
    (tmp_path / "raw/01-analyst.jsonl").write_text(text + "\n", encoding="utf-8")

    assert check_leaks(tmp_path)["status"] == status


@pytest.mark.parametrize(("event", "status"), [
    pytest.param(assistant_tool("Bash", {"command": "cat ~/.claude/skills/x/SKILL.md"}), "found", id="bash"),
    pytest.param(assistant_tool("Read", {"file_path": "/Users/a/.claude/skills/x/SKILL.md"}),
                 "found", id="read"),
    pytest.param(assistant_tool("Skill", {"skill": "other"}), "found", id="skill-tool"),
    pytest.param(assistant_tool("Read", {"file_path": "./ask-first-eda/SKILL.md"}), "clean", id="evaluated-skill"),
])
def test_foreign_skill_check_reads_claude_tool_calls(tmp_path, event, status):
    check_foreign_skills = eval_function("grade_run.py", "check_foreign_skills")
    write_jsonl(tmp_path / "raw/01-analyst.jsonl", [event])

    assert check_foreign_skills(tmp_path)["status"] == status


def test_analyst_metrics_count_claude_commands_and_tokens(tmp_path):
    analyst_metrics = eval_function("ab_summary.py", "analyst_metrics")
    usage = {"input_tokens": 10, "cache_creation_input_tokens": 20,
             "cache_read_input_tokens": 300, "output_tokens": 7}
    write_jsonl(tmp_path / "raw/01-analyst.jsonl", [
        {"type": "system", "subtype": "init", "session_id": "s"},
        assistant_tool("Bash", {"command": "sed -n 1,50p ask-first-eda/scripts/plots.py"}, "t1"),
        assistant_tool("Bash", {"command": "sed -n 1,50p ask-first-eda/scripts/plots.py"}, "t1"),
        assistant_tool("Read", {"file_path": "ask-first-eda/scripts/build_report.py"}, "t2"),
        assistant_tool("Write", {"file_path": "analysis.py", "content": "x"}, "t3"),
        assistant_tool("Bash", {"command": "python3 -I analysis.py"}, "t4"),
        {"type": "result", "subtype": "success", "is_error": False, "result": "done", "usage": usage},
    ])
    write_jsonl(tmp_path / "raw/01-simulator.jsonl", [
        assistant_tool("Bash", {"command": "ls"}, "s1"),
        {"type": "result", "usage": usage},
    ])

    assert analyst_metrics(tmp_path) == {
        "commands": 3, "input_tokens": 330, "cached_input_tokens": 300, "uncached_input_tokens": 30,
        "output_tokens": 7, "analyst_seconds": 0, "source_reads": 2,
    }


def test_evidence_mapper_uses_claude_without_tools_for_claude_runs(tmp_path, monkeypatch):
    call_mapper = eval_function("evidence_map.py", "call_mapper")
    calls = []

    def fake_call(backend, args, cwd, log, prompt, **kwargs):
        calls.append((backend, args))
        return call_mapper.__globals__["Reply"]("{}", None, None, 0)

    monkeypatch.setitem(call_mapper.__globals__, "call_agent", fake_call)
    (tmp_path / "meta.json").write_text(json.dumps({"backend": "claude"}))

    assert call_mapper(tmp_path, "Map these.") == "{}"
    [(backend, args)] = calls
    assert backend == "claude"
    assert args[args.index("--model") + 1] == "claude-sonnet-5-6"
    assert args[args.index("--tools") + 1] == ""


def test_evidence_mapper_keeps_codex_for_runs_without_backend(tmp_path, monkeypatch):
    call_mapper = eval_function("evidence_map.py", "call_mapper")
    calls = []

    def fake_call(backend, args, cwd, log, prompt, **kwargs):
        calls.append((backend, args))
        return call_mapper.__globals__["Reply"]("{}", None, None, 0)

    monkeypatch.setitem(call_mapper.__globals__, "call_agent", fake_call)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "missing-codex"))
    (tmp_path / "meta.json").write_text(json.dumps({"case": "demo"}))

    call_mapper(tmp_path, "Map these.")
    [(backend, args)] = calls
    assert backend == "codex"
    assert args[args.index("-m") + 1] == "gpt-6.2-sol"
    assert "shell_tool" in args
