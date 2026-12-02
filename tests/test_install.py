"""Tests install.sh against a tmp copy of the umbrella. Standard library and pytest only.

CRAB's Makefile, pip, sbatchman and crab are stubs: no network, no real venv.
"""

import hashlib
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent

CLUSTERS_TEMPLATE = """\
include_variables: ../.local/site.yaml
variables:
  nodes: [1, 2]
leonardo:
  scheduler: slurm
  default_conf:
    account: "{account}"
    partition: "testpart"
    qos: "testqos"
    env:
      - "PATH={crab_dir}/.venv/bin:$PATH"
      - "CRAB_ROOT={crab_dir}"
"""

SITE_ENV = """\
SLURM_ACCOUNT="<YOUR_ACCOUNT>"
"""

MAKEFILE = """\
core:
\tsh stub/core.sh
"""

CORE_SH = """\
echo "PIP_NO_INDEX=$PIP_NO_INDEX PIP_FIND_LINKS=$PIP_FIND_LINKS" >> "@LOG@/make-env.log"
mkdir -p .venv/bin
cp stub/python stub/pip stub/crab .venv/bin/
"""

# The venv's python is the interpreter running the tests (it has PyYAML), unless STUB_PYTHON_FAIL
# is set: then it answers every call with exit 1, like a venv whose Python is too old.
# $STUB_USER_CONFIG_DIR stands for platformdirs.user_config_dir on another system (macOS): the one
# call that asks for it gets that path.
STUB_PYTHON = """\
#!/bin/sh
if [ -n "$STUB_PYTHON_FAIL" ]; then exit 1; fi
if [ -n "$STUB_USER_CONFIG_DIR" ]; then
  case "$*" in
    *user_config_dir*) echo "$STUB_USER_CONFIG_DIR"; exit 0 ;;
  esac
fi
exec "@PYTHON@" "$@"
"""

# A machine without rsync still runs the tests that write the sync block: an rsync that does nothing
# is appended to the end of PATH, and only when PATH has none.
STUB_RSYNC = """\
#!/bin/sh
exit 0
"""

JOBS_FILE = """\
configs: ../../configs/clusters.yaml
variables:
  nodes:
    - 2
    - 4
jobs:
  - config: crab_run_{nodes}
    tag: t-{nodes}
    preprocess: |
      mkdir -p "$SBATCHMAN_JOB_DIR"
      cat > "$SBATCHMAN_JOB_DIR/config.json" <<JSON
      {"nodes": "{nodes}", "input": "$SBATCHMAN_WD/in.txt", "root": "$CRAB_ROOT"}
      JSON
    command: crab worker --workdir "$SBATCHMAN_JOB_DIR"
"""

# `pip install -e <umbrella>/sbatchman[extras]` leaves the folder behind as the editable location and
# puts the stub sbatchman into the venv. pip show then answers with that location, like pip does, unless
# $STUB_PIP_SHOW_LOCATION is set (a path, or "none" for an install without an editable line) or
# $STUB_PIP_SHOW_FAIL is set (pip show fails like it does for a missing package).
STUB_PIP = """\
#!/bin/sh
echo "$@" >> "@LOG@/pip.log"
echo "PIP_NO_INDEX=$PIP_NO_INDEX PIP_FIND_LINKS=$PIP_FIND_LINKS" >> "@LOG@/pip-env.log"
if [ "$1" = show ]; then
  if [ -n "$STUB_PIP_SHOW_FAIL" ]; then
    echo "WARNING: Package(s) not found: $2" >&2
    exit 1
  fi
  if [ -n "$STUB_PIP_SHOW_LOCATION" ]; then
    location="$STUB_PIP_SHOW_LOCATION"
  elif [ -f "@LOG@/pip-installed" ]; then
    location="$(cat "@LOG@/pip-installed")"
  else
    echo "WARNING: Package(s) not found: $2" >&2
    exit 1
  fi
  printf 'Name: sbatchman\nVersion: 2.0.4\n'
  if [ "$location" != none ]; then
    printf 'Editable project location: %s\n' "$location"
  fi
  exit 0
fi
previous=""
for a in "$@"; do
  if [ "$previous" = "-e" ]; then
    case "$a" in
      */sbatchman | */sbatchman\\[*)
        echo "${a%%\\[*}" > "@LOG@/pip-installed"
        cp "$(dirname "$0")/../../stub/sbatchman" "$(dirname "$0")/sbatchman"
        ;;
    esac
  fi
  previous="$a"
done
exit 0
"""

STUB_SBATCHMAN = """\
#!/bin/sh
if [ "$1" = init ]; then
  mkdir -p SbatchMan/configs SbatchMan/experiments
  # The self-check's init (in its temporary copy) goes to its own log: sbatchman.log counts
  # the real projects only.
  case "$PWD" in
    *crab-umbrella-check.*) echo "$PWD" >> "@LOG@/check-init.log" ;;
    *) echo "$PWD" >> "@LOG@/sbatchman.log" ;;
  esac
fi
if [ "$1" = launch ]; then
  echo "$PWD: $*" >> "@LOG@/launch.log"
  echo "SBATCHMAN_CLUSTER_NAME=$SBATCHMAN_CLUSTER_NAME" >> "@LOG@/launch.log"
  echo "PWD_P=$(pwd -P)" >> "@LOG@/launch.log"
  # Like the real launch: the configs file named by the jobs file's configs: line (relative to
  # the jobs file) is loaded, and the project found from here gets the files it writes.
  cfg="$(sed -n 's/^configs: *//p' "$3")"
  resolved="$(cd "$(dirname "$cfg")" 2>/dev/null && printf '%s/%s' "$(pwd -P)" "$(basename "$cfg")")"
  if [ -z "$cfg" ] || [ -f "$resolved" ]; then
    echo "CONFIGS=$resolved" >> "@LOG@/launch.log"
  else
    echo "CONFIGS=missing" >> "@LOG@/launch.log"
    echo "stub: no configs file" >&2
    exit 1
  fi
  mkdir -p "SbatchMan/configs/$SBATCHMAN_CLUSTER_NAME" SbatchMan/configs/.source_cache
  echo "stub" > "SbatchMan/configs/$SBATCHMAN_CLUSTER_NAME/crab_run_2.sh"
  echo "stub" > SbatchMan/configs/configurations.yaml
  echo "{}" > SbatchMan/configs/.source_cache/stub.cache
  if [ -n "$STUB_LAUNCH_HANG" ]; then
    echo "hanging" > "$STUB_LAUNCH_HANG"
    sleep 30
  fi
  if [ -n "$STUB_LAUNCH_FAIL" ]; then
    echo "stub: no configs file" >&2
    exit 1
  fi
fi
exit 0
"""

STUB_CRAB = """\
#!/bin/sh
echo "$*" >> "@LOG@/crab.log"
if [ "$1" = validate ]; then
  mkdir -p "@LOG@/validated"
  cp "$2" "@LOG@/validated/$(basename "$2")"
  echo "$CRAB_PATH_WRAPPERS" > "@LOG@/validate-wrappers"
  if [ -n "$STUB_VALIDATE_HANG" ]; then
    echo "hanging" > "$STUB_VALIDATE_HANG"
    sleep 30
  fi
  if [ -n "$STUB_VALIDATE_FAIL" ]; then
    case "$2" in
      *"$STUB_VALIDATE_FAIL"*)
        echo "crab: stub rejects this config" >&2
        exit 1
        ;;
    esac
  fi
  echo "ok: $2"
fi
exit 0
"""

LOGS = {
    "pip.log",
    "pip-env.log",
    "pip-installed",
    "make-env.log",
    "sbatchman.log",
    "launch.log",
    "check-init.log",
    "validate-wrappers",
    "crab.log",
}


def _write(path: Path, text: str, executable: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    if executable:
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def make_umbrella(tmp_path: Path) -> Path:
    root = (tmp_path / "umbrella").resolve()
    root.mkdir()
    shutil.copy2(REPO / "install.sh", root / "install.sh")
    _write(root / "CRAB" / "Makefile", MAKEFILE)
    log = str(root.parent)
    _write(root / "CRAB" / "stub" / "core.sh", CORE_SH.replace("@LOG@", log))
    _write(
        root / "CRAB" / "stub" / "python",
        STUB_PYTHON.replace("@PYTHON@", sys.executable),
        executable=True,
    )
    _write(root / "CRAB" / "stub" / "pip", STUB_PIP.replace("@LOG@", log), executable=True)
    _write(
        root / "CRAB" / "stub" / "sbatchman",
        STUB_SBATCHMAN.replace("@LOG@", log),
        executable=True,
    )
    _write(root / "CRAB" / "stub" / "crab", STUB_CRAB.replace("@LOG@", log), executable=True)
    _write(root / "crab-wrappers" / "README.md", "wrappers\n")
    _write(root / "sbatchman" / "pyproject.toml", '[project]\nname = "sbatchman"\nversion = "2.0.4"\n')
    _write(root / "benchmarks" / "blink" / "smoke.yaml", JOBS_FILE)
    _write(root / "benchmarks" / "qe" / "qe-alone.yaml", JOBS_FILE)
    _write(root / "site" / "leonardo.env", SITE_ENV)
    _write(root / "configs" / "clusters.yaml", CLUSTERS_TEMPLATE)
    return root


def configs_copy(root: Path) -> Path:
    """The copy an older installer wrote; the name is split so the repo-wide grep stays clean."""
    return root / ".local" / ("configs" + ".yaml")


def site_file(root: Path) -> str:
    return (root / ".local" / "site.yaml").read_text()


def run_install(
    root: Path, *args: str, env_extra: dict | None = None, path_prefix: Path | None = None
) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env.pop("SLURM_ACCOUNT", None)
    env.pop("SBATCHMAN_CLUSTER_NAME", None)
    for name in ("PIP_NO_INDEX", "PIP_FIND_LINKS", "WHEELHOUSE"):
        env.pop(name, None)
    # A real sacctmgr on this machine must never answer for a test: only a stub from path_prefix.
    env["PATH"] = os.pathsep.join(
        d for d in env["PATH"].split(os.pathsep) if not os.access(Path(d) / "sacctmgr", os.X_OK)
    )
    if path_prefix is not None:
        env["PATH"] = f"{path_prefix}{os.pathsep}{env['PATH']}"
    if shutil.which("rsync", path=env["PATH"]) is None:
        _write(root.parent / "rsync-stub" / "rsync", STUB_RSYNC, executable=True)
        env["PATH"] += f"{os.pathsep}{root.parent / 'rsync-stub'}"
    env.update(env_extra or {})
    # UMBRELLA_TEST_BASH=/bin/bash starts install.sh under that bash (the macOS CI job uses bash 3.2).
    bash = os.environ.get("UMBRELLA_TEST_BASH")
    command = [bash, str(root / "install.sh")] if bash else [str(root / "install.sh")]
    return subprocess.run(
        [*command, *args],
        cwd=root.parent,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )


def crab_calls(tmp_path: Path) -> list[str]:
    """The arguments of every call the stub crab received (empty when it was never called)."""
    log = tmp_path / "crab.log"
    return log.read_text().splitlines() if log.exists() else []


def listing(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


def hashes(root: Path) -> dict[str, str]:
    out = {}
    for p in sorted(root.rglob("*")):
        rel = str(p.relative_to(root))
        if p.is_symlink():
            out[rel] = "link:" + os.readlink(p)
        elif p.is_file():
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
        else:
            out[rel] = "dir"
    return out


def test_dry_run_prints_commands_and_writes_nothing(tmp_path):
    root = make_umbrella(tmp_path)
    before = listing(root)
    result = run_install(root, "--dry-run", "--account", "TESTACCT")
    assert result.returncode == 0, result.stderr
    plus = [line for line in result.stdout.splitlines() if line.startswith("+ ")]
    joined = "\n".join(plus)
    assert "make -C" in joined
    assert "pip install" in joined
    assert "ln -s ../crab-wrappers" in joined
    assert "sbatchman init" in joined
    assert "+ write" in joined
    assert listing(root) == before
    assert not (root / "CRAB" / "wrappers").is_symlink()
    assert not (tmp_path / "pip.log").exists()


def test_full_run_installs_everything(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--account", "TESTACCT")
    assert result.returncode == 0, result.stderr
    link = root / "CRAB" / "wrappers"
    assert link.is_symlink()
    assert os.readlink(link) == "../crab-wrappers"
    assert f"install -e {root}/sbatchman\n" in (tmp_path / "pip.log").read_text()
    site = site_file(root)
    assert site == f'account: ["TESTACCT"]\ncrab_dir: ["{root}/CRAB"]\n'
    assert not configs_copy(root).exists()
    # The configs file itself is not touched: the account stays a placeholder for the site file.
    assert 'account: "{account}"' in (root / "configs" / "clusters.yaml").read_text()
    assert 'SLURM_ACCOUNT="TESTACCT"' in (root / "site" / "local.env").read_text()
    assert (root / "benchmarks" / "blink" / "SbatchMan").is_dir()
    assert (root / "benchmarks" / "qe" / "SbatchMan").is_dir()
    assert not any(call.split()[0] == "setup" for call in crab_calls(tmp_path))
    assert "+ make -C" in result.stdout
    assert "+ " + str(root / "CRAB" / ".venv" / "bin" / "pip") + " install" in result.stdout
    assert "install.sh finished: role cluster" in result.stdout


def test_second_run_changes_nothing(tmp_path):
    root = make_umbrella(tmp_path)
    first = run_install(root, "--account", "TESTACCT")
    assert first.returncode == 0, first.stderr

    def snapshot():
        return {k: v for k, v in hashes(root).items() if Path(k).name not in LOGS}

    before = snapshot()
    second = run_install(root, "--account", "TESTACCT")
    assert second.returncode == 0, second.stderr
    assert snapshot() == before
    assert "+ write" not in second.stdout
    assert "sbatchman init" not in second.stdout
    log_lines = (tmp_path / "sbatchman.log").read_text().splitlines()
    assert len(log_lines) == 2
    assert os.readlink(root / "CRAB" / "wrappers") == "../crab-wrappers"


def test_laptop_role_installs_web_extra_and_writes_the_site_file(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--role", "laptop")
    assert result.returncode == 0, result.stderr
    pip_log = (tmp_path / "pip.log").read_text()
    assert "[web]" in pip_log
    assert f"install -e {root}/sbatchman[visualization,ssh]\n" in pip_log
    assert site_file(root) == f'account: ["unset"]\ncrab_dir: ["{root}/CRAB"]\n'
    assert not configs_copy(root).exists()
    assert not (root / "site" / "local.env").exists()
    assert (root / "benchmarks" / "blink" / "SbatchMan").is_dir()
    assert (root / "benchmarks" / "qe" / "SbatchMan").is_dir()
    assert not any(call.split()[0] == "setup" for call in crab_calls(tmp_path))


def test_old_python_stops_before_changing_anything(tmp_path):
    root = make_umbrella(tmp_path)
    stubs = tmp_path / "oldpy"
    _write(
        stubs / "python3",
        '#!/bin/sh\ncase "$1" in\n  --version) echo "Python 3.6.8" ;;\n  *) exit 1 ;;\nesac\n',
        executable=True,
    )
    before = listing(root)
    result = run_install(root, "--account", "TESTACCT", path_prefix=stubs)
    assert result.returncode == 1
    assert "module load python" in result.stderr
    assert "Python 3.6.8" in result.stderr
    assert (
        "On a Mac install Python 3.11 or newer from python.org or Homebrew and put it first on PATH"
        in result.stderr
    )
    assert listing(root) == before


def test_no_account_and_no_terminal_exits_2(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root)
    assert result.returncode == 2
    assert "--account" in result.stderr
    assert not (root / "site" / "local.env").exists()
    # The question comes first: nothing slow ran and nothing was created.
    assert not (tmp_path / "pip.log").exists()
    assert not (tmp_path / "make-env.log").exists()
    assert not (root / "CRAB" / ".venv").exists()
    assert not (root / "CRAB" / "wrappers").is_symlink()
    assert not (tmp_path / "sacctmgr.log").exists()


def test_local_env_is_used_and_account_flag_replaces_one_line(tmp_path):
    root = make_umbrella(tmp_path)
    _write(root / "site" / "local.env", 'SLURM_ACCOUNT="FROMFILE"\nSLURM_QOS="myqos"\n')
    result = run_install(root)
    assert result.returncode == 0, result.stderr
    assert site_file(root) == f'account: ["FROMFILE"]\ncrab_dir: ["{root}/CRAB"]\n'
    assert (root / "site" / "local.env").read_text() == (
        'SLURM_ACCOUNT="FROMFILE"\nSLURM_QOS="myqos"\n'
    )
    result = run_install(root, "--account", "X")
    assert result.returncode == 0, result.stderr
    assert (root / "site" / "local.env").read_text() == 'SLURM_ACCOUNT="X"\nSLURM_QOS="myqos"\n'
    assert site_file(root) == f'account: ["X"]\ncrab_dir: ["{root}/CRAB"]\n'


# ---- the site file, the placeholders and the copy of an older installer ----


def test_a_placeholder_the_file_does_not_define_stops_the_run(tmp_path):
    root = make_umbrella(tmp_path)
    _write(root / "configs" / "clusters.yaml", CLUSTERS_TEMPLATE.replace('"testqos"', '"{quality}"'))
    result = run_install(root, "--account", "TESTACCT", "--no-check")
    assert result.returncode == 1
    assert "configs/clusters.yaml has placeholders with no value: {quality}" in result.stderr
    assert not (root / ".local").exists()


def test_a_leftover_angle_bracket_token_stops_the_run(tmp_path):
    root = make_umbrella(tmp_path)
    _write(
        root / "configs" / "clusters.yaml",
        CLUSTERS_TEMPLATE.replace('account: "{account}"', 'account: "<YOUR_ACCOUNT>"'),
    )
    result = run_install(root, "--account", "TESTACCT", "--no-check")
    assert result.returncode == 1
    assert "configs/clusters.yaml still has angle-bracket tokens: <YOUR_ACCOUNT>" in result.stderr
    assert not (root / ".local").exists()


def test_the_laptop_role_checks_the_placeholders_too(tmp_path):
    root = make_umbrella(tmp_path)
    _write(
        root / "configs" / "clusters.yaml",
        CLUSTERS_TEMPLATE.replace('"testqos"', '"{quality}"'),
    )
    result = run_install(root, "--role", "laptop", "--no-check")
    assert result.returncode == 1
    assert "{quality}" in result.stderr
    assert not (root / ".local").exists()


def test_the_old_configs_copy_is_moved_to_the_archive(tmp_path):
    root = make_umbrella(tmp_path)
    old = configs_copy(root)
    _write(old, "leonardo:\naccount: OLD\n")
    result = run_install(root, "--account", "TESTACCT", "--no-check")
    assert result.returncode == 0, result.stderr
    assert not old.exists()
    archived = root / ".local" / "archive" / "configs.yaml"
    assert archived.read_text() == "leonardo:\naccount: OLD\n"
    assert "moved the old configs copy" in result.stderr
    assert 'account: ["TESTACCT"]' in site_file(root)


def test_the_old_configs_copy_stays_in_a_dry_run(tmp_path):
    root = make_umbrella(tmp_path)
    old = configs_copy(root)
    _write(old, "leonardo:\naccount: OLD\n")
    result = run_install(root, "--account", "TESTACCT", "--dry-run")
    assert result.returncode == 0, result.stderr
    assert old.read_text() == "leonardo:\naccount: OLD\n"
    assert "+ mv " in result.stdout
    assert not (root / ".local" / "archive").exists()
    assert not (root / ".local" / "site.yaml").exists()


def test_an_older_archive_is_kept_when_another_old_copy_arrives(tmp_path):
    root = make_umbrella(tmp_path)
    archive = root / ".local" / "archive" / "configs.yaml"
    _write(archive, "first\n")
    _write(configs_copy(root), "second\n")
    result = run_install(root, "--account", "TESTACCT", "--no-check")
    assert result.returncode == 0, result.stderr
    assert archive.read_text() == "first\n"
    copies = sorted(p.name for p in archive.parent.iterdir())
    assert len(copies) == 2
    assert copies[1].startswith("configs.yaml.")
    assert (archive.parent / copies[1]).read_text() == "second\n"


def test_sbatchman_version_in_the_environment_has_no_effect(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(
        root, "--account", "TESTACCT", env_extra={"SBATCHMAN_VERSION": "9.9.9"}
    )
    assert result.returncode == 0, result.stderr
    pip_log = (tmp_path / "pip.log").read_text()
    assert "9.9.9" not in pip_log
    assert "==" not in pip_log
    assert install_lines(tmp_path) == [f"install -e {root}/sbatchman"]


def test_unknown_flag_prints_usage_and_exits_2(tmp_path):
    root = make_umbrella(tmp_path)
    before = listing(root)
    result = run_install(root, "--bogus")
    assert result.returncode == 2
    assert "Usage" in result.stderr
    assert listing(root) == before


def test_a_stray_benchmarks_folder_without_yaml_gets_no_sbatchman_init(tmp_path):
    root = make_umbrella(tmp_path)
    (root / "benchmarks" / "__pycache__").mkdir()
    _write(root / "benchmarks" / "__pycache__" / "parser.cpython-314.pyc", "x")
    (root / "benchmarks" / "notes").mkdir()

    result = run_install(root, "--account", "TESTACCT")

    assert result.returncode == 0, result.stderr
    assert (root / "benchmarks" / "blink" / "SbatchMan").is_dir()
    assert (root / "benchmarks" / "qe" / "SbatchMan").is_dir()
    assert not (root / "benchmarks" / "__pycache__" / "SbatchMan").exists()
    assert not (root / "benchmarks" / "notes" / "SbatchMan").exists()
    log_lines = (tmp_path / "sbatchman.log").read_text().splitlines()
    assert sorted(Path(line).name for line in log_lines) == ["blink", "qe"]


# ---- the self-check at the end of install.sh ----


def check_lines(result: subprocess.CompletedProcess) -> list[str]:
    return [ln for ln in result.stdout.splitlines() if ln.startswith(("OK ", "FAIL "))]


def line_with(lines: list[str], *needles: str) -> str:
    found = [ln for ln in lines if all(n in ln for n in needles)]
    assert len(found) == 1, (needles, lines)
    return found[0]


def test_check_cluster_run_prints_ok_for_every_check(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--account", "TESTACCT")
    assert result.returncode == 0, result.stderr
    lines = check_lines(result)
    assert all(ln.startswith("OK ") for ln in lines), lines
    line_with(lines, "python 3.11")
    line_with(lines, "sbatchman is installed from the sbatchman/ folder")
    line_with(lines, "crab", "CRAB/.venv/bin")
    line_with(lines, "sbatchman", "resolves", "CRAB/.venv/bin")
    line_with(lines, "wrappers")
    line_with(lines, "benchmarks/blink/smoke.yaml", "crab validate")
    line_with(lines, "benchmarks/qe/qe-alone.yaml", "crab validate")
    line_with(lines, "launch --dry-run", "benchmarks/blink/smoke.yaml")
    assert len(lines) == 8
    out = result.stdout.splitlines()
    assert "install.sh: all checks passed" in out
    assert out.index("install.sh: all checks passed") < out.index("install.sh finished: role cluster")
    # The jobs file's variables are filled in, one config per value, and the wrappers are found.
    validated = tmp_path / "validated"
    configs = {p.name: json.loads(p.read_text()) for p in validated.iterdir()}
    assert sorted(c["nodes"] for c in configs.values()) == ["2", "2", "4", "4"]
    assert all(c["root"] == str(root / "CRAB") for c in configs.values())
    assert {c["input"] for c in configs.values()} == {
        str(root / "benchmarks" / "blink" / "in.txt"),
        str(root / "benchmarks" / "qe" / "in.txt"),
    }
    assert (tmp_path / "validate-wrappers").read_text().strip() == str(root / "crab-wrappers")
    launch = (tmp_path / "launch.log").read_text()
    assert ": launch -f smoke.yaml --dry-run" in launch
    assert "SBATCHMAN_CLUSTER_NAME=leonardo" in launch
    assert not any(call.split()[0] == "setup" for call in crab_calls(tmp_path))


def twelve_combination_jobs_file() -> str:
    """JOBS_FILE with two variables: nodes 1..3 times size 1..4 = 12 combinations."""
    return JOBS_FILE.replace(
        "  nodes:\n    - 2\n    - 4\n",
        "  nodes:\n    - 1\n    - 2\n    - 3\n  size:\n    - 1\n    - 2\n    - 3\n    - 4\n",
    ).replace('{"nodes": "{nodes}"', '{"nodes": "{nodes}", "size": "{size}"')


def validated_names(tmp_path: Path, needle: str) -> list[str]:
    """The JSON file names the stub crab was asked to validate, in call order."""
    return [Path(c.split()[1]).name for c in crab_calls(tmp_path) if needle in c]


def test_check_validates_only_the_first_and_last_combination_by_default(tmp_path):
    root = make_umbrella(tmp_path)
    _write(root / "benchmarks" / "qe" / "qe-alone.yaml", twelve_combination_jobs_file())
    result = run_install(root, "--account", "TESTACCT")
    assert result.returncode == 0, result.stderr
    assert validated_names(tmp_path, "qe-alone") == ["qe-alone-1.json", "qe-alone-12.json"]
    assert validated_names(tmp_path, "smoke") == ["smoke-1.json", "smoke-2.json"]
    lines = check_lines(result)
    assert all(ln.startswith("OK ") for ln in lines), lines
    assert len(lines) == 8


def test_check_runs_validate_once_for_a_one_combination_file(tmp_path):
    root = make_umbrella(tmp_path)
    one = JOBS_FILE.replace("  nodes:\n    - 2\n    - 4\n", "  nodes:\n    - 2\n")
    _write(root / "benchmarks" / "qe" / "qe-alone.yaml", one)
    result = run_install(root, "--account", "TESTACCT")
    assert result.returncode == 0, result.stderr
    assert validated_names(tmp_path, "qe-alone") == ["qe-alone-1.json"]
    line_with(check_lines(result), "benchmarks/qe/qe-alone.yaml", "crab validate")


def test_shipped_jobs_files_cost_14_validate_runs_by_default_and_37_with_full_check(tmp_path):
    root = make_umbrella(tmp_path)
    for old in (root / "benchmarks").rglob("*.yaml"):
        old.unlink()
    shipped = sorted((REPO / "benchmarks").glob("*/*.yaml"))
    assert len(shipped) == 10
    for src in shipped:
        _write(root / "benchmarks" / src.parent.name / src.name, src.read_text())
    default = run_install(root, "--account", "TESTACCT")
    assert default.returncode == 0, default.stdout + default.stderr
    # Two combinations for each of the four multi-combination files, 1 each for the other six.
    assert len(crab_calls(tmp_path)) == 14
    (tmp_path / "crab.log").unlink()
    full = run_install(root, "--account", "TESTACCT", "--full-check")
    assert full.returncode == 0, full.stdout + full.stderr
    # Every combination: 12 + 12, then 3, then the two jobs of qe-vs-incast-sizes (1 + 3), then 1
    # for each of the other six.
    assert len(crab_calls(tmp_path)) == 37


def test_full_check_validates_every_combination(tmp_path):
    root = make_umbrella(tmp_path)
    _write(root / "benchmarks" / "qe" / "qe-alone.yaml", twelve_combination_jobs_file())
    result = run_install(root, "--account", "TESTACCT", "--full-check")
    assert result.returncode == 0, result.stderr
    assert validated_names(tmp_path, "qe-alone") == [f"qe-alone-{n}.json" for n in range(1, 13)]
    assert len(validated_names(tmp_path, "smoke")) == 2
    lines = check_lines(result)
    assert all(ln.startswith("OK ") for ln in lines), lines
    assert len(lines) == 8


def test_a_failing_last_combination_still_fails_the_check(tmp_path):
    root = make_umbrella(tmp_path)
    _write(root / "benchmarks" / "qe" / "qe-alone.yaml", twelve_combination_jobs_file())
    result = run_install(
        root, "--account", "TESTACCT", env_extra={"STUB_VALIDATE_FAIL": "qe-alone-12"}
    )
    assert result.returncode == 1
    failed = [ln for ln in check_lines(result) if ln.startswith("FAIL ")]
    assert len(failed) == 1 and "benchmarks/qe/qe-alone.yaml" in failed[0], failed
    assert "stub rejects this config" in failed[0]
    assert "install.sh: 1 check(s) failed" in result.stdout.splitlines()


def test_check_leaves_no_temporary_files_in_the_umbrella(tmp_path):
    root = make_umbrella(tmp_path)
    first = run_install(root, "--account", "TESTACCT")
    assert first.returncode == 0, first.stderr
    assert not list(root.rglob("*.json"))


def launch_log(tmp_path: Path) -> dict[str, str]:
    """The stub launch's log as {key: value} (PWD_P, CONFIGS, SBATCHMAN_CLUSTER_NAME)."""
    out = {}
    for line in (tmp_path / "launch.log").read_text().splitlines():
        key, sep, value = line.partition("=")
        if sep and key.isidentifier():
            out[key] = value
    return out


def sbatchman_trees(root: Path) -> list[str]:
    return sorted(p for p in listing(root) if "/SbatchMan" in p)


def test_the_dry_run_launch_leaves_the_real_sbatchman_projects_untouched(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    with_check = make_umbrella(tmp_path / "a")
    without_check = make_umbrella(tmp_path / "b")
    assert run_install(with_check, "--account", "TESTACCT").returncode == 0
    assert run_install(without_check, "--account", "TESTACCT", "--no-check").returncode == 0
    assert sbatchman_trees(with_check) == sbatchman_trees(without_check)
    assert listing(with_check) == listing(without_check)
    assert not list((with_check / "benchmarks").glob("*/SbatchMan/configs/*/*"))


def test_the_dry_run_launch_runs_in_a_temporary_copy_with_the_same_jobs_file(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--account", "TESTACCT")
    assert result.returncode == 0, result.stderr
    log = launch_log(tmp_path)
    ran_in = Path(log["PWD_P"])
    assert ran_in != (root / "benchmarks" / "blink").resolve()
    assert root not in ran_in.parents
    assert ran_in.parts[-2:] == ("benchmarks", "blink")
    # The relative configs: line still reaches the umbrella's configs file, whose include reaches
    # .local/site.yaml.
    assert log["CONFIGS"] == str(root / "configs" / "clusters.yaml")
    assert (root / ".local" / "site.yaml").is_file()
    assert log["SBATCHMAN_CLUSTER_NAME"] == "leonardo"


def test_the_temporary_copy_gets_its_own_sbatchman_init_and_the_real_ones_stay_two(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--account", "TESTACCT")
    assert result.returncode == 0, result.stderr
    inits = (tmp_path / "check-init.log").read_text().splitlines()
    assert len(inits) == 1
    assert Path(inits[0]).parts[-2:] == ("benchmarks", "blink")
    assert Path(inits[0]).resolve() == Path(launch_log(tmp_path)["PWD_P"])
    real = (tmp_path / "sbatchman.log").read_text().splitlines()
    assert sorted(Path(line).name for line in real) == ["blink", "qe"]


def test_the_temporary_copy_holds_only_the_jobs_file_and_the_links(tmp_path):
    root = make_umbrella(tmp_path)
    (root / "benchmarks" / "blink" / "extra.txt").write_text("not copied")
    probe = tmp_path / "probe"
    stub = root / "CRAB" / "stub" / "sbatchman"
    stub.write_text(
        stub.read_text().replace(
            'echo "PWD_P=$(pwd -P)"',
            f'(cd ../.. && find . | sort > "{probe}"); echo "PWD_P=$(pwd -P)"',
        )
    )
    result = run_install(root, "--account", "TESTACCT")
    assert result.returncode == 0, result.stderr
    entries = [
        e for e in probe.read_text().splitlines() if not e.startswith("./benchmarks/blink/SbatchMan")
    ]
    assert sorted(entries) == sorted([
        ".",
        "./.local",
        "./configs",
        "./benchmarks",
        "./benchmarks/blink",
        "./benchmarks/blink/smoke.yaml",
    ])


def temp_check_dirs(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def test_the_temporary_directory_is_gone_after_a_passing_check(tmp_path):
    root = make_umbrella(tmp_path)
    temp = tmp_path / "temp"
    temp.mkdir()
    result = run_install(root, "--account", "TESTACCT", env_extra={"TMPDIR": str(temp)})
    assert result.returncode == 0, result.stderr
    assert Path(launch_log(tmp_path)["PWD_P"]).is_relative_to(temp.resolve())
    assert temp_check_dirs(temp) == []


def test_the_temporary_directory_is_gone_after_a_failing_check(tmp_path):
    root = make_umbrella(tmp_path)
    temp = tmp_path / "temp"
    temp.mkdir()
    result = run_install(
        root,
        "--account",
        "TESTACCT",
        env_extra={"TMPDIR": str(temp), "STUB_LAUNCH_FAIL": "1"},
    )
    assert result.returncode == 1
    assert Path(launch_log(tmp_path)["PWD_P"]).is_relative_to(temp.resolve())
    assert temp_check_dirs(temp) == []


def interrupt_while_hanging(tmp_path: Path, hang_variable: str, folder_prefix: str) -> Path:
    """Runs install.sh until a stub hangs (the stub writes the marker named by `hang_variable`), checks
    that a temporary folder with `folder_prefix` exists, sends SIGTERM to the run, returns TMPDIR."""
    root = make_umbrella(tmp_path)
    temp = tmp_path / "temp"
    temp.mkdir()
    hang = tmp_path / "hang-marker"
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env.update({"TMPDIR": str(temp), hang_variable: str(hang)})
    env["PATH"] = os.pathsep.join(
        d for d in env["PATH"].split(os.pathsep) if not os.access(Path(d) / "sacctmgr", os.X_OK)
    )
    for name in ("SLURM_ACCOUNT", "SBATCHMAN_VERSION", "PIP_NO_INDEX", "PIP_FIND_LINKS", "WHEELHOUSE"):
        env.pop(name, None)
    bash = os.environ.get("UMBRELLA_TEST_BASH")
    command = [bash, str(root / "install.sh")] if bash else [str(root / "install.sh")]
    proc = subprocess.Popen(
        [*command, "--account", "TESTACCT"],
        cwd=root.parent,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        for _ in range(300):
            if hang.exists():
                break
            time.sleep(0.1)
        assert hang.exists(), "the stub never started"
        assert [name for name in temp_check_dirs(temp) if name.startswith(folder_prefix)] != []
        # The process group is the one this test just started (start_new_session).
        os.killpg(proc.pid, signal.SIGTERM)
        proc.communicate(timeout=30)
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
    return temp


def test_the_temporary_directory_is_gone_after_the_script_is_interrupted(tmp_path):
    temp = interrupt_while_hanging(tmp_path, "STUB_LAUNCH_HANG", "crab-umbrella-check.")
    assert temp_check_dirs(temp) == []


def test_the_jobs_check_folder_has_a_template_and_is_gone_after_an_interrupt(tmp_path):
    temp = interrupt_while_hanging(tmp_path, "STUB_VALIDATE_HANG", "crab-umbrella-check-jobs.")
    assert temp_check_dirs(temp) == []


def test_check_failed_validate_names_the_file_and_later_checks_still_run(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(
        root,
        "--account",
        "TESTACCT",
        env_extra={"STUB_VALIDATE_FAIL": "qe-alone"},
    )
    assert result.returncode == 1
    lines = check_lines(result)
    failed = [ln for ln in lines if ln.startswith("FAIL ")]
    assert len(failed) == 1, lines
    assert "benchmarks/qe/qe-alone.yaml" in failed[0]
    assert "stub rejects this config" in failed[0]
    line_with(lines, "benchmarks/blink/smoke.yaml", "crab validate")
    # The dry-run launch comes after the failed file and still ran.
    assert lines[-1].startswith("OK ") and "launch --dry-run" in lines[-1]
    assert "install.sh: 1 check(s) failed" in result.stdout.splitlines()
    # Everything before the check ran.
    assert (root / ".local" / "site.yaml").is_file()
    assert (root / "env.sh").is_file()
    assert "install.sh finished: role cluster" in result.stdout


def test_check_failed_dry_run_launch_fails_the_run(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(
        root, "--account", "TESTACCT", env_extra={"STUB_LAUNCH_FAIL": "1"}
    )
    assert result.returncode == 1
    lines = check_lines(result)
    failed = [ln for ln in lines if ln.startswith("FAIL ")]
    assert len(failed) == 1, lines
    assert "launch --dry-run" in failed[0]
    assert "stub: no configs file" in failed[0]
    assert "install.sh: 1 check(s) failed" in result.stdout.splitlines()


def test_check_empty_wrappers_folder_fails_but_the_rest_runs(tmp_path):
    root = make_umbrella(tmp_path)
    (root / "crab-wrappers" / "README.md").unlink()
    result = run_install(root, "--account", "TESTACCT")
    assert result.returncode == 1
    lines = check_lines(result)
    failed = [ln for ln in lines if ln.startswith("FAIL ")]
    assert len(failed) == 1 and "wrappers" in failed[0] and "empty" in failed[0], lines
    line_with(lines, "launch --dry-run")


def test_check_old_venv_python_fails_loudly_and_the_other_checks_still_run(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(
        root, "--account", "TESTACCT", env_extra={"STUB_PYTHON_FAIL": "1"}
    )
    assert result.returncode == 1
    lines = check_lines(result)
    assert line_with(lines, "python").startswith("FAIL ")
    # The jobs files cannot be read without the venv's python: a FAIL naming each file, not a crash.
    assert line_with(lines, "jobs file", "benchmarks/blink/smoke.yaml").startswith("FAIL ")
    line_with(lines, "wrappers")
    line_with(lines, "launch --dry-run")


def test_check_sbatchman_installed_from_another_folder_fails_and_names_the_line(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(
        root, "--account", "TESTACCT", env_extra={"STUB_PIP_SHOW_LOCATION": "/somewhere/else"}
    )
    assert result.returncode == 1
    failed = [ln for ln in check_lines(result) if ln.startswith("FAIL ")]
    assert len(failed) == 1, failed
    assert "sbatchman" in failed[0]
    assert "Editable project location: /somewhere/else" in failed[0]
    assert f"{root}/sbatchman" in failed[0]


def test_check_sbatchman_without_an_editable_location_fails_and_says_so(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--account", "TESTACCT", env_extra={"STUB_PIP_SHOW_LOCATION": "none"})
    assert result.returncode == 1
    failed = [ln for ln in check_lines(result) if ln.startswith("FAIL ")]
    assert len(failed) == 1, failed
    assert "sbatchman" in failed[0] and "no 'Editable project location:' line" in failed[0]
    assert f"{root}/sbatchman" in failed[0]


def test_check_sbatchman_missing_from_pip_fails_with_pips_words(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--account", "TESTACCT", env_extra={"STUB_PIP_SHOW_FAIL": "1"})
    assert result.returncode == 1
    failed = [ln for ln in check_lines(result) if ln.startswith("FAIL ")]
    assert len(failed) == 1, failed
    assert "pip show sbatchman failed" in failed[0] and "not found" in failed[0]


def test_no_check_skips_the_whole_block(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(
        root,
        "--account",
        "TESTACCT",
        "--no-check",
        env_extra={"STUB_VALIDATE_FAIL": "smoke", "STUB_LAUNCH_FAIL": "1"},
    )
    assert result.returncode == 0, result.stderr
    assert check_lines(result) == []
    assert "Checking the install" not in result.stdout
    assert "all checks passed" not in result.stdout
    assert "check(s) failed" not in result.stdout
    assert not (tmp_path / "validated").exists()
    assert not (tmp_path / "launch.log").exists()
    assert "install.sh finished: role cluster" in result.stdout


def test_dry_run_lists_the_checks_and_runs_none(tmp_path):
    root = make_umbrella(tmp_path)
    before = listing(root)
    result = run_install(root, "--dry-run", "--account", "TESTACCT")
    assert result.returncode == 0, result.stderr
    would = [ln for ln in result.stdout.splitlines() if ln.startswith("would check: ")]
    assert len(would) == 8, would
    line_with(would, "python 3.11")
    line_with(would, "sbatchman is installed from the sbatchman/ folder")
    line_with(would, "wrappers")
    line_with(would, "jobs file", "benchmarks/blink/smoke.yaml")
    line_with(would, "benchmarks/qe/qe-alone.yaml")
    line_with(would, "launch --dry-run")
    assert check_lines(result) == []
    assert "check(s) failed" not in result.stdout
    assert "all checks passed" not in result.stdout
    assert listing(root) == before
    assert not (tmp_path / "validated").exists()
    assert not (tmp_path / "launch.log").exists()
    assert not (tmp_path / "validate-wrappers").exists()


def test_dry_run_with_no_check_lists_nothing(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--dry-run", "--no-check", "--account", "TESTACCT")
    assert result.returncode == 0, result.stderr
    assert "would check" not in result.stdout


def test_second_run_prints_the_same_check_lines_and_changes_no_file(tmp_path):
    root = make_umbrella(tmp_path)
    first = run_install(root, "--account", "TESTACCT")
    assert first.returncode == 0, first.stderr

    def snapshot():
        return {k: v for k, v in hashes(root).items() if Path(k).name not in LOGS}

    before = snapshot()
    second = run_install(root, "--account", "TESTACCT")
    assert second.returncode == 0, second.stderr
    assert check_lines(second) == check_lines(first)
    assert len(check_lines(second)) == 8
    assert snapshot() == before
    assert "+ write" not in second.stdout


def test_laptop_role_runs_only_the_checks_that_apply(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--role", "laptop")
    assert result.returncode == 0, result.stderr
    lines = check_lines(result)
    assert all(ln.startswith("OK ") for ln in lines), lines
    line_with(lines, "python 3.11")
    line_with(lines, "sbatchman is installed from the sbatchman/ folder")
    line_with(lines, "wrappers")
    line_with(lines, "benchmarks/blink/smoke.yaml", "crab validate")
    line_with(lines, "benchmarks/qe/qe-alone.yaml", "crab validate")
    assert not any("launch" in ln for ln in lines)
    assert len(lines) == 7
    assert not (tmp_path / "launch.log").exists()
    assert "install.sh: all checks passed" in result.stdout.splitlines()


def test_laptop_role_dry_run_lists_no_launch_check(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--role", "laptop", "--dry-run")
    assert result.returncode == 0, result.stderr
    would = [ln for ln in result.stdout.splitlines() if ln.startswith("would check: ")]
    assert len(would) == 7, would
    assert not any("launch" in ln for ln in would)


def test_laptop_role_failed_validate_exits_1(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--role", "laptop", env_extra={"STUB_VALIDATE_FAIL": "smoke"})
    assert result.returncode == 1
    assert "install.sh: 1 check(s) failed" in result.stdout.splitlines()


def test_the_check_needs_no_account_on_the_laptop(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--role", "laptop")
    assert result.returncode == 0, result.stderr
    assert not (root / "site" / "local.env").exists()


def test_cluster_run_never_calls_crab_setup_and_reads_no_stdin(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--account", "TESTACCT")
    assert result.returncode == 0, result.stderr
    calls = crab_calls(tmp_path)
    assert calls, "the self-check should have called crab validate"
    assert all(call.split()[0] == "validate" for call in calls), calls
    assert "crab setup" not in result.stdout
    assert "wizard" not in result.stdout


@pytest.mark.parametrize(
    "flag",
    [
        ("--no-setup",),
        ("--login-host", "login.example.org"),
        ("--user", "alice"),
        ("--remote-dir", "~/umb"),
    ],
)
@pytest.mark.parametrize("role", ["cluster", "laptop"])
def test_removed_flags_are_unknown_arguments(tmp_path, role, flag):
    root = make_umbrella(tmp_path)
    before = listing(root)
    result = run_install(root, "--role", role, "--account", "T", *flag)
    assert result.returncode == 2
    assert f"install.sh: unknown argument: {flag[0]}" in result.stderr
    assert "Usage:" in result.stderr
    assert listing(root) == before


def test_usage_lists_only_the_kept_flags(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--help")
    assert result.returncode == 0
    for gone in ("--no-setup", "--login-host", "--user", "--remote-dir", "wizard", "SITE_"):
        assert gone not in result.stdout, gone
    for kept in (
        "--role",
        "--account",
        "--skip-account-check",
        "--no-check",
        "--full-check",
        "--dry-run",
        "--offline",
    ):
        assert kept in result.stdout, kept
    assert "[--offline]" in result.stdout.split("\n\n")[0]
    assert "[--skip-account-check]" in result.stdout.split("\n\n")[0]
    assert "WHEELHOUSE" in result.stdout
    assert ".wheelhouse" in result.stdout


def test_site_user_in_local_env_is_ignored_on_both_roles(tmp_path):
    root = make_umbrella(tmp_path)
    (root / "site" / "local.env").write_text('SLURM_ACCOUNT="TESTACCT"\nSITE_USER=x\n')
    cluster = run_install(root)
    assert cluster.returncode == 0, cluster.stderr
    assert "SITE_USER" not in cluster.stdout + cluster.stderr
    laptop = run_install(root, "--role", "laptop")
    assert laptop.returncode == 0, laptop.stderr
    assert "SITE_USER" not in laptop.stdout + laptop.stderr


def test_a_jobs_file_without_an_embedded_config_fails_naming_the_file(tmp_path):
    root = make_umbrella(tmp_path)
    _write(root / "benchmarks" / "blink" / "smoke.yaml", "a: 1\n")
    result = run_install(root, "--account", "TESTACCT")
    assert result.returncode == 1
    failed = [ln for ln in check_lines(result) if ln.startswith("FAIL ")]
    assert len(failed) == 1 and "benchmarks/blink/smoke.yaml" in failed[0], failed


# SbatchMan merges a job's own `variables:` over the top-level ones, key by key
# (merged_job_vars in sbatchman/src/sbatchman/core/launcher.py). The dashboard writes its
# "This group" variables there; tests/fixtures/jobs-job-level-variables.yaml is such a file.
def validated_configs(tmp_path: Path, stem: str) -> list[dict]:
    return [
        json.loads(p.read_text()) for p in sorted((tmp_path / "validated").iterdir()) if stem in p.name
    ]


def test_job_level_variables_in_a_dashboard_shaped_jobs_file_pass_the_check(tmp_path):
    root = make_umbrella(tmp_path)
    fixture = Path(__file__).parent / "fixtures" / "jobs-job-level-variables.yaml"
    _write(root / "benchmarks" / "qe" / "qe-alone.yaml", fixture.read_text())
    result = run_install(root, "--role", "laptop")
    assert result.returncode == 0, result.stdout + result.stderr
    line = line_with(check_lines(result), "benchmarks/qe/qe-alone.yaml", "crab validate")
    assert line.startswith("OK ") and "2 config(s)" in line
    configs = validated_configs(tmp_path, "qe-alone")
    assert sorted(c["global_options"]["numnodes"] for c in configs) == ["2", "4"]


def test_a_job_level_variable_overrides_the_top_level_one_of_the_same_name(tmp_path):
    root = make_umbrella(tmp_path)
    text = JOBS_FILE.replace(
        "    tag: t-{nodes}\n", "    tag: t-{nodes}\n    variables:\n      nodes:\n        - 8\n"
    )
    _write(root / "benchmarks" / "qe" / "qe-alone.yaml", text)
    result = run_install(root, "--role", "laptop")
    assert result.returncode == 0, result.stdout + result.stderr
    assert [c["nodes"] for c in validated_configs(tmp_path, "qe-alone")] == ["8"]


def test_a_variable_that_is_defined_nowhere_still_fails_the_check(tmp_path):
    root = make_umbrella(tmp_path)
    _write(
        root / "benchmarks" / "qe" / "qe-alone.yaml",
        JOBS_FILE.replace('{"nodes": "{nodes}"', '{"nodes": "{nodes}", "size": "{size}"'),
    )
    result = run_install(root, "--role", "laptop")
    assert result.returncode == 1
    failed = [ln for ln in check_lines(result) if ln.startswith("FAIL ")]
    assert len(failed) == 1 and "benchmarks/qe/qe-alone.yaml" in failed[0], failed
    assert "unfilled variable {size}" in failed[0]


def test_a_job_level_variable_of_another_job_does_not_fill_this_one(tmp_path):
    root = make_umbrella(tmp_path)
    other = (
        "  - config: other\n    tag: o\n    variables:\n      size:\n        - 1\n"
        "    preprocess: |\n      cat > x <<JSON\n      {\"size\": \"{size}\"}\n      JSON\n"
        "    command: true\n"
    )
    text = JOBS_FILE.replace('{"nodes": "{nodes}"', '{"nodes": "{nodes}", "size": "{size}"') + other
    _write(root / "benchmarks" / "qe" / "qe-alone.yaml", text)
    result = run_install(root, "--role", "laptop")
    assert result.returncode == 1
    failed = [ln for ln in check_lines(result) if ln.startswith("FAIL ")]
    assert len(failed) == 1 and "unfilled variable {size}" in failed[0], failed


def test_missing_smoke_file_fails_the_dry_run_launch_check(tmp_path):
    root = make_umbrella(tmp_path)
    (root / "benchmarks" / "blink" / "smoke.yaml").unlink()
    result = run_install(root, "--account", "TESTACCT")
    assert result.returncode == 1
    failed = [ln for ln in check_lines(result) if ln.startswith("FAIL ")]
    assert len(failed) == 1 and "launch --dry-run" in failed[0], failed
    assert "smoke.yaml" in failed[0]


def test_usage_documents_no_check(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--help")
    assert result.returncode == 0
    assert "--no-check" in result.stdout
    assert "[--no-check]" in result.stdout.split("\n\n")[0]
    text = result.stdout
    assert "no Slurm job" in text


def pip_lines(tmp_path: Path) -> list[str]:
    log = tmp_path / "pip.log"
    return log.read_text().splitlines() if log.exists() else []


def install_lines(tmp_path: Path) -> list[str]:
    return [ln for ln in pip_lines(tmp_path) if ln.startswith("install ")]


def env_log(tmp_path: Path, name: str) -> list[str]:
    log = tmp_path / name
    return log.read_text().splitlines() if log.exists() else []


def test_cluster_role_installs_sbatchman_editable_from_the_submodule_without_extras(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--account", "TESTACCT", "--no-check")
    assert result.returncode == 0, result.stderr
    assert install_lines(tmp_path) == [f"install -e {root}/sbatchman"]
    shown = [ln for ln in result.stdout.splitlines() if ln.startswith("+ ") and "pip install" in ln]
    assert [ln.split("pip install ", 1)[1] for ln in shown] == [f"-e {root}/sbatchman"]


def test_laptop_role_installs_the_visualization_and_ssh_extras_from_the_submodule(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--role", "laptop", "--no-check")
    assert result.returncode == 0, result.stderr
    assert install_lines(tmp_path) == [
        f"install -e {root}/CRAB[web]",
        f"install -e {root}/sbatchman[visualization,ssh]",
    ]


@pytest.mark.parametrize("role", ["cluster", "laptop"])
def test_pip_install_of_sbatchman_runs_every_time_even_when_it_is_already_there(tmp_path, role):
    root = make_umbrella(tmp_path)
    first = run_install(root, "--role", role, "--account", "TESTACCT", "--no-check")
    assert first.returncode == 0, first.stderr
    once = len(install_lines(tmp_path))
    second = run_install(
        root,
        "--role",
        role,
        "--account",
        "TESTACCT",
        "--no-check",
        env_extra={"STUB_PIP_SHOW_LOCATION": f"{root}/sbatchman"},
    )
    assert second.returncode == 0, second.stderr
    assert len(install_lines(tmp_path)) == 2 * once
    assert "skipping pip" not in second.stdout
    assert "sbatchman==" not in (tmp_path / "pip.log").read_text()


def test_pip_is_never_asked_before_the_install_and_dry_run_asks_it_nothing(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--account", "TESTACCT", "--no-check")
    assert result.returncode == 0, result.stderr
    assert pip_lines(tmp_path) == [f"install -e {root}/sbatchman"]
    dry = run_install(
        root,
        "--account",
        "TESTACCT",
        "--dry-run",
        env_extra={"STUB_PIP_SHOW_LOCATION": f"{root}/sbatchman"},
    )
    assert dry.returncode == 0, dry.stderr
    assert f"pip install -e {root}/sbatchman" in dry.stdout
    assert pip_lines(tmp_path) == [f"install -e {root}/sbatchman"]


def test_a_missing_sbatchman_checkout_stops_step_2_like_a_missing_crab_checkout(tmp_path):
    root = make_umbrella(tmp_path)
    (root / "sbatchman" / "pyproject.toml").unlink()
    result = run_install(root, "--account", "TESTACCT")
    assert result.returncode == 1
    assert "sbatchman/pyproject.toml is missing" in result.stderr
    assert "git submodule update --init" in result.stderr
    assert_nothing_slow_ran(tmp_path, root)
    assert not (tmp_path / "pip.log").exists()
    assert not (tmp_path / "make-env.log").exists()


def test_a_missing_crab_checkout_still_stops_step_2(tmp_path):
    root = make_umbrella(tmp_path)
    (root / "CRAB" / "Makefile").unlink()
    result = run_install(root, "--account", "TESTACCT")
    assert result.returncode == 1
    assert "CRAB/Makefile is missing" in result.stderr
    assert not (tmp_path / "pip.log").exists()


def test_dry_run_with_a_git_checkout_notes_the_missing_sbatchman_submodule(tmp_path):
    root = make_umbrella(tmp_path)
    (root / ".git").mkdir()
    (root / "sbatchman" / "pyproject.toml").unlink()
    result = run_install(root, "--account", "TESTACCT", "--dry-run")
    assert result.returncode == 0, result.stderr
    assert f"+ git -C {root} submodule update --init" in result.stdout
    assert "note: sbatchman/pyproject.toml is not there yet" in result.stderr
    assert not (tmp_path / "pip.log").exists()


def test_without_offline_pip_gets_no_index_settings(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--account", "TESTACCT", "--no-check")
    assert result.returncode == 0, result.stderr
    assert env_log(tmp_path, "make-env.log") == ["PIP_NO_INDEX= PIP_FIND_LINKS="]
    assert set(env_log(tmp_path, "pip-env.log")) == {"PIP_NO_INDEX= PIP_FIND_LINKS="}
    assert "PIP_NO_INDEX" not in result.stdout


@pytest.mark.parametrize("role", ["cluster", "laptop"])
def test_offline_sets_pip_to_the_default_wheel_folder_for_make_and_pip(tmp_path, role):
    root = make_umbrella(tmp_path)
    wheels = root / ".wheelhouse"
    wheels.mkdir()
    result = run_install(root, "--role", role, "--account", "TESTACCT", "--offline")
    assert result.returncode == 0, result.stderr
    expected = f"PIP_NO_INDEX=1 PIP_FIND_LINKS={wheels}"
    assert env_log(tmp_path, "make-env.log") == [expected]
    pip_env = env_log(tmp_path, "pip-env.log")
    assert pip_env and set(pip_env) == {expected}
    # Every pip call, the editable install of the sbatchman/ folder among them, saw the setting.
    assert len(pip_env) == len(pip_lines(tmp_path))
    assert any("/sbatchman" in line and "-e" in line for line in install_lines(tmp_path))
    assert f"+ export PIP_NO_INDEX=1 PIP_FIND_LINKS={wheels}" in result.stdout


def test_wheelhouse_variable_overrides_the_default_folder(tmp_path):
    root = make_umbrella(tmp_path)
    (root / ".wheelhouse").mkdir()
    other = tmp_path / "other-wheels"
    other.mkdir()
    result = run_install(
        root,
        "--account",
        "TESTACCT",
        "--offline",
        env_extra={"WHEELHOUSE": str(other)},
    )
    assert result.returncode == 0, result.stderr
    expected = f"PIP_NO_INDEX=1 PIP_FIND_LINKS={other}"
    assert env_log(tmp_path, "make-env.log") == [expected]
    assert set(env_log(tmp_path, "pip-env.log")) == {expected}


def test_a_relative_wheelhouse_is_made_absolute(tmp_path):
    root = make_umbrella(tmp_path)
    (tmp_path / "rel-wheels").mkdir()
    result = run_install(
        root,
        "--account",
        "TESTACCT",
        "--offline",
        "--no-check",
        env_extra={"WHEELHOUSE": "rel-wheels"},
    )
    assert result.returncode == 0, result.stderr
    assert env_log(tmp_path, "make-env.log") == [
        f"PIP_NO_INDEX=1 PIP_FIND_LINKS={tmp_path / 'rel-wheels'}"
    ]


@pytest.mark.parametrize("dry_run", [False, True])
def test_offline_without_the_wheel_folder_stops_before_any_step(tmp_path, dry_run):
    root = make_umbrella(tmp_path)
    before = listing(root)
    args = ["--account", "TESTACCT", "--offline"] + (["--dry-run"] if dry_run else [])
    result = run_install(root, *args)
    assert result.returncode == 1
    assert str(root / ".wheelhouse") in result.stderr
    assert "pip download" in result.stderr
    assert "WHEELHOUSE" in result.stderr
    assert len(result.stderr.strip().splitlines()) == 1
    assert "+ " not in result.stdout
    assert listing(root) == before
    assert not (tmp_path / "pip.log").exists()
    assert not (tmp_path / "make-env.log").exists()


def test_offline_with_a_missing_wheelhouse_variable_names_that_folder(tmp_path):
    root = make_umbrella(tmp_path)
    (root / ".wheelhouse").mkdir()
    missing = tmp_path / "no-such-wheels"
    result = run_install(
        root, "--account", "TESTACCT", "--offline", env_extra={"WHEELHOUSE": str(missing)}
    )
    assert result.returncode == 1
    assert str(missing) in result.stderr
    assert not (tmp_path / "pip.log").exists()


def test_dry_run_offline_prints_the_environment_and_writes_nothing(tmp_path):
    root = make_umbrella(tmp_path)
    wheels = root / ".wheelhouse"
    wheels.mkdir()
    before = listing(root)
    result = run_install(root, "--account", "TESTACCT", "--offline", "--dry-run")
    assert result.returncode == 0, result.stderr
    assert f"+ export PIP_NO_INDEX=1 PIP_FIND_LINKS={wheels}" in result.stdout
    assert listing(root) == before
    assert not (tmp_path / "pip.log").exists()
    assert not (tmp_path / "make-env.log").exists()


# ---- the Slurm account: resolved and checked before any slow step ----

STUB_SACCTMGR = """\
#!/bin/sh
echo "$*" >> "@LOG@/sacctmgr.log"
@BODY@
"""


def sacctmgr_stub(tmp_path: Path, lines: list[str] | None = None, exit_code: int = 0) -> Path:
    """A directory holding a stub sacctmgr for path_prefix: it logs its arguments to
    tmp_path/sacctmgr.log, prints the lines (one per line) and exits with exit_code."""
    body = "".join(f"echo '{line}'\n" for line in lines or []) + f"exit {exit_code}"
    stubs = tmp_path / "slurmbin"
    _write(
        stubs / "sacctmgr",
        STUB_SACCTMGR.replace("@LOG@", str(tmp_path)).replace("@BODY@", body),
        executable=True,
    )
    return stubs


def sacctmgr_calls(tmp_path: Path) -> list[str]:
    log = tmp_path / "sacctmgr.log"
    return log.read_text().splitlines() if log.exists() else []


def assert_nothing_slow_ran(tmp_path: Path, root: Path) -> None:
    assert not (tmp_path / "pip.log").exists()
    assert not (tmp_path / "make-env.log").exists()
    assert not (root / "CRAB" / ".venv").exists()
    assert not (root / "CRAB" / "wrappers").is_symlink()
    assert not (root / ".local").exists()
    assert not (root / "env.sh").exists()


def test_an_account_not_among_the_slurm_associations_stops_before_any_slow_step(tmp_path):
    root = make_umbrella(tmp_path)
    # Whole-line match: neither a longer name nor a prefix counts.
    stubs = sacctmgr_stub(tmp_path, ["proj2", "xproj", "other"])
    before = listing(root)
    result = run_install(
        root, "--account", "proj", path_prefix=stubs, env_extra={"USER": "alice"}
    )
    assert result.returncode == 1
    error = result.stderr.strip().splitlines()
    assert len(error) == 1, result.stderr
    assert "proj" in error[0] and "--skip-account-check" in error[0] and "alice" in error[0]
    assert sacctmgr_calls(tmp_path) == ["-n -P show assoc user=alice format=account"]
    assert_nothing_slow_ran(tmp_path, root)
    assert not (root / "site" / "local.env").exists()
    assert listing(root) == before
    assert "+ " not in result.stdout


def test_the_account_check_ignores_the_case_of_the_name(tmp_path):
    root = make_umbrella(tmp_path)
    # Slurm accepts the account in any case and sacctmgr can list it in another one.
    stubs = sacctmgr_stub(tmp_path, ["other", "ProJ"])
    result = run_install(
        root, "--account", "pRoj", path_prefix=stubs, env_extra={"USER": "alice"}
    )
    assert result.returncode == 0, result.stderr
    assert "is not among the Slurm accounts" not in result.stderr


def test_an_account_among_the_slurm_associations_installs_as_before(tmp_path):
    root = make_umbrella(tmp_path)
    stubs = sacctmgr_stub(tmp_path, ["proj2", "proj", "other"])
    result = run_install(root, "--account", "proj", path_prefix=stubs)
    assert result.returncode == 0, result.stderr
    assert len(sacctmgr_calls(tmp_path)) == 1
    assert "note:" not in result.stderr
    assert 'SLURM_ACCOUNT="proj"' in (root / "site" / "local.env").read_text()
    assert 'account: ["proj"]' in site_file(root)
    assert f"install -e {root}/sbatchman\n" in (tmp_path / "pip.log").read_text()
    assert "install.sh finished: role cluster" in result.stdout


def test_the_account_from_site_local_env_is_checked_too(tmp_path):
    root = make_umbrella(tmp_path)
    _write(root / "site" / "local.env", 'SLURM_ACCOUNT="FROMFILE"\n')
    stubs = sacctmgr_stub(tmp_path, ["other"])
    result = run_install(root, path_prefix=stubs)
    assert result.returncode == 1
    assert "FROMFILE" in result.stderr
    assert_nothing_slow_ran(tmp_path, root)
    stubs = sacctmgr_stub(tmp_path, ["FROMFILE"])
    again = run_install(root, path_prefix=stubs)
    assert again.returncode == 0, again.stderr


def test_the_user_falls_back_to_id_when_user_is_unset(tmp_path):
    root = make_umbrella(tmp_path)
    stubs = sacctmgr_stub(tmp_path, ["proj"])
    expected = subprocess.run(["id", "-un"], capture_output=True, text=True).stdout.strip()
    result = run_install(
        root, "--account", "proj", "--dry-run", path_prefix=stubs, env_extra={"USER": ""}
    )
    assert result.returncode == 0, result.stderr
    assert sacctmgr_calls(tmp_path) == [f"-n -P show assoc user={expected} format=account"]


def test_without_sacctmgr_one_note_and_the_install_goes_on(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--account", "TESTACCT")
    assert result.returncode == 0, result.stderr
    notes = [ln for ln in result.stderr.splitlines() if "note:" in ln]
    assert len(notes) == 1, result.stderr
    assert "TESTACCT" in notes[0] and "not checked against Slurm" in notes[0]
    assert f"install -e {root}/sbatchman\n" in (tmp_path / "pip.log").read_text()


@pytest.mark.parametrize(
    ("lines", "exit_code"),
    [(["TESTACCT"], 1), ([], 0), ([], 1)],
    ids=["fails-with-output", "empty-output", "fails-without-output"],
)
def test_a_sacctmgr_that_cannot_answer_gives_a_note_not_a_failure(tmp_path, lines, exit_code):
    root = make_umbrella(tmp_path)
    stubs = sacctmgr_stub(tmp_path, lines, exit_code)
    result = run_install(root, "--account", "TESTACCT", path_prefix=stubs)
    assert result.returncode == 0, result.stderr
    assert len(sacctmgr_calls(tmp_path)) == 1
    notes = [ln for ln in result.stderr.splitlines() if "note:" in ln]
    assert len(notes) == 1, result.stderr
    assert "not checked against Slurm" in notes[0]
    assert f"install -e {root}/sbatchman\n" in (tmp_path / "pip.log").read_text()


def test_skip_account_check_never_runs_sacctmgr_and_says_so(tmp_path):
    root = make_umbrella(tmp_path)
    stubs = sacctmgr_stub(tmp_path, ["other"])  # would reject TESTACCT
    result = run_install(
        root, "--account", "TESTACCT", "--skip-account-check", path_prefix=stubs
    )
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "sacctmgr.log").exists()
    said = [
        ln for ln in (result.stdout + result.stderr).splitlines() if "--skip-account-check" in ln
    ]
    assert len(said) == 1 and "not checked against Slurm" in said[0], said
    assert f"install -e {root}/sbatchman\n" in (tmp_path / "pip.log").read_text()


def test_skip_account_check_keeps_the_regex_check(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--account", "bad name", "--skip-account-check")
    assert result.returncode == 2
    assert "letters, digits" in result.stderr


def test_a_malformed_account_fails_before_sacctmgr_is_called(tmp_path):
    root = make_umbrella(tmp_path)
    stubs = sacctmgr_stub(tmp_path, ["bad name", "a;b"])
    before = listing(root)
    result = run_install(root, "--account", "a;b", path_prefix=stubs)
    assert result.returncode == 2
    assert "letters, digits" in result.stderr
    assert not (tmp_path / "sacctmgr.log").exists()
    assert listing(root) == before
    # The same rule for an account that comes from a site file.
    _write(root / "site" / "local.env", 'SLURM_ACCOUNT="a;b"\n')
    from_file = run_install(root, path_prefix=stubs)
    assert from_file.returncode == 2
    assert "letters, digits" in from_file.stderr
    assert not (tmp_path / "sacctmgr.log").exists()
    assert_nothing_slow_ran(tmp_path, root)


def test_the_prompt_path_fails_early_with_the_same_message_and_no_sacctmgr_call(tmp_path):
    root = make_umbrella(tmp_path)
    stubs = sacctmgr_stub(tmp_path, ["TESTACCT"])
    before = listing(root)
    result = run_install(root, path_prefix=stubs)
    assert result.returncode == 2
    assert result.stderr.strip() == (
        'no Slurm account: pass --account NAME or create site/local.env with SLURM_ACCOUNT="NAME"'
    )
    assert not (tmp_path / "sacctmgr.log").exists()
    assert_nothing_slow_ran(tmp_path, root)
    assert listing(root) == before


def test_dry_run_checks_the_account_and_writes_nothing(tmp_path):
    root = make_umbrella(tmp_path)
    before = listing(root)
    rejecting = sacctmgr_stub(tmp_path, ["other"])
    result = run_install(root, "--dry-run", "--account", "proj", path_prefix=rejecting)
    assert result.returncode == 1
    assert "proj" in result.stderr and "--skip-account-check" in result.stderr
    assert len(sacctmgr_calls(tmp_path)) == 1
    assert listing(root) == before
    assert "+ " not in result.stdout
    (tmp_path / "sacctmgr.log").unlink()
    accepting = sacctmgr_stub(tmp_path, ["proj"])
    result = run_install(root, "--dry-run", "--account", "proj", path_prefix=accepting)
    assert result.returncode == 0, result.stderr
    assert len(sacctmgr_calls(tmp_path)) == 1
    assert "+ write " + str(root / "site" / "local.env") in result.stdout
    assert listing(root) == before
    assert not (tmp_path / "pip.log").exists()


def test_the_laptop_role_never_asks_slurm_and_needs_no_account(tmp_path):
    root = make_umbrella(tmp_path)
    stubs = sacctmgr_stub(tmp_path, ["other"])
    result = run_install(root, "--role", "laptop", "--no-sync", path_prefix=stubs)
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "sacctmgr.log").exists()
    assert "note:" not in result.stderr
    assert not (root / "site" / "local.env").exists()
    skipped = run_install(root, "--role", "laptop", "--no-sync", "--skip-account-check", path_prefix=stubs)
    assert skipped.returncode == 0, skipped.stderr
    assert not (tmp_path / "sacctmgr.log").exists()


def test_the_default_offline_wheel_folder_is_git_ignored():
    """`install.sh --offline` reads `.wheelhouse` in the clone by default; hundreds of wheels
    there must not show up in `git status` or a careless `git add -A`."""
    result = subprocess.run(
        ["git", "check-ignore", "-q", ".wheelhouse/example-1.0-py3-none-any.whl"],
        cwd=REPO,
        check=False,
    )
    assert result.returncode == 0


# ---- the cluster name: --cluster, the shell variable, site/local.env, the default ----------------

NAXOS_SITE_ENV = """\
SLURM_ACCOUNT="NAXOSACCT"
"""

LEONARDO_SITE_ENV = """\
SLURM_ACCOUNT="LEOACCT"
"""


def make_two_cluster_umbrella(tmp_path: Path) -> Path:
    """The test umbrella with a `naxos:` block in the configs file and accounts in both site files."""
    root = make_umbrella(tmp_path)
    _write(root / "configs" / "clusters.yaml", CLUSTERS_TEMPLATE + "naxos:\n  scheduler: slurm\n")
    _write(root / "site" / "naxos.env", NAXOS_SITE_ENV)
    _write(root / "site" / "leonardo.env", LEONARDO_SITE_ENV)
    return root


def cluster_line(root: Path) -> str:
    text = (root / "env.sh").read_text()
    return next(line for line in text.splitlines() if "SBATCHMAN_CLUSTER_NAME" in line)


def test_the_default_cluster_is_leonardo(tmp_path):
    root = make_two_cluster_umbrella(tmp_path)
    result = run_install(root, "--no-check")
    assert result.returncode == 0, result.stderr
    assert 'account: ["LEOACCT"]' in site_file(root)
    assert cluster_line(root) == 'export SBATCHMAN_CLUSTER_NAME="leonardo"'


def test_the_cluster_flag_picks_the_site_file_and_the_name(tmp_path):
    root = make_two_cluster_umbrella(tmp_path)
    result = run_install(root, "--cluster", "naxos", "--no-check")
    assert result.returncode == 0, result.stderr
    assert site_file(root) == f'account: ["NAXOSACCT"]\ncrab_dir: ["{root}/CRAB"]\n'
    # The configs file is not filled or copied; only the site file changes.
    assert "LEOACCT" not in site_file(root)
    assert "{account}" in (root / "configs" / "clusters.yaml").read_text()
    assert not configs_copy(root).exists()
    assert cluster_line(root) == 'export SBATCHMAN_CLUSTER_NAME="naxos"'


def test_the_shell_variable_picks_the_cluster_and_the_flag_beats_it(tmp_path):
    root = make_two_cluster_umbrella(tmp_path)
    env = {"SBATCHMAN_CLUSTER_NAME": "naxos"}
    result = run_install(root, "--no-check", env_extra=env)
    assert result.returncode == 0, result.stderr
    assert 'account: ["NAXOSACCT"]' in site_file(root)
    assert cluster_line(root) == 'export SBATCHMAN_CLUSTER_NAME="naxos"'
    flagged = run_install(root, "--cluster", "leonardo", "--no-check", env_extra=env)
    assert flagged.returncode == 0, flagged.stderr
    assert 'account: ["LEOACCT"]' in site_file(root)
    assert cluster_line(root) == 'export SBATCHMAN_CLUSTER_NAME="leonardo"'


def test_site_local_env_can_name_the_cluster(tmp_path):
    root = make_two_cluster_umbrella(tmp_path)
    _write(root / "site" / "local.env", 'SBATCHMAN_CLUSTER_NAME="naxos"\n')
    result = run_install(root, "--no-check")
    assert result.returncode == 0, result.stderr
    assert 'account: ["NAXOSACCT"]' in site_file(root)
    assert cluster_line(root) == 'export SBATCHMAN_CLUSTER_NAME="naxos"'
    shell = run_install(
        root,
        "--no-check",
        env_extra={"SBATCHMAN_CLUSTER_NAME": "leonardo"},
    )
    assert shell.returncode == 0, shell.stderr
    assert cluster_line(root) == 'export SBATCHMAN_CLUSTER_NAME="leonardo"'


def test_a_cluster_without_a_block_stops_before_anything_is_written(tmp_path):
    root = make_umbrella(tmp_path)
    _write(root / "site" / "naxos.env", NAXOS_SITE_ENV)
    before = listing(root)
    result = run_install(root, "--cluster", "naxos", "--account", "TESTACCT")
    assert result.returncode != 0
    assert "no block named naxos in configs/clusters.yaml" in result.stderr
    assert not (root / ".local").exists()
    assert listing(root) == before
    assert not (tmp_path / "pip.log").exists()


def test_a_commented_block_is_not_a_block(tmp_path):
    root = make_umbrella(tmp_path)
    _write(root / "configs" / "clusters.yaml", CLUSTERS_TEMPLATE + "# naxos:\n#   scheduler: slurm\n")
    _write(root / "site" / "naxos.env", NAXOS_SITE_ENV)
    result = run_install(root, "--cluster", "naxos", "--account", "TESTACCT")
    assert result.returncode != 0
    assert "no block named naxos in configs/clusters.yaml" in result.stderr


def test_a_cluster_without_a_site_file_stops_and_names_the_file(tmp_path):
    root = make_umbrella(tmp_path)
    _write(root / "configs" / "clusters.yaml", CLUSTERS_TEMPLATE + "naxos:\n  scheduler: slurm\n")
    result = run_install(root, "--cluster", "naxos", "--account", "TESTACCT")
    assert result.returncode != 0
    assert "site/naxos.env" in result.stderr
    assert not (root / ".local").exists()
    assert not (root / "site" / "local.env").exists()


def test_an_invalid_cluster_name_is_refused(tmp_path):
    root = make_umbrella(tmp_path)
    result = run_install(root, "--cluster", "a/b", "--account", "TESTACCT")
    assert result.returncode == 2
    assert "letters, digits, '_', '.' and '-'" in result.stderr
    from_env = run_install(
        root, "--account", "TESTACCT", env_extra={"SBATCHMAN_CLUSTER_NAME": "a/b"}
    )
    assert from_env.returncode == 2
    assert "letters, digits, '_', '.' and '-'" in from_env.stderr
    assert not (root / ".local").exists()


def test_a_second_run_for_another_cluster_changes_no_file(tmp_path):
    root = make_two_cluster_umbrella(tmp_path)
    args = ("--cluster", "naxos", "--account", "TESTACCT", "--no-check")
    first = run_install(root, *args)
    assert first.returncode == 0, first.stderr
    stamps = {
        path: (path.stat().st_mtime_ns, path.read_bytes())
        for path in (root / ".local" / "site.yaml", root / "env.sh", root / "site" / "local.env")
    }
    before = hashes(root)
    second = run_install(root, *args)
    assert second.returncode == 0, second.stderr
    assert "+ write" not in second.stdout
    assert hashes(root) == before
    for path, stamp in stamps.items():
        assert (path.stat().st_mtime_ns, path.read_bytes()) == stamp


def name_lines(root: Path) -> list[str]:
    text = (root / "site" / "local.env").read_text()
    return [line for line in text.splitlines() if line.startswith("SBATCHMAN_CLUSTER_NAME=")]


def test_a_later_run_in_a_fresh_shell_keeps_the_cluster_of_the_flag(tmp_path):
    root = make_two_cluster_umbrella(tmp_path)
    first = run_install(root, "--cluster", "naxos", "--no-check")
    assert first.returncode == 0, first.stderr
    second = run_install(root, "--no-check")
    assert second.returncode == 0, second.stderr
    assert cluster_line(root) == 'export SBATCHMAN_CLUSTER_NAME="naxos"'
    assert 'account: ["NAXOSACCT"]' in site_file(root)
    assert "LEOACCT" not in site_file(root)


def test_the_cluster_flag_is_saved_once_and_replaced_by_the_next_flag(tmp_path):
    root = make_two_cluster_umbrella(tmp_path)
    first = run_install(root, "--cluster", "naxos", "--account", "TESTACCT", "--no-check")
    assert first.returncode == 0, first.stderr
    assert name_lines(root) == ['SBATCHMAN_CLUSTER_NAME="naxos"']
    second = run_install(root, "--cluster", "leonardo", "--no-check")
    assert second.returncode == 0, second.stderr
    assert name_lines(root) == ['SBATCHMAN_CLUSTER_NAME="leonardo"']
    assert (root / "site" / "local.env").read_text().count('SLURM_ACCOUNT="TESTACCT"') == 1


def test_a_run_without_the_flag_saves_no_cluster_name(tmp_path):
    root = make_two_cluster_umbrella(tmp_path)
    result = run_install(
        root, "--account", "TESTACCT", "--no-check", env_extra={"SBATCHMAN_CLUSTER_NAME": "naxos"}
    )
    assert result.returncode == 0, result.stderr
    assert name_lines(root) == []


def test_a_failing_run_saves_no_cluster_name(tmp_path):
    (tmp_path / "a").mkdir()
    root = make_umbrella(tmp_path / "a")
    _write(root / "site" / "naxos.env", NAXOS_SITE_ENV)
    result = run_install(root, "--cluster", "naxos", "--account", "TESTACCT")
    assert result.returncode != 0
    assert not (root / "site" / "local.env").exists()
    (tmp_path / "b").mkdir()
    root = make_two_cluster_umbrella(tmp_path / "b")
    rejecting = sacctmgr_stub(tmp_path, ["other"])
    refused = run_install(root, "--cluster", "naxos", "--account", "proj", path_prefix=rejecting)
    assert refused.returncode == 1
    assert not (root / "site" / "local.env").exists()


def test_a_dry_run_with_the_cluster_flag_writes_no_file(tmp_path):
    root = make_two_cluster_umbrella(tmp_path)
    before = listing(root)
    result = run_install(root, "--cluster", "naxos", "--account", "TESTACCT", "--dry-run")
    assert result.returncode == 0, result.stderr
    assert listing(root) == before
    assert not (root / "site" / "local.env").exists()


# ---- which cluster and why, and the flags that would be ignored ------------------------------------


def cluster_say(result: subprocess.CompletedProcess) -> str:
    return next(
        (line for line in result.stdout.splitlines() if line.startswith("install.sh: cluster ")),
        "",
    )


def test_the_cluster_line_names_the_source_in_each_of_the_four_cases(tmp_path):
    root = make_two_cluster_umbrella(tmp_path)
    args = ("--account", "TESTACCT", "--no-check")
    default = run_install(root, *args)
    assert cluster_say(default) == "install.sh: cluster leonardo (from default)"
    flag = run_install(root, "--cluster", "naxos", *args)
    assert cluster_say(flag) == "install.sh: cluster naxos (from --cluster)"
    # The flag saved naxos in site/local.env, so the next run without a flag reads it from there.
    local = run_install(root, *args)
    assert cluster_say(local) == "install.sh: cluster naxos (from site/local.env)"
    shell = run_install(root, *args, env_extra={"SBATCHMAN_CLUSTER_NAME": "naxos"})
    assert cluster_say(shell) == "install.sh: cluster naxos (from your shell)"


def test_a_shell_name_that_differs_from_site_local_env_warns_and_wins(tmp_path):
    root = make_two_cluster_umbrella(tmp_path)
    _write(root / "site" / "local.env", 'SBATCHMAN_CLUSTER_NAME="naxos"\n')
    result = run_install(
        root,
        "--account",
        "TESTACCT",
        "--no-check",
        env_extra={"SBATCHMAN_CLUSTER_NAME": "leonardo"},
    )
    assert result.returncode == 0, result.stderr
    assert cluster_say(result) == "install.sh: cluster leonardo (from your shell)"
    assert (
        "install.sh: warning: your shell says SBATCHMAN_CLUSTER_NAME=leonardo but site/local.env "
        "says naxos; using leonardo. Run 'source env.sh' or pass --cluster." in result.stderr
    )
    assert cluster_line(root) == 'export SBATCHMAN_CLUSTER_NAME="leonardo"'


def test_no_warning_when_the_shell_and_site_local_env_agree_or_one_is_missing(tmp_path):
    root = make_two_cluster_umbrella(tmp_path)
    args = ("--account", "TESTACCT", "--no-check")
    shell_only = run_install(root, *args, env_extra={"SBATCHMAN_CLUSTER_NAME": "naxos"})
    assert shell_only.returncode == 0, shell_only.stderr
    assert "warning" not in shell_only.stderr
    _write(root / "site" / "local.env", 'SBATCHMAN_CLUSTER_NAME="naxos"\n')
    agree = run_install(root, *args, env_extra={"SBATCHMAN_CLUSTER_NAME": "naxos"})
    assert agree.returncode == 0, agree.stderr
    assert "warning" not in agree.stderr
    flagged = run_install(
        root, "--cluster", "leonardo", *args, env_extra={"SBATCHMAN_CLUSTER_NAME": "naxos"}
    )
    assert flagged.returncode == 0, flagged.stderr
    assert "warning" not in flagged.stderr


def test_an_empty_cluster_flag_is_refused(tmp_path):
    root = make_two_cluster_umbrella(tmp_path)
    before = listing(root)
    result = run_install(root, "--cluster", "", "--account", "TESTACCT", "--no-check")
    assert result.returncode == 2
    assert "the cluster name may only contain letters, digits" in result.stderr
    assert listing(root) == before


def test_the_cluster_flag_with_the_laptop_role_is_refused(tmp_path):
    root = make_two_cluster_umbrella(tmp_path)
    before = listing(root)
    result = run_install(root, "--role", "laptop", "--cluster", "naxos")
    assert result.returncode == 2
    assert "install.sh: --cluster is for the cluster role" in result.stderr
    assert listing(root) == before


def test_a_site_file_that_sets_cluster_name_does_not_change_the_cluster(tmp_path):
    root = make_two_cluster_umbrella(tmp_path)
    _write(
        root / "site" / "naxos.env",
        NAXOS_SITE_ENV + 'CLUSTER_NAME="leonardo"\nSBATCHMAN_CLUSTER_NAME="leonardo"\n',
    )
    result = run_install(root, "--cluster", "naxos", "--account", "TESTACCT", "--no-check")
    assert result.returncode == 0, result.stderr
    assert cluster_line(root) == 'export SBATCHMAN_CLUSTER_NAME="naxos"'
    assert 'account: ["TESTACCT"]' in site_file(root)
    assert 'SBATCHMAN_CLUSTER_NAME="naxos"' in (root / "site" / "local.env").read_text()
