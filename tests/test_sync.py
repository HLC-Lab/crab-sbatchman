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
import threading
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


# The warning for a sync block that pushes another folder than this clone (stderr, three lines).
WARNING_OTHER_CLONE = (
    'install.sh: warning: {config} has a sync block "umbrella" for the cluster leonardo that pushes ANOTHER folder: {old}\n'
    "install.sh: warning: this clone is {new}; 'sbatchman sync' keeps pushing {old}. The block was left as it is.\n"
    "install.sh: warning: to replace it with this clone (the file is backed up first), run: "
    "{new}/install.sh --role laptop --sync-cluster leonardo --sync-remote {remote} --replace-sync\n"
)


def fake_uname(folder: Path, system: str) -> Path:
    """A folder with a `uname` that prints `system`: install.sh asks `uname -s` which rule to use."""
    _write(folder / "uname", f"#!/bin/sh\necho {system}\n", executable=True)
    return folder


def platformdirs_folder(home: Path, xdg: str, system: str) -> Path:
    """Where platformdirs.user_config_dir("sbatchman", "sbatchman") points on `system`."""
    if system == "Darwin":
        return home / "Library" / "Application Support" / "sbatchman"
    return (Path(xdg) if xdg.strip() else home / ".config") / "sbatchman"


def pinned_os(tmp_path: Path, system: str = "Linux") -> Path:
    """The folder with the fake `uname` that pins the OS of a test, whatever machine runs it."""
    return fake_uname(tmp_path / "uname-stub", system)


def env_for(tmp_path: Path, **extra: str) -> dict:
    """HOME, XDG_CONFIG_HOME and the venv python's answer for user_config_dir, all pinned to Linux.

    The stub venv python execs the interpreter running the tests, and platformdirs follows the host
    system (macOS answers ~/Library/Application Support): STUB_USER_CONFIG_DIR makes the answer the
    Linux one, so a test never depends on the OS it runs on. The macOS tests pass their own value.
    """
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    xdg = str(home / "xdg")
    env = {
        "HOME": str(home),
        "XDG_CONFIG_HOME": xdg,
        "STUB_USER_CONFIG_DIR": str(platformdirs_folder(home, xdg, "Linux")),
    }
    env.update(extra)
    return env


def config_path(tmp_path: Path) -> Path:
    return tmp_path / "home" / "xdg" / "sbatchman" / "remotes-config.toml"


def laptop(root: Path, tmp_path: Path, *args: str, **kwargs) -> subprocess.CompletedProcess:
    env = env_for(tmp_path, **kwargs.pop("env", {}))
    kwargs.setdefault("path_prefix", pinned_os(tmp_path))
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


def umbrella_block(local: str, remote: str = "~/other", *, excludes: list[str] | None = None) -> str:
    """The text of one umbrella sync block, as the installer writes it (a hand-written one has other excludes)."""
    shown = ", ".join(f'"{e}"' for e in (EXCLUDES if excludes is None else excludes))
    return f'[[clusters.sync_dirs]]\nalias = "umbrella"\nlocal = "{local}"\nremote = "{remote}"\nexcludes = [{shown}]\n'


def with_umbrella_block(local: str, *, excludes: list[str] | None = None) -> tuple[str, str]:
    """MIDDLE with an umbrella block in the leonardo cluster, a neighbour block after it. Returns (text, block)."""
    block = umbrella_block(local, excludes=excludes)
    neighbour = '\n  # keep me\n[[clusters.sync_dirs]]\nalias = "docs"\nlocal = "/docs"\nremote = "~/docs"\n'
    text = MIDDLE.replace('  local = "~/results"\n', '  local = "~/results"\n\n' + block + neighbour)
    assert text != MIDDLE
    return text, block


def test_an_umbrella_block_of_this_clone_is_left_as_it_is(tmp_path):
    root = make_umbrella(tmp_path)
    config = config_path(tmp_path)
    # A trailing slash, or another spelling of the same folder, is the same folder.
    text, _ = with_umbrella_block(str(root) + "/")
    _write(config, text)
    result = laptop(root, tmp_path, *SYNC_FLAGS)
    assert result.returncode == 0, result.stderr
    assert config.read_text() == text
    assert backups(tmp_path) == []
    assert "already has a sync block" in result.stdout and "left as it is" in result.stdout
    assert "warning" not in result.stderr


def test_an_umbrella_block_of_another_clone_is_left_alone_with_a_warning_that_names_both_folders(tmp_path):
    root = make_umbrella(tmp_path)
    config = config_path(tmp_path)
    text, _ = with_umbrella_block("/elsewhere")
    _write(config, text)
    result = laptop(root, tmp_path, *SYNC_FLAGS)
    assert result.returncode == 0, result.stderr
    assert config.read_text() == text
    assert backups(tmp_path) == []
    assert "left as it is" not in result.stdout
    assert WARNING_OTHER_CLONE.format(config=config, old="/elsewhere", new=root, remote="'~/crab-sbatchman'") in result.stderr
    assert "install.sh finished: role laptop" in result.stdout


def test_replace_sync_replaces_that_block_in_place_after_a_backup(tmp_path):
    root = make_umbrella(tmp_path)
    config = config_path(tmp_path)
    # The old block has its own excludes: only the lines of the block change, every other byte stays.
    text, old_block = with_umbrella_block("/elsewhere", excludes=[".git", "mine"])
    _write(config, text)
    result = laptop(root, tmp_path, *SYNC_FLAGS, "--replace-sync")
    assert result.returncode == 0, result.stderr
    new_block = umbrella_block(str(root), "~/crab-sbatchman")
    assert config.read_text() == text.replace(old_block, new_block)
    doc = parsed(tmp_path)
    assert [d["alias"] for d in sync_blocks(doc, "leonardo")] == ["umbrella", "docs"]
    assert sync_blocks(doc, "leonardo")[0] == {"alias": "umbrella", "local": str(root), "remote": "~/crab-sbatchman", "excludes": EXCLUDES}
    (backup,) = backups(tmp_path)
    assert backup.read_text() == text
    assert "replaced the sync block" in result.stdout and str(backup) in result.stdout
    assert "warning" not in result.stderr
    # A second run finds this clone's block and changes nothing more.
    again = laptop(root, tmp_path, *SYNC_FLAGS, "--replace-sync")
    assert again.returncode == 0, again.stderr
    assert config.read_text() == text.replace(old_block, new_block)
    assert backups(tmp_path) == [backup]
    assert "left as it is" in again.stdout


def test_replace_sync_on_the_last_block_of_a_file_without_a_final_newline(tmp_path):
    root = make_umbrella(tmp_path)
    config = config_path(tmp_path)
    head = '[[clusters]]\nname = "leonardo"\nhost = "h.example.org"\nuser = "a"\n\n'
    old = head + umbrella_block("/elsewhere").rstrip("\n")
    _write(config, old)
    result = laptop(root, tmp_path, *SYNC_FLAGS, "--replace-sync")
    assert result.returncode == 0, result.stderr
    assert config.read_text() == head + umbrella_block(str(root), "~/crab-sbatchman")
    (backup,) = backups(tmp_path)
    assert backup.read_text() == old


def test_replace_sync_with_two_umbrella_blocks_that_differ_stops_and_leaves_the_file(tmp_path):
    root = make_umbrella(tmp_path)
    config = config_path(tmp_path)
    text, block = with_umbrella_block("/elsewhere")
    text = text.replace(block, block + "\n" + umbrella_block("/third"))
    _write(config, text)
    result = laptop(root, tmp_path, *SYNC_FLAGS, "--replace-sync")
    assert result.returncode == 1
    assert "more than one" in result.stderr
    assert config.read_text() == text
    assert backups(tmp_path) == []


def test_replace_sync_with_a_dry_run_prints_the_block_and_writes_nothing(tmp_path):
    root = make_umbrella(tmp_path)
    config = config_path(tmp_path)
    text, _ = with_umbrella_block("/elsewhere")
    _write(config, text)
    result = laptop(root, tmp_path, *SYNC_FLAGS, "--replace-sync", "--dry-run")
    assert result.returncode == 0, result.stderr
    assert "would replace the sync block" in result.stdout
    assert f'local = "{root}"' in result.stdout
    assert config.read_text() == text
    assert backups(tmp_path) == []


def test_a_dry_run_without_the_flag_warns_and_asks_nothing(tmp_path):
    root = make_umbrella(tmp_path)
    config = config_path(tmp_path)
    text, _ = with_umbrella_block("/elsewhere")
    _write(config, text)
    result = terminal_install(root, tmp_path, [], *SYNC_FLAGS, "--dry-run", timeout=30)
    assert result.returncode == 0, result.stderr
    assert "ANOTHER folder" in result.stderr
    assert "Replace it?" not in result.stdout + result.stderr
    assert config.read_text() == text


def test_replace_sync_is_refused_with_the_cluster_role(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--role", "cluster", "--account", "TESTACCT", "--replace-sync", env_extra=env_for(tmp_path))
    assert result.returncode == 2
    assert "--replace-sync" in result.stderr and "laptop" in result.stderr
    assert not (tmp_path / "pip.log").exists()


@pytest.mark.parametrize("flags", [["--replace-sync"], ["--no-sync", "--replace-sync"]])
def test_replace_sync_needs_the_sync_flags_and_not_no_sync(tmp_path, flags):
    root = make_umbrella(tmp_path)
    result = laptop(root, tmp_path, *flags)
    assert result.returncode == 2
    assert "--replace-sync" in result.stderr or "--no-sync" in result.stderr
    assert not (tmp_path / "pip.log").exists()
    assert not config_path(tmp_path).exists()


def test_at_a_terminal_a_block_of_another_clone_asks_before_replacing_and_the_default_is_no(tmp_path):
    root = make_umbrella(tmp_path)
    config = config_path(tmp_path)
    text, old_block = with_umbrella_block("/elsewhere")
    _write(config, text)
    for answer in ("", "n", "no", "x"):
        result = terminal_install(root, tmp_path, [answer], *SYNC_FLAGS)
        assert result.returncode == 0, result.stderr
        assert "Replace it? [y/N]" in result.stderr
        assert config.read_text() == text, answer
    assert backups(tmp_path) == []
    result = terminal_install(root, tmp_path, ["y"], *SYNC_FLAGS)
    assert result.returncode == 0, result.stderr
    assert config.read_text() == text.replace(old_block, umbrella_block(str(root), "~/crab-sbatchman"))
    (backup,) = backups(tmp_path)
    assert backup.read_text() == text


def test_the_replace_flag_means_no_question_at_a_terminal(tmp_path):
    root = make_umbrella(tmp_path)
    text, _ = with_umbrella_block("/elsewhere")
    _write(config_path(tmp_path), text)
    result = terminal_install(root, tmp_path, [], *SYNC_FLAGS, "--replace-sync")
    assert result.returncode == 0, result.stderr
    assert "Replace it?" not in result.stdout + result.stderr
    assert sync_blocks(parsed(tmp_path), "leonardo")[0]["local"] == str(root)


def test_help_documents_replace_sync():
    usage = subprocess.run([str(INSTALL), "--help"], capture_output=True, text=True).stdout
    assert "[--replace-sync]" in usage
    entry = usage.split("\n  --replace-sync", 1)[1].split("\n  --no-sync", 1)[0]
    assert "another clone" in entry and "backup" in entry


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


def test_macos_uses_the_application_support_folder(tmp_path):
    root = make_umbrella(tmp_path)
    home = tmp_path / "home"
    mac_folder = platformdirs_folder(home, "", "Darwin")
    # A real run asks the venv python (platformdirs): the stub answers like platformdirs does on a Mac.
    env = env_for(tmp_path, STUB_USER_CONFIG_DIR=str(mac_folder))
    result = run_install(
        root, "--role", "laptop", "--no-check", *SYNC_FLAGS, env_extra=env, path_prefix=pinned_os(tmp_path, "Darwin")
    )
    assert result.returncode == 0, result.stderr
    assert (mac_folder / "remotes-config.toml").is_file()
    assert not config_path(tmp_path).exists()


def test_macos_dry_run_guesses_the_application_support_folder(tmp_path):
    root = make_umbrella(tmp_path)
    home = tmp_path / "home"
    result = run_install(
        root,
        "--role",
        "laptop",
        "--no-check",
        *SYNC_FLAGS,
        "--dry-run",
        env_extra=env_for(tmp_path),
        path_prefix=pinned_os(tmp_path, "Darwin"),
    )
    assert result.returncode == 0, result.stderr
    assert str(home / "Library" / "Application Support" / "sbatchman" / "remotes-config.toml") in result.stdout
    assert not (home / "Library").exists()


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
    wanted = home / ".config" / "sbatchman" / "remotes-config.toml"
    for xdg in ("", "  "):
        # The venv python answers like platformdirs on Linux; the host's own platformdirs is not asked.
        env = {
            "HOME": str(home),
            "XDG_CONFIG_HOME": xdg,
            "STUB_USER_CONFIG_DIR": str(platformdirs_folder(home, xdg, "Linux")),
        }
        args = ("--role", "laptop", "--no-check", *SYNC_FLAGS)
        # A dry run has no venv and uses the shell rule of install.sh itself.
        dry = run_install(root2, *args, "--dry-run", env_extra=env, path_prefix=pinned_os(second, "Linux"))
        assert dry.returncode == 0, dry.stderr
        assert str(wanted) in dry.stdout
        run = run_install(root2, *args, env_extra=env, path_prefix=pinned_os(second, "Linux"))
        assert run.returncode == 0, run.stderr
        assert wanted.is_file()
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


def terminal_install(
    root: Path,
    tmp_path: Path,
    answers: list[str],
    *args: str,
    stderr_tty: bool = True,
    timeout: int = 60,
    env_extra: dict | None = None,
) -> subprocess.CompletedProcess:
    """Runs the laptop install with a real terminal (a pty) on stdin and the answers typed ahead.

    stderr is the terminal too (the prompt is written there), unless stderr_tty is False: then it is
    a pipe, like `./install.sh --role laptop 2>&1 | grep ...` or `2> log`. Whatever the terminal
    shows comes back as .stderr. A child that is still running after `timeout` seconds is killed.
    """
    master, slave = pty.openpty()
    env = dict(os.environ)
    for name in ("PYTHONPATH", "SBATCHMAN_CLUSTER_NAME"):
        env.pop(name, None)
    env.update(env_for(tmp_path))
    env["PATH"] = f"{pinned_os(tmp_path)}{os.pathsep}{env['PATH']}"
    env.update(env_extra or {})
    proc = subprocess.Popen(
        [str(root / "install.sh"), "--role", "laptop", "--no-check", *args],
        cwd=root.parent,
        env=env,
        stdin=slave,
        stdout=subprocess.PIPE,
        stderr=slave if stderr_tty else subprocess.PIPE,
        text=True,
    )
    os.close(slave)
    # Read the terminal while the child runs: macOS drops what is left in a pty once the last
    # holder of the slave side exits, so reading only at the end loses the output there.
    shown: list[bytes] = []

    def read_terminal() -> None:
        try:
            while chunk := os.read(master, 4096):
                shown.append(chunk)
        except OSError:  # EIO: every holder of the slave side has gone
            pass

    reader = threading.Thread(target=read_terminal, daemon=True)
    reader.start()

    def shown_so_far() -> str:
        reader.join(timeout=5)  # a stray grandchild may still hold the terminal
        return b"".join(shown).decode(errors="replace")

    try:
        for answer in answers:
            os.write(master, (answer + "\n").encode())
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            # A question nobody answers: say what was asked instead of a bare timeout.
            proc.kill()
            out, err = proc.communicate()
            if stderr_tty:
                err = shown_so_far()
            pytest.fail(
                f"install.sh was still waiting after {timeout}s (typed ahead: {answers!r}).\n"
                f"stdout:\n{out}\nterminal:\n{err}"
            )
        if stderr_tty:
            err = shown_so_far()
    finally:
        reader.join(timeout=5)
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


def test_stdin_a_terminal_but_stderr_a_pipe_asks_nothing_and_notes_it(tmp_path):
    # `./install.sh --role laptop 2>&1 | grep ...`: the prompt would go into the pipe and the install would
    # wait for an answer nobody sees. Nothing is typed here, so a question would run into the timeout.
    root = make_umbrella(tmp_path)
    result = terminal_install(root, tmp_path, [], stderr_tty=False, timeout=15)
    assert result.returncode == 0, result.stderr
    assert NOTE in result.stderr
    assert "[Y/n]" not in result.stdout + result.stderr
    assert not config_path(tmp_path).exists()
    assert "install.sh finished: role laptop" in result.stdout


# ---- rsync: without it SbatchMan copies with sftp, so no block is written ----

WARNING_NO_RSYNC = (
    "install.sh: warning: rsync is not installed; no sync block written. "
    "Install rsync, then run ./install.sh --role laptop again."
)


# The programs install.sh, the stub venv and the stub pip/sbatchman/crab start (uname is a stub). A
# short list instead of a walk over the whole PATH: a system folder can hold a program this user may not
# even read (macOS /usr/sbin/weakpass_edit). One that this machine lacks is skipped.
TOOLS_WITHOUT_RSYNC = [
    "bash", "sh", "env", "python3", "git", "make", "mktemp", "mkdir", "rm", "cp", "mv", "ln", "cat",
    "dirname", "basename", "head", "tail", "cut", "tr", "sort", "sed", "grep", "awk", "find", "id",
    "readlink", "pwd", "sleep", "date", "ls", "chmod", "touch", "wc", "tee", "true", "false", "test",
]  # fmt: skip


def path_without_rsync(tmp_path: Path) -> str:
    """A PATH with the tools of TOOLS_WITHOUT_RSYNC (symlinks in one folder), a Linux uname, no rsync."""
    folder = tmp_path / "no-rsync-bin"
    folder.mkdir()
    for name in TOOLS_WITHOUT_RSYNC:
        found = shutil.which(name)
        if found is not None:
            (folder / name).symlink_to(found)
    fake_uname(folder, "Linux")
    assert shutil.which("rsync", path=str(folder)) is None
    return str(folder)


def test_without_rsync_no_block_is_written_and_the_warning_says_what_to_do(tmp_path):
    root = make_umbrella(tmp_path)
    result = laptop(root, tmp_path, *SYNC_FLAGS, env={"PATH": path_without_rsync(tmp_path)})
    assert result.returncode == 0, result.stderr
    assert WARNING_NO_RSYNC in result.stderr
    assert not config_path(tmp_path).exists()
    assert "added the sync block" not in result.stdout
    assert "install.sh finished: role laptop" in result.stdout


def test_without_rsync_a_dry_run_prints_no_block_either(tmp_path):
    root = make_umbrella(tmp_path)
    result = laptop(root, tmp_path, *SYNC_FLAGS, "--dry-run", env={"PATH": path_without_rsync(tmp_path)})
    assert result.returncode == 0, result.stderr
    assert WARNING_NO_RSYNC in result.stderr
    assert "[[clusters.sync_dirs]]" not in result.stdout


def test_without_rsync_nothing_is_asked_at_a_terminal(tmp_path):
    root = make_umbrella(tmp_path)
    result = terminal_install(root, tmp_path, [], timeout=15, env_extra={"PATH": path_without_rsync(tmp_path)})
    assert result.returncode == 0, result.stderr
    assert WARNING_NO_RSYNC in result.stderr
    assert "[Y/n]" not in result.stdout + result.stderr
    assert not config_path(tmp_path).exists()


def test_no_sync_with_rsync_missing_says_nothing(tmp_path):
    root = make_umbrella(tmp_path)
    result = laptop(root, tmp_path, "--no-sync", env={"PATH": path_without_rsync(tmp_path)})
    assert result.returncode == 0, result.stderr
    assert "rsync" not in result.stderr


# ---- the config folder comes from platformdirs (the venv python) when the venv exists ----


def test_the_folder_comes_from_the_venv_python_in_a_real_run_and_from_the_shell_rule_in_a_dry_run(tmp_path):
    root = make_umbrella(tmp_path)
    folder = tmp_path / "from-platformdirs" / "sbatchman"
    result = laptop(root, tmp_path, *SYNC_FLAGS, env={"STUB_USER_CONFIG_DIR": str(folder)})
    assert result.returncode == 0, result.stderr
    assert (folder / "remotes-config.toml").is_file()
    assert not config_path(tmp_path).exists()
    # A dry run has no venv: it guesses with the shell rule, whatever the venv python would say.
    second = tmp_path / "second"
    second.mkdir()
    root2 = make_umbrella(second)
    dry = laptop(root2, second, *SYNC_FLAGS, "--dry-run", env={"STUB_USER_CONFIG_DIR": str(folder)})
    assert dry.returncode == 0, dry.stderr
    assert str(second / "home" / "xdg" / "sbatchman" / "remotes-config.toml") in dry.stdout


# ---- the folder on the cluster: an unquoted ~ was expanded by the laptop shell ----


def test_a_remote_that_starts_with_the_laptop_home_gets_a_warning_and_is_still_written(tmp_path):
    root = make_umbrella(tmp_path)
    home = tmp_path / "home"
    flags = [*SYNC_FLAGS[:-1], f"{home}/crab-sbatchman"]
    result = laptop(root, tmp_path, *flags)
    assert result.returncode == 0, result.stderr
    assert "install.sh: warning: --sync-remote" in result.stderr
    assert "expanded" in result.stderr and "'~/" in result.stderr
    assert sync_blocks(parsed(tmp_path), "leonardo")[0]["remote"] == f"{home}/crab-sbatchman"


@pytest.mark.parametrize("remote", ["~/crab-sbatchman", "/work/alice/crab-sbatchman"])
def test_a_remote_that_is_not_under_the_laptop_home_gets_no_warning(tmp_path, remote):
    root = make_umbrella(tmp_path)
    result = laptop(root, tmp_path, *SYNC_FLAGS[:-1], remote)
    assert result.returncode == 0, result.stderr
    assert "warning" not in result.stderr


# ---- ports are numbers, written in decimal ----


def test_a_port_with_a_leading_zero_is_decimal_not_octal(tmp_path):
    root = make_umbrella(tmp_path)
    result = laptop(root, tmp_path, *SYNC_FLAGS, "--sync-port", "08")
    assert result.returncode == 0, result.stderr
    assert parsed(tmp_path)["clusters"][0]["port"] == 8
    assert "value too great" not in result.stderr


@pytest.mark.parametrize("port", ["0", "000", "65536", "0065536", "8o", "-1"])
def test_ports_outside_1_to_65535_are_refused(tmp_path, port):
    root = make_umbrella(tmp_path)
    result = laptop(root, tmp_path, *SYNC_FLAGS, "--sync-port", port)
    assert result.returncode == 2
    assert "--sync-port must be a number from 1 to 65535" in result.stderr
    assert "value too great" not in result.stderr


def test_the_usage_lines_of_the_role_and_the_cluster_flags_line_up():
    usage = subprocess.run([str(INSTALL), "--help"], capture_output=True, text=True).stdout.splitlines()
    role = next(line for line in usage if line.startswith("  --role ROLE"))
    cluster = next(line for line in usage if line.startswith("  --cluster NAME"))
    assert role.index("cluster (default)") == cluster.index("the cluster this install")
    assert "'~/crab-sbatchman'" in "\n".join(usage)


# ---- a folder or a file that cannot be written gives one line, not a traceback ----


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")
def test_a_config_folder_that_cannot_be_written_gives_one_line_and_leaves_the_file(tmp_path):
    root = make_umbrella(tmp_path)
    config = config_path(tmp_path)
    _write(config, MIDDLE)
    config.parent.chmod(0o500)
    try:
        result = laptop(root, tmp_path, *SYNC_FLAGS)
    finally:
        config.parent.chmod(0o700)
    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    assert "install.sh: sync block not written: cannot back up" in result.stderr
    assert "The old file is back" not in result.stderr
    assert config.read_text() == MIDDLE
    assert "install.sh finished" in result.stdout


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")
def test_a_new_file_in_a_folder_that_cannot_be_written_says_nothing_about_an_old_file(tmp_path):
    root = make_umbrella(tmp_path)
    parent = config_path(tmp_path).parent.parent
    parent.mkdir(parents=True)
    parent.chmod(0o500)
    try:
        result = laptop(root, tmp_path, *SYNC_FLAGS)
    finally:
        parent.chmod(0o700)
    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    assert "sync block not written: cannot write" in result.stderr
    assert "The old file is back" not in result.stderr
    assert "could not restore" not in result.stderr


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


def test_the_docs_put_rsync_before_the_dry_run_and_quote_the_remote_folder():
    connect = (REPO / "docs" / "connect.md").read_text()
    assert "rsync must be installed on the laptop and on the cluster" in connect
    assert connect.index("rsync must be installed") < connect.index("sbatchman sync --dry-run")
    for offender in ("CRAB/.venv", "CRAB/local/receipts", "site/local.env", "SbatchMan"):
        assert offender in connect.split("Never pass `-b sftp`")[1].split("Next:")[0]
    assert "--sync-remote '~/crab-sbatchman'" in connect
    for page in ("connect.md", "reference.md"):
        assert "--sync-remote ~/" not in (REPO / "docs" / page).read_text(), page


def test_the_docs_name_sbatchmans_default_excludes_as_listed_in_its_source():
    ssh = REPO / "sbatchman" / "src" / "sbatchman" / "remote" / "ssh.py"
    if not ssh.is_file():
        pytest.skip("the sbatchman submodule is not checked out")
    config = tomllib.loads(re.search(r'DEFAULT_CONFIG: str = """\\\n(.*?)"""', ssh.read_text(), flags=re.DOTALL).group(1))
    names = set(config["global"]["common_excludes"]) | set(config["global"]["sync_excludes"])
    connect = (REPO / "docs" / "connect.md").read_text()
    # .git and __pycache__ are not worth a mention: nobody names a benchmark folder like that.
    for name in names - {".git", "__pycache__"}:
        assert f"`{name}`" in connect, name


def test_the_campaigns_page_runs_the_laptop_install_through_grep_with_no_sync():
    campaigns = (REPO / "docs" / "campaigns.md").read_text()
    assert "./install.sh --role laptop --no-sync 2>&1 | grep" in campaigns
    assert "./install.sh --role laptop 2>&1 | grep" not in campaigns


def test_the_install_page_tells_the_laptop_reader_about_the_sync_question():
    install = (REPO / "docs" / "install.md").read_text()
    assert "--no-sync" in install and "connect.md#send-your-edits-to-the-cluster" in install
    assert len(install.splitlines()) <= 85


def test_the_docs_say_what_happens_to_an_existing_block_and_how_to_replace_it():
    connect = (REPO / "docs" / "connect.md").read_text()
    for needle in ("left as it is", "--replace-sync", "Replace it? [y/N]", "remotes-config.toml.bak-", "another clone"):
        assert needle in connect, needle
    reference = (REPO / "docs" / "reference.md").read_text()
    assert "| `--replace-sync` |" in reference
    assert "A block that already has the alias `umbrella` is left as it is." not in reference


def test_the_campaigns_page_says_save_stays_off_until_the_jobs_file_has_an_app():
    campaigns = (REPO / "docs" / "campaigns.md").read_text()
    assert "stays off until the jobs file has at least one app" in campaigns
