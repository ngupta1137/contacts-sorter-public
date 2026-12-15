"""CLI smoke test: sort (rules only), preview, move, gold-template, score."""
import csv
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(__file__))


def run(tmp, *args):
    env = dict(os.environ, PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-m", "contacts_sorter", *args], cwd=tmp, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr + r.stdout
    return r.stdout


def test_cli_end_to_end(tmp_path):
    shutil.copy(os.path.join(ROOT, "categories.json"), tmp_path)
    shutil.copy(os.path.join(ROOT, "profile.example.json"), tmp_path / "profile.json")
    out = run(tmp_path, "sort", os.path.join(ROOT, "tests", "fixtures"), "--rules-only")
    assert "Wrote " + os.path.join("data", "out", "sorted.csv") in out and "Recruiters & hiring" in out
    assert '"ref": "c1"' in run(tmp_path, "preview")
    rows = list(csv.DictReader(open(tmp_path / "data" / "out" / "sorted.csv", encoding="utf-8")))
    pid = rows[0]["person_id"]
    run(tmp_path, "move", pid, "community")
    rows = {r["person_id"]: r for r in csv.DictReader(open(tmp_path / "data" / "out" / "sorted.csv", encoding="utf-8"))}
    assert rows[pid]["category"] == "Community" and rows[pid]["decided_by"] == "you"
    out = run(tmp_path, "sort", os.path.join(ROOT, "tests", "fixtures"), "--rules-only")
    assert "1 of your manual moves applied" in out                 # the fix survives a re-run
    run(tmp_path, "gold-template", "--n", "10")
    assert "Gate (rules+Claude)" in run(tmp_path, "score", "gold.csv")


def test_works_from_any_folder(tmp_path):
    # no categories.json in the current folder: falls back to the repo's copy
    env = dict(os.environ, PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-m", "contacts_sorter", "sort", os.path.join(ROOT, "tests", "fixtures"),
                        "--rules-only"], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "data" / "out" / "sorted.csv").exists()


def test_claude_is_off_by_default(tmp_path):
    shutil.copy(os.path.join(ROOT, "categories.json"), tmp_path)
    out = run(tmp_path, "sort", os.path.join(ROOT, "tests", "fixtures"))          # no flag: rules only
    assert "are off; nothing was sent" in out
    env = dict(os.environ, PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-m", "contacts_sorter", "sort", os.path.join(ROOT, "tests", "fixtures"),
                        "--with-claude"], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert r.returncode != 0 and "Claude is switched off" in (r.stderr + r.stdout)


def test_settings_file_gate(tmp_path, monkeypatch):
    from contacts_sorter import classify as cl
    monkeypatch.chdir(tmp_path)
    assert not cl.claude_allowed([str(tmp_path)])
    (tmp_path / "settings.json").write_text('{"allow_claude": "yes"}')       # only literal true counts
    assert not cl.claude_allowed([str(tmp_path)])
    (tmp_path / "settings.json").write_text("not json")
    assert not cl.claude_allowed([str(tmp_path)])
    (tmp_path / "settings.json").write_text('{"allow_claude": true}')
    assert cl.claude_allowed([str(tmp_path)])


def test_claude_command_is_never_started_without_permission(tmp_path, monkeypatch):
    import pytest
    from contacts_sorter import classify as cl
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cl, "REPO", str(tmp_path))
    started = []
    monkeypatch.setattr(cl.subprocess, "run", lambda *a, **k: started.append(a))
    with pytest.raises(cl.ClaudeError):
        cl.claude_cli()
    assert not started
