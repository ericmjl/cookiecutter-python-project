"""Tests for post-generation hook functionality."""

import os
import re
import stat
import subprocess
from pathlib import Path


def test_post_gen_hook_exists():
    """Test that the post-generation hook file exists.

    This test verifies that the post_gen_project.sh hook file exists
    in the hooks directory.
    """
    hook_file = Path(__file__).parent.parent / "hooks" / "post_gen_project.sh"
    assert hook_file.exists(), "Post-generation hook should exist"


def test_post_gen_hook_contains_env_creation():
    """Test that the post-generation hook contains .env file creation logic.

    This test verifies that the post_gen_project.sh hook contains the
    necessary code to create a .env file.
    """
    hook_file = Path(__file__).parent.parent / "hooks" / "post_gen_project.sh"
    hook_content = hook_file.read_text()

    # Check for .env file creation
    assert "# Create .env file" in hook_content, (
        "Hook should contain .env file creation comment"
    )
    assert ".env" in hook_content, "Hook should reference .env file"
    assert "Environment variables for" in hook_content, (
        "Hook should create environment variables file"
    )


def test_post_gen_hook_contains_git_setup():
    """Test that the post-generation hook contains git setup logic.

    This test verifies that the post_gen_project.sh hook contains the
    necessary code to initialize a git repository.
    """
    hook_file = Path(__file__).parent.parent / "hooks" / "post_gen_project.sh"
    hook_content = hook_file.read_text()

    # Check for git initialization
    assert "git init" in hook_content, "Hook should initialize git repository"
    assert "git add" in hook_content, "Hook should add files to git"
    assert "git commit" in hook_content, "Hook should make initial commit"


def test_post_gen_hook_contains_pixi_setup():
    """Test that the post-generation hook contains pixi setup logic.

    This test verifies that the post_gen_project.sh hook contains the
    necessary code to install pixi environment.
    """
    hook_file = Path(__file__).parent.parent / "hooks" / "post_gen_project.sh"
    hook_content = hook_file.read_text()

    # Check for pixi installation
    assert "pixi install" in hook_content, "Hook should install pixi environment"
    assert "pixi shell" in hook_content, "Hook should mention pixi shell activation"


def test_post_gen_hook_contains_github_setup():
    """Test that the post-generation hook contains GitHub setup logic.

    This test verifies that the post_gen_project.sh hook contains the
    necessary code to set up GitHub repository.
    """
    hook_file = Path(__file__).parent.parent / "hooks" / "post_gen_project.sh"
    hook_content = hook_file.read_text()

    # Check for GitHub CLI usage
    assert "gh repo create" in hook_content, "Hook should create GitHub repository"
    assert "gh auth" in hook_content, "Hook should check GitHub authentication"


def test_post_gen_hook_commits_before_github_push() -> None:
    """Ensure first commit happens before `gh repo create --push`.

    This guards against a regression where the hook attempted to push to GitHub
    before any commit existed, which makes `gh repo create --push` fail.
    """
    hook_file = Path(__file__).parent.parent / "hooks" / "post_gen_project.sh"
    hook_content = hook_file.read_text()

    github_create_idx = hook_content.index("gh repo create")
    github_push_idx = hook_content.index("--push")
    initial_commit_idx = hook_content.index('git commit -m "Initial commit"')

    assert initial_commit_idx < github_create_idx, (
        "Initial commit must happen before creating/pushing GitHub repository"
    )
    assert initial_commit_idx < github_push_idx, (
        "Initial commit must happen before invoking --push"
    )


def _extract_commit_with_retry(hook_content: str) -> str:
    """Return the ``commit_with_retry`` function source from the hook."""
    match = re.search(
        r"^commit_with_retry\(\) \{\n.*?^\}",
        hook_content,
        flags=re.MULTILINE | re.DOTALL,
    )
    assert match, "commit_with_retry function not found in hook"
    return match.group(0)


def _make_repo(path: Path, pre_commit_hook_body: str) -> Path:
    """Create a git repo whose ``pre-commit`` hook runs ``pre_commit_hook_body``."""
    path.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=path, check=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"], cwd=path, check=True
    )
    hook = path / ".git" / "hooks" / "pre-commit"
    hook.write_text(f"#!/bin/bash\nset -e\n{pre_commit_hook_body}\n")
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
    return path


def _fake_pre_commit(path: Path, body: str) -> None:
    """Put a fake ``pre-commit`` on PATH that runs ``body``."""
    path.mkdir()
    fake = path / "pre-commit"
    fake.write_text(f"#!/bin/bash\n{body}\n")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)


def _run_commit_with_retry(
    repo: Path, bin_dir: Path
) -> subprocess.CompletedProcess[str]:
    """Run the hook's ``commit_with_retry`` in ``repo`` with stdin closed (no TTY)."""
    hook_content = (
        Path(__file__).parent.parent / "hooks" / "post_gen_project.sh"
    ).read_text()
    script = (
        "set -e\n" + _extract_commit_with_retry(hook_content) + "\ncommit_with_retry\n"
    )
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    return subprocess.run(
        ["bash", "-c", script],
        cwd=repo,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )


def test_commit_with_retry_settles_hook_fixes_without_a_terminal(
    tmp_path: Path,
) -> None:
    """Without a terminal, a formatter hook that rewrites files must not block.

    This reproduces the real failure: ``pre-commit autoupdate`` pulls a newer
    formatter than the template was formatted with, so the first ``git commit``
    is rejected with "files were modified by this hook". The hook must apply the
    fix and commit on the second attempt, because aborting makes cookiecutter
    delete the generated project.
    """
    repo = tmp_path / "repo"
    _make_repo(
        repo,
        # Stand-in for ruff-format: rewrite the file and reject the commit once.
        'if grep -q "x=1" style.py; then printf "x = 1\\n" > style.py; exit 1; fi',
    )
    (repo / "style.py").write_text("x=1\n")

    bin_dir = tmp_path / "bin"
    _fake_pre_commit(
        bin_dir, 'if [ "$1" = "run" ]; then printf "x = 1\\n" > style.py; fi'
    )

    result = _run_commit_with_retry(repo, bin_dir)

    assert result.returncode == 0, result.stderr
    assert "Non-interactive mode: applying hook fixes" in result.stdout
    assert (repo / "style.py").read_text() == "x = 1\n"
    log = subprocess.run(
        ["git", "log", "--oneline"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    assert log.stdout.strip().endswith(" Initial commit"), log.stdout


def test_commit_with_retry_skips_commit_when_a_hook_really_fails(
    tmp_path: Path,
) -> None:
    """Without a terminal, a hook that always fails must not abort the hook script.

    The project is already generated at this point, so the function returns 0
    (cookiecutter would delete the directory on a non-zero exit) and tells the
    user how to commit by hand.
    """
    repo = tmp_path / "repo"
    _make_repo(repo, "echo 'lint failure' >&2; exit 1")
    (repo / "style.py").write_text("x = 1\n")

    bin_dir = tmp_path / "bin"
    _fake_pre_commit(bin_dir, "exit 0")

    result = _run_commit_with_retry(repo, bin_dir)

    assert result.returncode == 0, result.stderr
    assert "Non-interactive mode: skipping commit" in result.stdout
    assert 'git commit -m "Initial commit"' in result.stdout
    log = subprocess.run(
        ["git", "log", "--oneline"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert log.returncode != 0, "no commit should have been made"


def test_post_gen_hook_settles_hooks_before_first_commit() -> None:
    """The hook stages files and runs the hooks once before the first commit."""
    hook_content = (
        Path(__file__).parent.parent / "hooks" / "post_gen_project.sh"
    ).read_text()

    add_idx = hook_content.index("git add .\npre-commit run --all-files || true")
    commit_idx = hook_content.index('git commit -m "Initial commit"')
    assert add_idx < commit_idx, "Hooks must settle files before the first commit"


def test_post_gen_hook_never_prompts_without_a_terminal() -> None:
    """A TTY check guards the retry prompt, so non-interactive runs cannot hang."""
    hook_content = (
        Path(__file__).parent.parent / "hooks" / "post_gen_project.sh"
    ).read_text()
    function_src = _extract_commit_with_retry(hook_content)

    tty_guard_idx = function_src.index("if [ ! -t 0 ]; then")
    prompt_idx = function_src.index('read -p "Choose option (1/2/3): "')
    assert tty_guard_idx < prompt_idx, "TTY guard must precede the interactive prompt"
