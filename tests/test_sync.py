"""Tests the sync block that `install.sh --role laptop` writes into SbatchMan's remotes-config.toml.

Every test runs the real install.sh against a tmp umbrella with the stub pip of test_install.py, a
temporary HOME and a temporary XDG_CONFIG_HOME: the developer's own ~/.config/sbatchman is never
read or written. Standard library and pytest only.
"""

import os
import pty
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest
from test_install import REPO, _write, make_umbrella, run_install

INSTALL = REPO / "install.sh"

# The exact list of Design 5 of plan 153: the owner's five patterns, the two per-machine files (env.sh
# and site/local.env), the wheelhouse, and the caches of an editable SbatchMan install.
EXCLUDES = [
    ".git",
    "CRAB/.venv",
    ".local",
    "CRAB/local/receipts",
    "benchmarks/*/SbatchMan",
    "env.sh",
    "site/local.env",
    ".wheelhouse",
    "__pycache__",
    "*.egg-info",
]

SYNC_FLAGS = ["--sync-cluster", "leonardo", "--sync-host", "login.example.org", "--sync-user", "alice", "--sync-remote", "~/crab-sbatchman"]

# A config with three clusters: the middle one is the one the tests name. Comments, blank lines and an
# unrelated [global] table must come out byte for byte.
MIDDLE = """\
# my remotes
[global]
transfer_backend = "rsync"   # keep

# first cluster
[[clusters]]
name = "alpha"
host = "alpha.example.org"
user = "a"

# the one we want
[[clusters]]
name = "leonardo"
host = "login.example.org"
port = 2222
user = "alice"

  [[clusters.fetch_dirs]]
  remote = "~/results"
  local = "~/results"
# a comment that belongs to the next block

[[clusters]]
name = "omega"
host = "omega.example.org"
user = "o"
"""

STALE = """\
# old setup
[[clusters]]
name = "alpha"
host = "alpha.example.org"
user = "a"

[[clusters.sync_dirs]]
alias = "old"
local = "/tmp/old"
remote = "~/old"
"""


def env_for(tmp_path: Path, **extra: str) -> dict:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / "xdg")}
    env.update(extra)
    return env


def config_path(tmp_path: Path) -> Path:
    return tmp_path / "home" / "xdg" / "sbatchman" / "remotes-config.toml"


def laptop(root: Path, tmp_path: Path, *args: str, **kwargs) -> subprocess.CompletedProcess:
    env = env_for(tmp_path, **kwargs.pop("env", {}))
    return run_install(root, "--role", "laptop", "--no-check", *args, env_extra=env, **kwargs)


def backups(tmp_path: Path) -> list[Path]:
    return sorted(config_path(tmp_path).parent.glob("remotes-config.toml.bak-*"))


def parsed(tmp_path: Path) -> dict:
    return tomllib.loads(config_path(tmp_path).read_text())


def sync_blocks(doc: dict, name: str) -> list[dict]:
    return [d for c in doc["clusters"] if c["name"] == name for d in c.get("sync_dirs", [])]


def test_no_file_is_created_with_global_and_cluster_block(tmp_path):
    root = make_umbrella(tmp_path)
    result = laptop(root, tmp_path, *SYNC_FLAGS)
    assert result.returncode == 0, result.stderr
    doc = parsed(tmp_path)
    assert doc["global"]["transfer_backend"] == "rsync"
    (cluster,) = doc["clusters"]
    assert cluster["name"] == "leonardo"
    assert cluster["host"] == "login.example.org"
    assert cluster["user"] == "alice"
    assert cluster["port"] == 22
    (block,) = cluster["sync_dirs"]
    assert block == {
        "alias": "umbrella",
        "local": str(root),
        "remote": "~/crab-sbatchman",
        "excludes": EXCLUDES,
    }
    assert backups(tmp_path) == []
    assert "umbrella" in result.stdout


def test_the_cluster_block_in_the_middle_gets_the_block_and_the_rest_stays_byte_for_byte(tmp_path):
    root = make_umbrella(tmp_path)
    config = config_path(tmp_path)
    _write(config, MIDDLE)
    result = laptop(root, tmp_path, *SYNC_FLAGS)
    assert result.returncode == 0, result.stderr
    new = config.read_text()
    doc = tomllib.loads(new)
    assert [c["name"] for c in doc["clusters"]] == ["alpha", "leonardo", "omega"]
    assert len(sync_blocks(doc, "leonardo")) == 1
    assert sync_blocks(doc, "alpha") == [] and sync_blocks(doc, "omega") == []
    # The block sits after the last content line of the cluster, before the comment of the next block.
    before, after = MIDDLE.split("# a comment that belongs to the next block\n")
    assert new.startswith(before + "\n[[clusters.sync_dirs]]\nalias = ")
    assert new.endswith("# a comment that belongs to the next block\n" + after)
    (backup,) = backups(tmp_path)
    assert backup.read_text() == MIDDLE


def test_only_stale_clusters_get_a_whole_new_cluster_block_appended(tmp_path):
    root = make_umbrella(tmp_path)
    config = config_path(tmp_path)
    _write(config, STALE)
    result = laptop(root, tmp_path, *SYNC_FLAGS, "--sync-port", "2200")
    assert result.returncode == 0, result.stderr
    new = config.read_text()
    assert new.startswith(STALE)
    doc = tomllib.loads(new)
    assert [c["name"] for c in doc["clusters"]] == ["alpha", "leonardo"]
    assert doc["clusters"][1]["port"] == 2200
    assert sync_blocks(doc, "alpha") == [doc["clusters"][0]["sync_dirs"][0]]
    assert sync_blocks(doc, "leonardo")[0]["alias"] == "umbrella"
    (backup,) = backups(tmp_path)
    assert backup.read_text() == STALE


def test_a_second_run_changes_nothing_and_makes_no_new_backup(tmp_path):
    root = make_umbrella(tmp_path)
    config = config_path(tmp_path)
    _write(config, MIDDLE)
    assert laptop(root, tmp_path, *SYNC_FLAGS).returncode == 0
    after_first = config.read_bytes()
    first_backups = backups(tmp_path)
    second = laptop(root, tmp_path, *SYNC_FLAGS)
    assert second.returncode == 0, second.stderr
    assert config.read_bytes() == after_first
    assert backups(tmp_path) == first_backups
    assert "already" in second.stdout


def test_an_umbrella_block_that_exists_is_left_alone_even_when_it_differs(tmp_path):
    root = make_umbrella(tmp_path)
    config = config_path(tmp_path)
    text = MIDDLE.replace(
        '  local = "~/results"\n',
        '  local = "~/results"\n\n  [[clusters.sync_dirs]]\n  alias = "umbrella"\n  local = "/elsewhere"\n  remote = "~/other"\n',
    )
    _write(config, text)
    result = laptop(root, tmp_path, *SYNC_FLAGS)
    assert result.returncode == 0, result.stderr
    assert config.read_text() == text
    assert backups(tmp_path) == []
    assert "already" in result.stdout


def test_a_broken_insertion_restores_the_file_and_the_run_exits_1(tmp_path):
    # Decision: a failed write is an error, not a warning. The install finishes (the self-check still
    # runs), the file is put back as it was, and the exit status is 1, so a script notices.
    # An inline `sync_dirs = [...]` array cannot take a `[[clusters.sync_dirs]]` table: the text
    # insertion makes the file unparsable, the re-parse notices, the backup goes back.
    root = make_umbrella(tmp_path)
    config = config_path(tmp_path)
    text = (
        '[[clusters]]\nname = "leonardo"\nhost = "h"\nuser = "u"\n'
        'sync_dirs = [{ alias = "mine", local = "/a", remote = "/b" }]\n'
    )
    _write(config, text)
    result = laptop(root, tmp_path, *SYNC_FLAGS)
    assert result.returncode == 1
    assert config.read_text() == text
    assert "not written" in result.stderr
    (backup,) = backups(tmp_path)
    assert backup.read_text() == text
    assert "install.sh finished" in result.stdout


def test_an_existing_file_that_does_not_parse_is_left_alone(tmp_path):
    root = make_umbrella(tmp_path)
    config = config_path(tmp_path)
    _write(config, "[[clusters]\nname = oops\n")
    result = laptop(root, tmp_path, *SYNC_FLAGS)
    assert result.returncode == 1
    assert config.read_text() == "[[clusters]\nname = oops\n"
    assert backups(tmp_path) == []
    assert "not written" in result.stderr


def test_a_header_inside_a_multiline_string_is_not_trusted(tmp_path):
    root = make_umbrella(tmp_path)
    config = config_path(tmp_path)
    text = '[[clusters]]\nname = "leonardo"\nhost = "h"\nuser = "u"\nnote = """\n[[clusters]]\n"""\n'
    _write(config, text)
    result = laptop(root, tmp_path, *SYNC_FLAGS)
    assert result.returncode == 1
    assert config.read_text() == text
    assert "not written" in result.stderr


def test_a_new_cluster_needs_host_and_user_but_an_existing_one_does_not(tmp_path):
    root = make_umbrella(tmp_path)
    missing = laptop(root, tmp_path, "--sync-cluster", "leonardo", "--sync-remote", "~/x")
    assert missing.returncode == 1
    assert "--sync-host" in missing.stderr
    assert not config_path(tmp_path).exists()
    _write(config_path(tmp_path), MIDDLE)
    known = laptop(root, tmp_path, "--sync-cluster", "leonardo", "--sync-remote", "~/x")
    assert known.returncode == 0, known.stderr
    assert sync_blocks(parsed(tmp_path), "leonardo")[0]["remote"] == "~/x"


def test_host_user_and_port_flags_are_ignored_with_a_note_for_a_known_cluster(tmp_path):
    root = make_umbrella(tmp_path)
    _write(config_path(tmp_path), MIDDLE)
    result = laptop(root, tmp_path, "--sync-cluster", "leonardo", "--sync-host", "other.example.org", "--sync-remote", "~/x")
    assert result.returncode == 0, result.stderr
    assert "ignored" in result.stdout + result.stderr
    cluster = [c for c in parsed(tmp_path)["clusters"] if c["name"] == "leonardo"][0]
    assert cluster["host"] == "login.example.org"


def test_the_result_has_the_exact_excludes_and_parses(tmp_path):
    root = make_umbrella(tmp_path)
    assert laptop(root, tmp_path, *SYNC_FLAGS).returncode == 0
    (block,) = sync_blocks(parsed(tmp_path), "leonardo")
    assert block["excludes"] == EXCLUDES


def test_dry_run_prints_the_block_and_writes_nothing(tmp_path):
    root = make_umbrella(tmp_path)
    result = laptop(root, tmp_path, *SYNC_FLAGS, "--dry-run")
    assert result.returncode == 0, result.stderr
    assert "[[clusters.sync_dirs]]" in result.stdout
    assert 'alias = "umbrella"' in result.stdout
    assert f'local = "{root}"' in result.stdout
    assert 'remote = "~/crab-sbatchman"' in result.stdout
    assert not config_path(tmp_path).exists()
    assert not (tmp_path / "home" / "xdg").exists()
    _write(config_path(tmp_path), MIDDLE)
    result = laptop(root, tmp_path, *SYNC_FLAGS, "--dry-run")
    assert result.returncode == 0, result.stderr
    assert config_path(tmp_path).read_text() == MIDDLE
    assert backups(tmp_path) == []


def fake_uname(tmp_path: Path, system: str) -> Path:
    stubs = tmp_path / "uname-stub"
    _write(stubs / "uname", f"#!/bin/sh\necho {system}\n", executable=True)
    return stubs


def test_macos_uses_the_application_support_folder(tmp_path):
    root = make_umbrella(tmp_path)
    home = tmp_path / "home"
    env = env_for(tmp_path)
    result = run_install(
        root, "--role", "laptop", "--no-check", *SYNC_FLAGS, env_extra=env, path_prefix=fake_uname(tmp_path, "Darwin")
    )
    assert result.returncode == 0, result.stderr
    mac = home / "Library" / "Application Support" / "sbatchman" / "remotes-config.toml"
    assert mac.is_file()
    assert not config_path(tmp_path).exists()


def test_linux_honours_xdg_config_home_and_falls_back_to_dot_config(tmp_path):
    root = make_umbrella(tmp_path)
    result = laptop(root, tmp_path, *SYNC_FLAGS)
    assert result.returncode == 0, result.stderr
    assert config_path(tmp_path).is_file()
    # No XDG_CONFIG_HOME (or an empty one): ~/.config/sbatchman.
    second = tmp_path / "second"
    second.mkdir()
    root2 = make_umbrella(second)
    home = second / "home"
    home.mkdir()
    for xdg in ("", "  "):
        run = run_install(
            root2,
            "--role",
            "laptop",
            "--no-check",
            *SYNC_FLAGS,
            env_extra={"HOME": str(home), "XDG_CONFIG_HOME": xdg},
            path_prefix=fake_uname(second, "Linux"),
        )
        assert run.returncode == 0, run.stderr
        assert (home / ".config" / "sbatchman" / "remotes-config.toml").is_file()
        shutil.rmtree(home / ".config")


@pytest.mark.parametrize(
    "flags",
    [
        ["--sync-cluster", "leonardo"],
        ["--sync-host", "login.example.org"],
        ["--sync-user", "alice"],
        ["--sync-port", "22"],
        ["--sync-remote", "~/x"],
        ["--no-sync"],
    ],
)
def test_the_sync_flags_are_refused_with_the_cluster_role(tmp_path, flags):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--role", "cluster", "--account", "TESTACCT", *flags, env_extra=env_for(tmp_path))
    assert result.returncode == 2
    assert flags[0] in result.stderr
    assert "laptop" in result.stderr
    assert not (tmp_path / "pip.log").exists()


@pytest.mark.parametrize(
    "flags",
    [
        ["--sync-host", "login.example.org"],
        ["--sync-cluster", "leonardo", "--no-sync"],
        ["--sync-cluster", "leonardo", "--sync-port", "abc"],
        ["--sync-cluster", "leonardo", "--sync-port", "70000"],
        ["--sync-cluster", "bad name"],
        ["--sync-cluster", "leonardo", "--sync-host", "bad host"],
        ["--sync-cluster", "leonardo"],
    ],
)
def test_bad_sync_flag_values_exit_2_before_anything_is_installed(tmp_path, flags):
    root = make_umbrella(tmp_path)
    result = laptop(root, tmp_path, *flags)
    assert result.returncode == 2
    assert not (tmp_path / "pip.log").exists()
    assert not config_path(tmp_path).exists()


def test_quotes_and_backslashes_in_the_values_are_escaped(tmp_path):
    root = make_umbrella(tmp_path)
    result = laptop(
        root, tmp_path, "--sync-cluster", "leonardo", "--sync-host", "h.example.org", "--sync-user", "u", "--sync-remote", 'my "dir"\\x'
    )
    assert result.returncode == 0, result.stderr
    assert sync_blocks(parsed(tmp_path), "leonardo")[0]["remote"] == 'my "dir"\\x'


def rsync_flags(block: dict) -> list[str]:
    """What sbatchman/src/sbatchman/remote/sync.py builds: -zvrh --update, one --exclude per pattern."""
    return ["-zvrh", "--update", *[f"--exclude={e}" for e in block["excludes"]]]


@pytest.mark.skipif(shutil.which("rsync") is None, reason="rsync is not installed")
def test_the_excludes_keep_machine_files_out_and_the_push_deletes_nothing(tmp_path):
    root = make_umbrella(tmp_path)
    assert laptop(root, tmp_path, *SYNC_FLAGS).returncode == 0
    (block,) = sync_blocks(parsed(tmp_path), "leonardo")
    tree = tmp_path / "tree"
    kept = ["benchmarks/blink/smoke.yaml", "CRAB/local/wrappers/myapp/wrapper.py"]
    dropped = [
        ".git/config",
        "CRAB/.venv/x",
        ".local/x",
        "CRAB/local/receipts/x",
        "benchmarks/blink/SbatchMan/x",
        "env.sh",
        "site/local.env",
        ".wheelhouse/w.whl",
        "CRAB/pkg/__pycache__/m.pyc",
        "sbatchman/src/sbatchman.egg-info/PKG-INFO",
    ]
    for rel in kept + dropped:
        _write(tree / rel, "x\n")
    (tree / "CRAB" / "wrappers").symlink_to("../crab-wrappers")
    dest = tmp_path / "dest"
    dest.mkdir()
    dry = subprocess.run(
        ["rsync", "--dry-run", *rsync_flags(block), "./", f"{dest}/"],
        cwd=tree,
        capture_output=True,
        text=True,
    )
    assert dry.returncode == 0, dry.stderr
    listed = dry.stdout.splitlines()
    for rel in kept:
        assert rel in listed
    for rel in dropped:
        # An excluded folder is never listed, nor anything under it; a parent folder (site/) may be.
        excluded_root = next((e for e in ("env.sh", "site/local.env") if rel == e), rel.rsplit("/", 1)[0] + "/")
        assert not any(line == rel or line.startswith(excluded_root) for line in listed), rel
    assert list(dest.iterdir()) == []
    # A real push into a folder with an extra file: the extra file stays, a newer file there is not overwritten.
    _write(dest / "cluster-only.txt", "mine\n")
    _write(dest / "benchmarks" / "blink" / "smoke.yaml", "newer on the cluster\n")
    future = (tree / "benchmarks" / "blink" / "smoke.yaml").stat().st_mtime + 1000
    os.utime(dest / "benchmarks" / "blink" / "smoke.yaml", (future, future))
    real = subprocess.run(["rsync", *rsync_flags(block), "./", f"{dest}/"], cwd=tree, capture_output=True, text=True)
    assert real.returncode == 0, real.stderr
    assert (dest / "cluster-only.txt").read_text() == "mine\n"
    assert (dest / "benchmarks" / "blink" / "smoke.yaml").read_text() == "newer on the cluster\n"
    assert (dest / "CRAB" / "local" / "wrappers" / "myapp" / "wrapper.py").is_file()
    for rel in dropped:
        assert not (dest / rel).exists(), rel


# ---- the question (a person at a terminal) and the note (no terminal) ----

def mentions_sync(text: str) -> bool:
    """The words the installer uses about the sync block (the tmp path of a test may hold "sync")."""
    return any(word in text for word in ("sync block", "--sync", "remotes-config"))


NOTE = "install.sh: note: no sync block written (pass --sync-cluster NAME ...)"


def test_without_a_terminal_and_without_flags_the_install_notes_it_and_goes_on(tmp_path):
    root = make_umbrella(tmp_path)
    result = laptop(root, tmp_path)
    assert result.returncode == 0, result.stderr
    assert NOTE in result.stderr
    assert not config_path(tmp_path).exists()
    assert "install.sh finished: role laptop" in result.stdout


def test_no_sync_says_nothing_about_sync(tmp_path):
    root = make_umbrella(tmp_path)
    result = laptop(root, tmp_path, "--no-sync")
    assert result.returncode == 0, result.stderr
    assert not mentions_sync(result.stdout + result.stderr)
    assert not config_path(tmp_path).exists()


def test_the_cluster_role_says_nothing_about_sync(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--account", "TESTACCT", "--no-check", env_extra=env_for(tmp_path))
    assert result.returncode == 0, result.stderr
    assert not mentions_sync(result.stdout + result.stderr)


def test_the_prompt_text_lives_in_one_variable(tmp_path):
    text = INSTALL.read_text()
    lines = [line for line in text.splitlines() if line.startswith("SYNC_PROMPT=")]
    assert len(lines) == 1
    assert "[Y/n]" in lines[0] and "sync block" in lines[0] and "remotes-config.toml" in lines[0]
    # The prompt is read from the variable, never typed twice.
    assert text.count("sync block for the umbrella to remotes-config.toml") == 1
    assert 'read -r -p "$SYNC_PROMPT"' in text


def terminal_install(root: Path, tmp_path: Path, answers: list[str], *args: str) -> subprocess.CompletedProcess:
    """Runs the laptop install with a real terminal (a pty) on stdin and the answers typed ahead."""
    master, slave = pty.openpty()
    env = dict(os.environ)
    for name in ("PYTHONPATH", "SBATCHMAN_CLUSTER_NAME"):
        env.pop(name, None)
    env.update(env_for(tmp_path))
    try:
        proc = subprocess.Popen(
            [str(root / "install.sh"), "--role", "laptop", "--no-check", *args],
            cwd=root.parent,
            env=env,
            stdin=slave,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        os.close(slave)
        for answer in answers:
            os.write(master, (answer + "\n").encode())
        out, err = proc.communicate(timeout=60)
    finally:
        os.close(master)
    return subprocess.CompletedProcess(proc.args, proc.returncode, out, err)


def test_at_a_terminal_enter_accepts_the_defaults_and_the_block_is_written(tmp_path):
    root = make_umbrella(tmp_path)
    # yes (Enter), cluster (Enter = leonardo), host, user, port (Enter = 22), remote folder.
    result = terminal_install(root, tmp_path, ["", "", "login.example.org", "alice", "", "~/crab-sbatchman"])
    assert result.returncode == 0, result.stderr
    doc = parsed(tmp_path)
    (cluster,) = doc["clusters"]
    assert (cluster["name"], cluster["host"], cluster["user"], cluster["port"]) == ("leonardo", "login.example.org", "alice", 22)
    assert cluster["sync_dirs"][0]["remote"] == "~/crab-sbatchman"
    assert cluster["sync_dirs"][0]["local"] == str(root)


def test_at_a_terminal_a_known_cluster_is_not_asked_for_host_user_and_port(tmp_path):
    root = make_umbrella(tmp_path)
    _write(config_path(tmp_path), MIDDLE)
    # yes, cluster, remote folder: nothing else is asked.
    result = terminal_install(root, tmp_path, ["y", "leonardo", "~/crab-sbatchman"])
    assert result.returncode == 0, result.stderr
    assert sync_blocks(parsed(tmp_path), "leonardo")[0]["remote"] == "~/crab-sbatchman"


def test_at_a_terminal_no_or_an_empty_folder_writes_nothing(tmp_path):
    root = make_umbrella(tmp_path)
    declined = terminal_install(root, tmp_path, ["n"])
    assert declined.returncode == 0, declined.stderr
    assert "no sync block written" in declined.stdout
    assert not config_path(tmp_path).exists()
    skipped = terminal_install(root, tmp_path, ["", "", "login.example.org", "alice", "", ""])
    assert skipped.returncode == 0, skipped.stderr
    assert "no sync block written" in skipped.stdout
    assert not config_path(tmp_path).exists()


def test_a_sync_flag_means_no_question_even_at_a_terminal(tmp_path):
    root = make_umbrella(tmp_path)
    result = terminal_install(root, tmp_path, [], *SYNC_FLAGS)
    assert result.returncode == 0, result.stderr
    assert "[Y/n]" not in result.stdout + result.stderr
    assert len(sync_blocks(parsed(tmp_path), "leonardo")) == 1


# ---- the docs teach the same block the installer writes ----


def test_the_connect_page_shows_the_block_the_installer_writes():
    connect = (REPO / "docs" / "connect.md").read_text()
    shown = re.search(r"```toml\n(\[\[clusters\.sync_dirs\]\]\n.*?)```", connect, flags=re.DOTALL)
    assert shown, "connect.md has no [[clusters.sync_dirs]] block"
    (block,) = tomllib.loads(shown.group(1))["clusters"]["sync_dirs"]
    assert block["alias"] == "umbrella"
    assert block["excludes"] == EXCLUDES
    # The wrapper copy is the sync, not a hand-typed ssh and rsync pair.
    benchmarks = (REPO / "docs" / "benchmarks.md").read_text()
    assert "rsync -a CRAB/local/wrappers" not in benchmarks
    assert "sbatchman sync" in benchmarks
    # SbatchMan's --cluster flag does not pick the configs block yet, so no page teaches it.
    for page in (REPO / "docs").glob("*.md"):
        assert not re.search(r"sbatchman [^\n`]*--cluster", page.read_text()), page.name
