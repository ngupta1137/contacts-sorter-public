"""The pre-push publish guard (.githooks/pre-push) refuses private history, personal emails and
denylisted words. Runs the real hook with sh against throwaway repositories."""
import os
import shutil
import subprocess

import pytest

HOOK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".githooks", "pre-push")
ZERO = "0" * 40
NOREPLY = "1+someone@users.noreply.github.com"

pytestmark = pytest.mark.skipif(not (shutil.which("sh") and shutil.which("git")), reason="needs sh and git")


def git(repo, *args, email=NOREPLY):
    env = dict(os.environ, GIT_AUTHOR_NAME="A", GIT_AUTHOR_EMAIL=email, GIT_COMMITTER_NAME="A",
               GIT_COMMITTER_EMAIL=email, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return subprocess.run(["git", "-C", str(repo), *args], env=env, check=True, capture_output=True,
                          text=True).stdout.strip()


def commit(repo, name, text, email=NOREPLY, message="change"):
    (repo / name).write_text(text)
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", message, email=email)
    return git(repo, "rev-parse", "HEAD")


def run_hook(repo, sha, root):
    hook = repo / "pre-push"
    hook.write_text(open(HOOK).read().replace("ROOT=10c8db6a98585e0b840b26925cbcf4f4d035468e", f"ROOT={root}"))
    return subprocess.run(["sh", str(hook), "origin", "url"], cwd=repo, input=f"refs/heads/x {sha} refs/heads/x {ZERO}\n",
                          capture_output=True, text=True, env=dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull))


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q")
    root = commit(tmp_path, "a.txt", "one")
    return tmp_path, root


def test_clean_push_passes(repo):
    r, root = repo
    sha = commit(r, "b.txt", "two")
    assert run_hook(r, sha, root).returncode == 0


def test_history_from_another_root_is_refused(repo):
    r, root = repo
    git(r, "checkout", "-q", "--orphan", "private")
    other = commit(r, "c.txt", "private")
    git(r, "merge", "-q", "--allow-unrelated-histories", "-m", "join", root)
    res = run_hook(r, git(r, "rev-parse", "HEAD"), root)
    assert res.returncode == 1 and "did not start in this repository" in res.stderr and other


def test_personal_email_is_refused(repo):
    r, root = repo
    sha = commit(r, "b.txt", "two", email="someone@mail.example")
    res = run_hook(r, sha, root)
    assert res.returncode == 1 and "personal email" in res.stderr


def test_denylisted_word_is_refused_case_insensitively(repo):
    r, root = repo
    (r / ".git" / "info").mkdir(exist_ok=True)
    (r / ".git" / "info" / "publish-denylist").write_text("Secret Laptop Path\n")
    sha = commit(r, "b.txt", "lives in secret laptop path")
    res = run_hook(r, sha, root)
    assert res.returncode == 1 and "denylist" in res.stderr
