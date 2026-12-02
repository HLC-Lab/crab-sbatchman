#!/usr/bin/env bash
# Installs the umbrella on this machine. Safe to run again: a second run prints the same
# commands and changes no file. Every command is printed before it runs; --dry-run prints
# them and runs nothing.
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: ./install.sh [--role cluster|laptop] [--cluster NAME] [--account NAME]
                    [--skip-account-check] [--no-check] [--full-check] [--dry-run]
                    [--offline] [--sync-cluster NAME --sync-remote PATH [--sync-host HOST]
                    [--sync-user USER] [--sync-port N] [--replace-sync] | --no-sync] [-h|--help]

  --role ROLE      cluster (default): CRAB, SbatchMan and the site values the configs file
                   includes. laptop: CRAB with the web dashboard and SbatchMan with its plots
                   and its fetch and sync commands. SbatchMan comes from the sbatchman/ folder
                   of this repository (an editable install), never from the package index.
  --cluster NAME   the cluster this install is for (cluster role): it picks site/NAME.env, the
                   block NAME in configs/clusters.yaml and the SBATCHMAN_CLUSTER_NAME that
                   env.sh exports. Letters, digits, '_', '.' and '-'. The name is saved in
                   site/local.env, so later runs need no flag. Without the flag: the
                   SBATCHMAN_CLUSTER_NAME of your shell, then the one in site/local.env, then
                   leonardo.
  --account NAME   Slurm account to charge; saved in site/local.env (cluster role). It is
                   resolved and checked first: with sacctmgr on PATH, a name that is not one of
                   your Slurm accounts stops the run before anything is installed.
  --skip-account-check
                   do not look the account up with sacctmgr (the name is still checked for
                   allowed characters).
  --no-check       skip the self-check at the end. The check prints one OK or FAIL line per
                   item (tool versions, commands in the venv, wrappers, every jobs file
                   through 'crab validate' and, for the cluster role, a dry-run launch of
                   the smoke file), then a summary, and exits 1 if any item failed. It
                   submits no Slurm job.
  --full-check     in the self-check, run 'crab validate' on every variable combination of
                   each jobs file (default: the first and the last combination only).
  --dry-run        print every command and file write, run and write nothing.
  --offline        no network: every pip call (also inside 'make core') reads wheels only from
                   the folder $WHEELHOUSE (default: .wheelhouse in this folder). Stops with an
                   error if that folder is missing; fill it with 'pip download -d <folder> ...'.
                   The folder needs setuptools (the editable install of sbatchman/ builds with
                   it) and the packages SbatchMan depends on: pandas typer textual rich PyYAML
                   platformdirs paramiko tomli_w, and for the laptop role also pysqlite3
                   'matplotlib>=3.5' 'seaborn>=0.12' numpy.

  Laptop role only (they are refused with --role cluster): the sync block that lets
  'sbatchman sync' push the umbrella folder to the clone on the cluster. It goes into
  SbatchMan's remotes-config.toml (~/.config/sbatchman, or ~/Library/Application Support/sbatchman
  on macOS) after a backup of the old file; the file is restored if the result does not parse.
  --sync-cluster NAME   the cluster block (its name) to add the sync block to. It is created when
                        the file has none: then --sync-host and --sync-user are needed too.
  --sync-remote PATH    the umbrella folder on the cluster, for example '~/crab-sbatchman'. Keep the
                        quotes: without them your shell turns ~ into your home folder here. Needed
                        with --sync-cluster.
  --sync-host HOST      the login address, for a cluster block that does not exist yet.
  --sync-user USER      the user name there, for a cluster block that does not exist yet.
  --sync-port N         the ssh port (default 22), for a cluster block that does not exist yet.
  --replace-sync        with --sync-cluster: when the file already has an "umbrella" sync block for
                        that cluster that pushes another clone of the umbrella, replace it with one for
                        this clone. Only that block changes, in place, after a backup of the file next
                        to it (remotes-config.toml.bak-YYYYMMDD-HHMMSS). Without the flag such a block is
                        left as it is, with a warning that names both folders and the command that
                        replaces it; at a terminal the installer also asks "Replace it? [y/N]". A block
                        for this same folder is always left as it is.
  --no-sync             write no sync block (and do not ask).
  Without --sync-cluster and --no-sync, a laptop install asks first (Enter means yes) and then
  for the cluster name (default leonardo), its address, your user name, the ssh port and the
  folder on the cluster. It asks only when stdin and stderr are both a terminal: with a pipe
  (2>&1 | grep ...) or a script it prints a note and writes nothing.
  Without rsync on PATH no block is written (SbatchMan would copy with sftp, which ignores the
  excludes); the installer says so and goes on.
  With --dry-run the block is printed and nothing is written.
EOF
}

ROLE=cluster
CLUSTER_FLAG=""
CLUSTER_GIVEN=0
ACCOUNT_FLAG=""
SKIP_ACCOUNT_CHECK=0
NO_CHECK=0
FULL_CHECK=0
DRY_RUN=0
OFFLINE=0
# The sync block (laptop role). SYNC_FIRST_FLAG names the first sync flag seen, for the error message.
SYNC_CLUSTER=""
SYNC_CLUSTER_GIVEN=0
SYNC_HOST=""
SYNC_USER=""
SYNC_PORT=""
SYNC_REMOTE=""
REPLACE_SYNC=0
NO_SYNC=0
SYNC_FIRST_FLAG=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --role)
            [[ $# -ge 2 ]] || { usage >&2; exit 2; }
            ROLE="$2"
            shift 2
            ;;
        --cluster)
            [[ $# -ge 2 ]] || { usage >&2; exit 2; }
            CLUSTER_FLAG="$2"
            CLUSTER_GIVEN=1
            shift 2
            ;;
        --account)
            [[ $# -ge 2 ]] || { usage >&2; exit 2; }
            ACCOUNT_FLAG="$2"
            shift 2
            ;;
        --skip-account-check)
            SKIP_ACCOUNT_CHECK=1
            shift
            ;;
        --no-check)
            NO_CHECK=1
            shift
            ;;
        --full-check)
            FULL_CHECK=1
            shift
            ;;
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        --offline)
            OFFLINE=1
            shift
            ;;
        --sync-cluster | --sync-host | --sync-user | --sync-port | --sync-remote)
            [[ $# -ge 2 ]] || { usage >&2; exit 2; }
            [[ -n "$SYNC_FIRST_FLAG" ]] || SYNC_FIRST_FLAG="$1"
            case "$1" in
                --sync-cluster)
                    SYNC_CLUSTER="$2"
                    SYNC_CLUSTER_GIVEN=1
                    ;;
                --sync-host) SYNC_HOST="$2" ;;
                --sync-user) SYNC_USER="$2" ;;
                --sync-port) SYNC_PORT="$2" ;;
                --sync-remote) SYNC_REMOTE="$2" ;;
            esac
            shift 2
            ;;
        --replace-sync)
            [[ -n "$SYNC_FIRST_FLAG" ]] || SYNC_FIRST_FLAG="--replace-sync"
            REPLACE_SYNC=1
            shift
            ;;
        --no-sync)
            [[ -n "$SYNC_FIRST_FLAG" ]] || SYNC_FIRST_FLAG="--no-sync"
            NO_SYNC=1
            shift
            ;;
        -h | --help)
            usage
            exit 0
            ;;
        *)
            echo "install.sh: unknown argument: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

case "$ROLE" in
    cluster | laptop) ;;
    *)
        echo "install.sh: unknown role: $ROLE" >&2
        usage >&2
        exit 2
        ;;
esac

# A cluster name becomes a file name (site/NAME.env) and a YAML key: letters, digits, '_', '.', '-'.
check_cluster_name() {
    if [[ ! "$1" =~ ^[A-Za-z0-9_.-]+$ ]]; then
        echo "install.sh: the cluster name may only contain letters, digits, '_', '.' and '-'" >&2
        exit 2
    fi
}

# --cluster is never ignored: not for the laptop role, and not when its value is empty.
if [[ $CLUSTER_GIVEN -eq 1 ]]; then
    if [[ "$ROLE" != cluster ]]; then
        echo "install.sh: --cluster is for the cluster role" >&2
        exit 2
    fi
    check_cluster_name "$CLUSTER_FLAG"
fi

# valid_port VALUE: digits only, 1 to 65535. Leading zeros are decimal ("08" is 8): they are cut off
# before the one number comparison, so bash never reads the value as octal.
valid_port() {
    local p="$1"
    [[ "$p" =~ ^[0-9]+$ ]] || return 1
    p="${p#"${p%%[!0]*}"}"
    [[ -n "$p" && ${#p} -le 5 ]] || return 1
    [[ "$p" -le 65535 ]]
}

# The sync flags are for the laptop role and are never ignored: the cluster role refuses them, and
# a wrong combination stops here, before anything is installed.
if [[ -n "$SYNC_FIRST_FLAG" ]]; then
    if [[ "$ROLE" != laptop ]]; then
        echo "install.sh: $SYNC_FIRST_FLAG is for the laptop role (the cluster role writes no sync block)" >&2
        exit 2
    fi
    if [[ $NO_SYNC -eq 1 && ( $SYNC_CLUSTER_GIVEN -eq 1 || $REPLACE_SYNC -eq 1 || -n "$SYNC_HOST$SYNC_USER$SYNC_PORT$SYNC_REMOTE" ) ]]; then
        echo "install.sh: --no-sync cannot be combined with the other --sync-* flags" >&2
        exit 2
    fi
    if [[ $NO_SYNC -eq 0 && $SYNC_CLUSTER_GIVEN -eq 0 ]]; then
        echo "install.sh: --sync-host, --sync-user, --sync-port, --sync-remote and --replace-sync need --sync-cluster NAME" >&2
        exit 2
    fi
    if [[ $SYNC_CLUSTER_GIVEN -eq 1 ]]; then
        check_cluster_name "$SYNC_CLUSTER"
        if [[ -z "$SYNC_REMOTE" ]]; then
            echo "install.sh: --sync-cluster needs --sync-remote PATH, the umbrella folder on the cluster" >&2
            exit 2
        fi
        # An unquoted ~/folder is expanded by the laptop's shell into the laptop's home: warn, but write it
        # as given (the cluster may really have the same path).
        if [[ -n "${HOME%/}" && ( "$SYNC_REMOTE" == "${HOME%/}" || "$SYNC_REMOTE" == "${HOME%/}"/* ) ]]; then
            echo "install.sh: warning: --sync-remote $SYNC_REMOTE starts with your home folder on this machine; the shell probably expanded a ~ before install.sh saw it. To name a folder in your home on the cluster, quote it: --sync-remote '~/crab-sbatchman'" >&2
        fi
        if [[ -n "$SYNC_PORT" ]] && ! valid_port "$SYNC_PORT"; then
            echo "install.sh: --sync-port must be a number from 1 to 65535" >&2
            exit 2
        fi
        for sync_value in "$SYNC_HOST" "$SYNC_USER"; do
            if [[ -n "$sync_value" && ! "$sync_value" =~ ^[A-Za-z0-9_.:-]+$ ]]; then
                echo "install.sh: --sync-host and --sync-user may only contain letters, digits, '_', '.', ':' and '-'" >&2
                exit 2
            fi
        done
    fi
fi

# The shell's own value, kept before site files can change the variable.
SHELL_CLUSTER_NAME="${SBATCHMAN_CLUSTER_NAME:-}"

if [[ -n "$ACCOUNT_FLAG" && ! "$ACCOUNT_FLAG" =~ ^[A-Za-z0-9_.-]+$ ]]; then
    echo "install.sh: the account may only contain letters, digits, '_', '.' and '-'" >&2
    exit 2
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
CRAB_DIR="$ROOT/CRAB"
VENV_BIN="$CRAB_DIR/.venv/bin"

# sbatchman_installed_location: asks the venv's pip. Sets SBATCHMAN_FOUND (the "Editable project
# location" pip prints, "" when it prints none) and PIP_SHOW_OUT (pip's output); returns pip's status.
SBATCHMAN_FOUND=""
PIP_SHOW_OUT=""
sbatchman_installed_location() {
    SBATCHMAN_FOUND=""
    if PIP_SHOW_OUT="$("$VENV_BIN/pip" show sbatchman 2>&1)"; then
        SBATCHMAN_FOUND="$(printf '%s\n' "$PIP_SHOW_OUT" | sed -n 's/^Editable project location: *//p' | head -n 1)"
        return 0
    fi
    return 1
}

# Prints the command, then runs it (unless --dry-run).
run() {
    printf '+ %s\n' "$*"
    if [[ $DRY_RUN -eq 0 ]]; then
        "$@"
    fi
}

# Same, with a working directory.
run_in() {
    local dir="$1"
    shift
    printf '+ cd %s && %s\n' "$dir" "$*"
    if [[ $DRY_RUN -eq 0 ]]; then
        (cd "$dir" && "$@")
    fi
}

# write_file PATH CONTENT: prints the write; writes only outside --dry-run.
write_file() {
    local path="$1" content="$2"
    printf '+ write %s\n' "$path"
    if [[ $DRY_RUN -eq 0 ]]; then
        mkdir -p "$(dirname "$path")"
        printf '%s' "$content" >"$path"
    fi
}

# read_file VAR PATH: sets VAR to the file's exact text, trailing newlines kept ("" when missing).
# printf -v instead of a nameref: bash 3.2 (the /bin/bash of macOS) has no 'local -n'. The
# helper's own variable is named so it cannot clash with the caller's VAR.
read_file() {
    local _read_file_text=""
    if [[ -f "$2" ]]; then
        IFS= read -r -d '' _read_file_text <"$2" || true
    fi
    printf -v "$1" '%s' "$_read_file_text"
}

# --offline: no pip call touches the network; wheels come from one local folder. Exported for the
# whole run, so the pip inside 'make core' inherits it. Checked before any install step.
if [[ $OFFLINE -eq 1 ]]; then
    WHEEL_DIR="${WHEELHOUSE:-$ROOT/.wheelhouse}"
    if [[ ! -d "$WHEEL_DIR" ]]; then
        echo "install.sh: --offline needs the wheel folder $WHEEL_DIR (set WHEELHOUSE to use another): fill it on a machine with network using 'pip download -d $WHEEL_DIR <packages>', then copy it here." >&2
        exit 1
    fi
    WHEEL_DIR="$(cd "$WHEEL_DIR" && pwd -P)"
    printf '+ export PIP_NO_INDEX=1 PIP_FIND_LINKS=%s\n' "$WHEEL_DIR"
    export PIP_NO_INDEX=1 PIP_FIND_LINKS="$WHEEL_DIR"
fi

# A cluster Python module exports PYTHONPATH, which breaks the venv's pip.
unset PYTHONPATH PYTHONHOME

# 1. Python 3.11 or newer, before anything is created.
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
    found="$(python3 --version 2>&1 || echo 'not found')"
    echo "python3 is ${found}: 3.11 or newer is needed. On a cluster run 'module load python' first. On a Mac install Python 3.11 or newer from python.org or Homebrew and put it first on PATH. Then run install.sh again." >&2
    exit 1
fi

# 1b. Cluster only: the Slurm account, resolved and checked now, so a wrong one stops the run
# within a second and not after the slow steps. Order: --account, then site/<cluster>.env and
# site/local.env, then one question. The account is written to site/local.env only after the check.
if [[ "$ROLE" == cluster ]]; then
    LOCAL_ENV="$ROOT/site/local.env"
    SLURM_ACCOUNT=""
    # The cluster name: --cluster, then the shell's SBATCHMAN_CLUSTER_NAME, then the one in
    # site/local.env (read in a subshell, so nothing else it sets leaks), then leonardo. The
    # variables are named so that a site file does not set them by chance.
    _INSTALL_LOCAL_CLUSTER=""
    if [[ -f "$LOCAL_ENV" ]]; then
        _INSTALL_LOCAL_CLUSTER="$(
            SBATCHMAN_CLUSTER_NAME=""
            # shellcheck source=/dev/null
            source "$LOCAL_ENV" >/dev/null
            printf '%s' "$SBATCHMAN_CLUSTER_NAME"
        )"
    fi
    if [[ $CLUSTER_GIVEN -eq 1 ]]; then
        _INSTALL_CLUSTER="$CLUSTER_FLAG"
        _INSTALL_CLUSTER_FROM="--cluster"
    elif [[ -n "$SHELL_CLUSTER_NAME" ]]; then
        _INSTALL_CLUSTER="$SHELL_CLUSTER_NAME"
        _INSTALL_CLUSTER_FROM="your shell"
        if [[ -n "$_INSTALL_LOCAL_CLUSTER" && "$_INSTALL_LOCAL_CLUSTER" != "$SHELL_CLUSTER_NAME" ]]; then
            echo "install.sh: warning: your shell says SBATCHMAN_CLUSTER_NAME=$SHELL_CLUSTER_NAME but site/local.env says $_INSTALL_LOCAL_CLUSTER; using $SHELL_CLUSTER_NAME. Run 'source env.sh' or pass --cluster." >&2
        fi
    elif [[ -n "$_INSTALL_LOCAL_CLUSTER" ]]; then
        _INSTALL_CLUSTER="$_INSTALL_LOCAL_CLUSTER"
        _INSTALL_CLUSTER_FROM="site/local.env"
    else
        _INSTALL_CLUSTER=leonardo
        _INSTALL_CLUSTER_FROM="default"
    fi
    check_cluster_name "$_INSTALL_CLUSTER"
    echo "install.sh: cluster $_INSTALL_CLUSTER (from $_INSTALL_CLUSTER_FROM)"
    SITE_ENV="$ROOT/site/$_INSTALL_CLUSTER.env"
    if [[ ! -f "$SITE_ENV" ]]; then
        echo "install.sh: site/$_INSTALL_CLUSTER.env is missing. Create it for the cluster $_INSTALL_CLUSTER (copy site/leonardo.env), or pass another --cluster." >&2
        exit 1
    fi
    # shellcheck source=/dev/null
    source "$SITE_ENV"
    # shellcheck source=/dev/null
    [[ -f "$LOCAL_ENV" ]] && source "$LOCAL_ENV"
    # The name above wins over a SBATCHMAN_CLUSTER_NAME line in either site file.
    SBATCHMAN_CLUSTER_NAME="$_INSTALL_CLUSTER"
    # The configs file must hold a block for this cluster: a top-level YAML key at the start of a
    # line (`naxos:`). A commented skeleton (`# naxos:`) is not one. Checked now, before any
    # question or slow step.
    if [[ -f "$ROOT/configs/clusters.yaml" ]]; then
        has_block=0
        while IFS= read -r line || [[ -n "$line" ]]; do
            if [[ "$line" == "$_INSTALL_CLUSTER":* ]]; then
                has_block=1
            fi
        done <"$ROOT/configs/clusters.yaml"
        if [[ $has_block -eq 0 ]]; then
            echo "install.sh: no block named $_INSTALL_CLUSTER in configs/clusters.yaml. Add a block '$_INSTALL_CLUSTER:' there, or pass another --cluster." >&2
            exit 1
        fi
    fi

    # set_local_var KEY VALUE: create or replace the one KEY="VALUE" line of site/local.env.
    # An identical file means no write.
    set_local_var() {
        local key="$1" value="$2" old new="" line replaced=0
        read_file old "$LOCAL_ENV"
        while IFS= read -r line || [[ -n "$line" ]]; do
            if [[ "$line" == "$key"=* ]]; then
                if [[ $replaced -eq 0 ]]; then
                    new+="$key=\"$value\""$'\n'
                    replaced=1
                fi
            else
                new+="$line"$'\n'
            fi
        done <<<"${old%$'\n'}"
        if [[ $replaced -eq 0 ]]; then
            new+="$key=\"$value\""$'\n'
        fi
        # An empty file leaves one blank line from the here-string: start clean.
        if [[ -z "$old" ]]; then
            new="$key=\"$value\""$'\n'
        fi
        if [[ "$new" != "$old" ]]; then
            write_file "$LOCAL_ENV" "$new"
        fi
    }

    # check_slurm_account NAME: NAME must be one of the user's Slurm associations (one lookup,
    # whole-line match, case-insensitive: Slurm takes the account in any case, and sacctmgr may list
    # it in another case than the one the site prints). No sacctmgr, or a lookup that cannot answer (non-zero
    # exit, empty output: accounting unreachable), is a note and the run goes on; a lookup that
    # answers without NAME stops the run.
    check_slurm_account() {
        local name="$1" user out line want
        if [[ $SKIP_ACCOUNT_CHECK -eq 1 ]]; then
            echo "install.sh: note: the account $name was not checked against Slurm (--skip-account-check)" >&2
            return 0
        fi
        if ! command -v sacctmgr >/dev/null 2>&1; then
            echo "install.sh: note: sacctmgr is not on PATH, so the account $name was not checked against Slurm." >&2
            return 0
        fi
        user="${USER:-$(id -un 2>/dev/null || true)}"
        if [[ -z "$user" ]] || ! out="$(sacctmgr -n -P show assoc user="$user" format=account 2>/dev/null)" || [[ -z "${out//[[:space:]]/}" ]]; then
            echo "install.sh: note: sacctmgr gave no answer, so the account $name was not checked against Slurm." >&2
            return 0
        fi
        want="$(printf '%s' "$name" | tr '[:upper:]' '[:lower:]')"
        while IFS= read -r line || [[ -n "$line" ]]; do
            line="$(printf '%s' "$line" | tr '[:upper:]' '[:lower:]')"
            [[ "$line" == "$want" ]] && return 0
        done <<<"$out"
        echo "install.sh: the account $name is not among the Slurm accounts of user $user (sacctmgr). Pass the right one with --account NAME, or --skip-account-check to skip this lookup." >&2
        exit 1
    }

    account_new=0
    if [[ -n "$ACCOUNT_FLAG" ]]; then
        SLURM_ACCOUNT="$ACCOUNT_FLAG"
        account_new=1
    elif [[ -z "$SLURM_ACCOUNT" || "$SLURM_ACCOUNT" == "<YOUR_ACCOUNT>" ]]; then
        if [[ -t 0 ]]; then
            read -r -p "Slurm account: " SLURM_ACCOUNT
            account_new=1
        else
            echo 'no Slurm account: pass --account NAME or create site/local.env with SLURM_ACCOUNT="NAME"' >&2
            exit 2
        fi
    fi
    if [[ ! "$SLURM_ACCOUNT" =~ ^[A-Za-z0-9_.-]+$ ]]; then
        echo "install.sh: the account may only contain letters, digits, '_', '.' and '-'" >&2
        exit 2
    fi
    check_slurm_account "$SLURM_ACCOUNT"
    if [[ $account_new -eq 1 ]]; then
        set_local_var SLURM_ACCOUNT "$SLURM_ACCOUNT"
    fi
    # Only an explicit --cluster is remembered, and only now that every check has passed.
    if [[ $CLUSTER_GIVEN -eq 1 ]]; then
        set_local_var SBATCHMAN_CLUSTER_NAME "$_INSTALL_CLUSTER"
    fi
fi

# 2. The CRAB and SbatchMan checkouts (two submodules).
if [[ ( ! -e "$CRAB_DIR/Makefile" || ! -e "$ROOT/sbatchman/pyproject.toml" ) && -e "$ROOT/.git" ]]; then
    run git -C "$ROOT" submodule update --init
fi
for submodule_file in CRAB/Makefile sbatchman/pyproject.toml; do
    if [[ ! -e "$ROOT/$submodule_file" ]]; then
        if [[ $DRY_RUN -eq 1 && -e "$ROOT/.git" ]]; then
            echo "install.sh: note: $submodule_file is not there yet; the submodule update above would fetch it." >&2
        else
            echo "install.sh: $submodule_file is missing. Run 'git submodule update --init' and try again." >&2
            exit 1
        fi
    fi
done

# 3. The wrappers: CRAB/wrappers is a relative link to the submodule.
if [[ -e "$CRAB_DIR/wrappers" || -L "$CRAB_DIR/wrappers" ]]; then
    if [[ ! -L "$CRAB_DIR/wrappers" || "$(readlink "$CRAB_DIR/wrappers")" != "../crab-wrappers" ]]; then
        echo "install.sh: warning: $CRAB_DIR/wrappers is not a link to ../crab-wrappers; leaving it as it is." >&2
    fi
else
    run ln -s ../crab-wrappers "$CRAB_DIR/wrappers"
fi

# 4. CRAB with the web-less core, in CRAB/.venv.
run make -C "$CRAB_DIR" core

# 5. SbatchMan into the same venv, from the sbatchman/ submodule (an editable install). pip always
# runs: it is quick when nothing changed, and a version number would not tell two commits apart.
# The laptop role adds the extras: plots (visualization) and fetch, sync and remotes-config (ssh).
if [[ "$ROLE" == cluster ]]; then
    run "$VENV_BIN/pip" install -e "$ROOT/sbatchman"
else
    run "$VENV_BIN/pip" install -e "$CRAB_DIR[web]"
    run "$VENV_BIN/pip" install -e "$ROOT/sbatchman[visualization,ssh]"
fi

# 6. Both roles: the two values this machine owns, in .local/site.yaml, which configs/clusters.yaml
# includes with `include_variables: ../.local/site.yaml`. The configs file itself is used as it is:
# an edit there reaches the cluster with a sync, no reinstall. The file must hold only the
# placeholders that resolve: {account}, {crab_dir} and the keys of its top-level variables block.
# The check below is plain bash, so bash 3.2 runs it too.
TEMPLATE="$ROOT/configs/clusters.yaml"
SITE_YAML="$ROOT/.local/site.yaml"
# The copy an older installer wrote. The name is built here so that only the archive line of this
# file names it; `./install.sh` moves it, never deletes it.
OLD_CONFIGS_FILE="configs.yaml"
STALE_CONFIGS="$ROOT/.local/$OLD_CONFIGS_FILE"

# check_template_placeholders TEMPLATE: stops with what it found when the file holds an
# angle-bracket token (the installer fills no tokens) or a {name} placeholder that is neither
# {account}, {crab_dir} nor a key of the top-level variables block.
check_template_placeholders() {
    local template="$1" line name tokens unknown allowed=" account crab_dir " invars=0
    tokens="$(grep -o -E '<[A-Z_]+>' "$template" | sort -u | tr '\n' ' ' || true)"
    if [[ -n "$tokens" ]]; then
        echo "install.sh: configs/clusters.yaml still has angle-bracket tokens: $tokens" >&2
        echo "install.sh: fill each one with a literal, or with a {placeholder} that .local/site.yaml or the variables block defines." >&2
        return 1
    fi
    while IFS= read -r line || [[ -n "$line" ]]; do
        if [[ $invars -eq 0 ]]; then
            [[ "$line" == variables:* ]] && invars=1
            continue
        fi
        # A key at the left margin ends the variables block.
        if [[ "$line" =~ ^[A-Za-z_] ]]; then
            break
        fi
        if [[ "$line" =~ ^[[:space:]]+([A-Za-z_][A-Za-z0-9_]*): ]]; then
            allowed+="${BASH_REMATCH[1]} "
        fi
    done <"$template"
    unknown=""
    while IFS= read -r name; do
        [[ -n "$name" ]] || continue
        case " $allowed " in
            *" $name "*) ;;
            *) unknown+="{$name} " ;;
        esac
    done <<<"$(grep -o -E '\{[A-Za-z_][A-Za-z0-9_]*\}' "$template" | sed -e 's/^{//' -e 's/}$//' | sort -u || true)"
    if [[ -n "$unknown" ]]; then
        echo "install.sh: configs/clusters.yaml has placeholders with no value: $unknown" >&2
        echo "install.sh: add each name to the top-level variables block, or use {account} or {crab_dir}." >&2
        return 1
    fi
    return 0
}

# yaml_double_quote VALUE: VALUE as a double-quoted YAML scalar, backslash and double quote escaped.
yaml_double_quote() {
    printf '"%s"' "$(printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g')"
}

# write_site_yaml ACCOUNT: writes .local/site.yaml, each value a list with one item (SbatchMan reads
# a bare string as the path of a file with one value per line). An identical file means no write.
write_site_yaml() {
    local account="$1" content current
    content="account: [$(yaml_double_quote "$account")]"$'\n'"crab_dir: [$(yaml_double_quote "$CRAB_DIR")]"$'\n'
    read_file current "$SITE_YAML"
    if [[ "$content" != "$current" ]]; then
        write_file "$SITE_YAML" "$content"
    fi
}

# archive_old_configs: moves the copy of an older installer out of the way, never deletes it.
archive_old_configs() {
    local old="$STALE_CONFIGS" target="$ROOT/.local/archive/$OLD_CONFIGS_FILE"
    [[ -f "$old" ]] || return 0
    if [[ -e "$target" ]]; then
        target="$target.$(date +%Y%m%d-%H%M%S)"
    fi
    run mkdir -p "$ROOT/.local/archive"
    run mv "$old" "$target"
    if [[ $DRY_RUN -eq 0 ]]; then
        echo "install.sh: note: moved the old configs copy to $target; the configs file is configs/clusters.yaml now" >&2
    fi
}

if [[ ! -f "$TEMPLATE" ]]; then
    if [[ $DRY_RUN -eq 1 ]]; then
        echo "install.sh: note: $TEMPLATE is not there yet; .local/site.yaml would not be written." >&2
    else
        echo "install.sh: the configs file $TEMPLATE is missing." >&2
        exit 1
    fi
else
    check_template_placeholders "$TEMPLATE" || exit 1
    if [[ "$ROLE" == cluster ]]; then
        archive_old_configs
        write_site_yaml "$SLURM_ACCOUNT"
    else
        write_site_yaml "unset"
    fi
fi

# 7. One SbatchMan project per benchmark folder.
for dir in "$ROOT"/benchmarks/*/; do
    [[ -d "$dir" ]] || continue
    dir="${dir%/}"
    # Only folders that hold a benchmark file: a stray folder (__pycache__) is not a project.
    compgen -G "$dir/*.yaml" > /dev/null || continue
    if [[ ! -d "$dir/SbatchMan" ]]; then
        run_in "$dir" "$VENV_BIN/sbatchman" init
    fi
done

# 7b. env.sh: what a partner sources in every new shell. It finds its own folder when
# sourced (bash and zsh), so it holds no absolute path and a moved umbrella still works.
env_head="# env.sh, written by install.sh (role $ROLE). Source it: . ./env.sh"$'\n'
IFS= read -r -d '' env_body <<'EOF' || true
_umbrella_env_here="${BASH_SOURCE[0]:-$0}"
UMBRELLA_ROOT="$(cd "$(dirname "$_umbrella_env_here")" && pwd -P)"
unset _umbrella_env_here
unset PYTHONPATH PYTHONHOME
export CRAB_UMBRELLA_ROOT="$UMBRELLA_ROOT"
. "$UMBRELLA_ROOT/CRAB/.venv/bin/activate"
export CRAB_PATH_WRAPPERS="$UMBRELLA_ROOT/crab-wrappers"
EOF
if [[ "$ROLE" == cluster ]]; then
    cluster_name="$_INSTALL_CLUSTER"
    env_role="export SBATCHMAN_CLUSTER_NAME=\"$cluster_name\""$'\n'
else
    env_role='export CRAB_WEB_PORT="${CRAB_WEB_PORT:-8899}"'$'\n'
fi
env_tail='echo "crab:      $(command -v crab)"'$'\n''echo "sbatchman: $(command -v sbatchman)"'$'\n'
env_content="$env_head$env_body$env_role$env_tail"
read_file env_current "$ROOT/env.sh"
if [[ "$env_content" != "$env_current" ]]; then
    write_file "$ROOT/env.sh" "$env_content"
fi

# 7c. Laptop only: the sync block, so 'sbatchman sync' can push this folder to the clone on the
# cluster. SbatchMan's remotes-config.toml is edited as text (its own writer drops the comments
# of the file): the embedded Python below backs the file up, inserts the block, parses the result
# again and puts the backup back if the result is not exactly the old file plus the block.
# It runs with python3, which step 1 checked (3.11 or newer, so tomllib exists), because the venv
# python is not there in a dry run. A failed write is an error, not a warning: the rest of the
# install still finishes, the file is as it was, and the exit status is 1 (SYNC_FAILED), so a
# script notices.
SYNC_FAILED=0
IFS= read -r -d '' SYNC_PY <<'PY' || true
import copy
import os
import re
import shlex
import shutil
import sys
import time
import tomllib
from pathlib import Path

mode, config_dir, cluster, host, user, port, remote, local, dry, replace = sys.argv[1:11]
dry = dry == "1"
replace = replace == "1"
EXCLUDES = [".git", "CRAB/.venv", ".local", "CRAB/local/receipts", "benchmarks/*/SbatchMan", "env.sh", "site/local.env", ".wheelhouse", "__pycache__", "*.egg-info"]
ALIAS = "umbrella"
CLUSTER_HEADER = re.compile(r'^\s*\[\[\s*clusters\s*\]\]\s*(#.*)?$')
SYNC_HEADER = re.compile(r'^\s*\[\[\s*clusters\s*\.\s*sync_dirs\s*\]\]\s*(#.*)?$')
ANY_HEADER = re.compile(r'^\s*\[\[?\s*([A-Za-z0-9_.\- "]+?)\s*\]\]?\s*(#.*)?$')
config = Path(config_dir) / "remotes-config.toml"


def fail(message):
    print(f"install.sh: sync block not written: {message}", file=sys.stderr)
    sys.exit(1)


def quote(value):
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        fail("a value holds a control character")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def same_folder(a, b):
    """True when two folder names are the same place: ~ expanded, symlinks resolved, a trailing / ignored."""
    if not isinstance(a, str) or not isinstance(b, str) or not a or not b:
        return False
    return os.path.realpath(os.path.expanduser(a)) == os.path.realpath(os.path.expanduser(b))


def parse(text):
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        fail(f"{config} does not parse as TOML ({error}). Fix it or move it away, then run install.sh again")


def sync_block():
    return (
        "[[clusters.sync_dirs]]\n"
        f'alias = "{ALIAS}"\n'
        f"local = {quote(local)}\n"
        f"remote = {quote(remote)}\n"
        "excludes = [" + ", ".join(quote(e) for e in EXCLUDES) + "]\n"
    )


old = None
doc = {}
if config.exists():
    try:
        old = config.read_bytes()
        text = old.decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        fail(f"cannot read {config} ({error})")
    doc = parse(text)
clusters = doc.get("clusters", [])
if not isinstance(clusters, list) or not all(isinstance(c, dict) for c in clusters):
    fail(f"the clusters key of {config} is not a list of [[clusters]] blocks")
matches = [i for i, c in enumerate(clusters) if c.get("name") == cluster]

if mode == "probe":
    print("yes" if matches else "no")
    sys.exit(0)

# The umbrella blocks of the cluster: (index of the cluster block, index in its sync_dirs, the block).
existing = [
    (i, j, d)
    for i in matches
    for j, d in enumerate(clusters[i].get("sync_dirs", []))
    if isinstance(d, dict) and d.get("alias") == ALIAS
]
if any(same_folder(d.get("local"), local) for _, _, d in existing):
    print(f'install.sh: note: {config} already has a sync block "{ALIAS}" for the cluster {cluster}; left as it is')
    sys.exit(0)
if existing and not replace:
    old_local = existing[0][2].get("local", "(none)")
    command = f"{shlex.quote(local + '/install.sh')} --role laptop --sync-cluster {shlex.quote(cluster)} --sync-remote {shlex.quote(remote)} --replace-sync"
    print(f'install.sh: warning: {config} has a sync block "{ALIAS}" for the cluster {cluster} that pushes ANOTHER folder: {old_local}', file=sys.stderr)
    print(f"install.sh: warning: this clone is {local}; 'sbatchman sync' keeps pushing {old_local}. The block was left as it is.", file=sys.stderr)
    print(f"install.sh: warning: to replace it with this clone (the file is backed up first), run: {command}", file=sys.stderr)
    sys.exit(3)
if len(existing) > 1:
    fail(f"{config} has more than one sync block \"{ALIAS}\" for the cluster {cluster}, so the one to replace is not clear. Edit the file by hand, see docs/connect.md")

block = sync_block()
if matches:
    if host or user or port:
        print(f"install.sh: note: {config} already has a block for the cluster {cluster}; --sync-host, --sync-user and --sync-port are ignored")
    lines = text.splitlines(keepends=True)
    headers = [n for n, line in enumerate(lines) if CLUSTER_HEADER.match(line.rstrip("\r\n"))]
    if len(headers) != len(clusters):
        fail(f"cannot place the block with certainty in {config} (an inline clusters list, or a [[clusters]] line inside a string). Add it by hand, see docs/connect.md")
    new_entry = {"alias": ALIAS, "local": local, "remote": remote, "excludes": EXCLUDES}
    expected = copy.deepcopy(doc)
    if existing:
        # Replace the block in place: from its [[clusters.sync_dirs]] line to its last content line.
        i, j, _ = existing[0]
        sync_headers = []
        owner = -1
        for n, line in enumerate(lines):
            bare = line.rstrip("\r\n")
            if CLUSTER_HEADER.match(bare):
                owner += 1
            elif SYNC_HEADER.match(bare):
                sync_headers.append((owner, n))
        if len(sync_headers) != sum(len(c.get("sync_dirs", [])) for c in clusters):
            fail(f"cannot place the block with certainty in {config} (an inline sync_dirs list, or a [[clusters.sync_dirs]] line inside a string). Edit the file by hand, see docs/connect.md")
        start = [n for owner_index, n in sync_headers if owner_index == i][j]
        end = len(lines)
        for n in range(start + 1, len(lines)):
            found = ANY_HEADER.match(lines[n].rstrip("\r\n"))
            if found:
                end = n
                break
        last = start
        for n in range(start, end):
            stripped = lines[n].strip()
            if stripped and not stripped.startswith("#"):
                last = n
        new = "".join(lines[:start]) + block + "".join(lines[last + 1:])
        expected["clusters"][i]["sync_dirs"][j] = new_entry
        where = f"of the cluster {cluster} in {config}"
    else:
        start = headers[matches[0]]
        end = len(lines)
        for n in range(start + 1, len(lines)):
            found = ANY_HEADER.match(lines[n].rstrip("\r\n"))
            if found and not found.group(1).replace(" ", "").startswith("clusters."):
                end = n
                break
        last = start
        for n in range(start, end):
            stripped = lines[n].strip()
            if stripped and not stripped.startswith("#"):
                last = n
        if not lines[last].endswith("\n"):
            lines[last] += "\n"
        tail = lines[last + 1:]
        new = "".join(lines[: last + 1]) + "\n" + block + ("\n" if tail and tail[0].strip() else "") + "".join(tail)
        expected["clusters"][matches[0]].setdefault("sync_dirs", []).append(new_entry)
        where = f"to the cluster {cluster} in {config}"
else:
    if not host or not user:
        fail(f"{config} has no block for the cluster {cluster}: pass --sync-host and --sync-user to create it")
    number = int(port) if port else 22
    cluster_text = (
        "[[clusters]]\n"
        f"name = {quote(cluster)}\n"
        f"host = {quote(host)}\n"
        f"port = {number}\n"
        f"user = {quote(user)}\n"
        "\n" + block
    )
    expected = copy.deepcopy(doc)
    expected.setdefault("clusters", []).append(
        {"name": cluster, "host": host, "port": number, "user": user,
         "sync_dirs": [{"alias": ALIAS, "local": local, "remote": remote, "excludes": EXCLUDES}]}
    )
    if old is None:
        new = "# Written by install.sh of the umbrella. SbatchMan reads it: see 'sbatchman remotes-config'.\n"
        new += '[global]\ntransfer_backend = "rsync"\n\n' + cluster_text
        expected["global"] = {"transfer_backend": "rsync"}
    else:
        new = text if text.endswith("\n") or not text else text + "\n"
        new += ("\n" if new.strip() else "") + cluster_text
    where = f"as a new block for the cluster {cluster} in {config}"

verb = "replace" if existing else "add"
if dry:
    print(f"+ would {verb} the sync block {where}:")
    print(block, end="")
    sys.exit(0)

backup = None
if old is not None:
    try:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        backup = config.with_name(f"{config.name}.bak-{stamp}")
        count = 0
        while backup.exists():
            count += 1
            backup = config.with_name(f"{config.name}.bak-{stamp}-{count}")
        shutil.copy2(config, backup)
    except OSError as error:
        fail(f"cannot back up {config} ({error}). The file is as it was")
restored = False
try:
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_bytes(new.encode("utf-8"))
    problem = ""
    try:
        if tomllib.loads(new) != expected:
            problem = "the result is not the old file plus the block"
    except tomllib.TOMLDecodeError as error:
        problem = f"the result does not parse ({error})"
except OSError as error:
    problem = f"cannot write {config} ({error})"
if problem:
    try:
        if old is None:
            config.unlink(missing_ok=True)
        else:
            config.write_bytes(old)
            restored = True
    except OSError as error:
        print(f"install.sh: could not restore {config} ({error}); the copy is {backup}", file=sys.stderr)
    extra = f" The old file is back; a copy is also in {backup}." if restored else ""
    fail(f"{problem}.{extra}")
print(f"install.sh: {'replaced' if existing else 'added'} the sync block {where}" + (f" (backup: {backup})" if backup else ""))
print(block, end="")
PY

# sync_config_dir: where SbatchMan keeps remotes-config.toml. SbatchMan asks platformdirs
# (user_config_dir("sbatchman", "sbatchman"), sbatchman/src/sbatchman/remote/ssh.py), so a real run
# asks the venv python, which has platformdirs. A dry run has no venv, and so it guesses with the
# rule of platformdirs: macOS ~/Library/Application Support/sbatchman, elsewhere
# $XDG_CONFIG_HOME/sbatchman or ~/.config/sbatchman. The guess is also the fallback when the venv
# python gives no answer.
sync_config_dir() {
    local base="${XDG_CONFIG_HOME:-}" asked
    if [[ -z "${HOME:-}" ]]; then
        echo "install.sh: HOME is not set, so the SbatchMan config folder cannot be found" >&2
        return 1
    fi
    if [[ $DRY_RUN -eq 0 && -x "$VENV_BIN/python" ]]; then
        if asked="$("$VENV_BIN/python" -c 'import platformdirs; print(platformdirs.user_config_dir("sbatchman","sbatchman"))' 2>/dev/null)" && [[ "$asked" == /* ]]; then
            printf '%s' "$asked"
            return 0
        fi
    fi
    if [[ "$(uname -s)" == Darwin ]]; then
        printf '%s' "$HOME/Library/Application Support/sbatchman"
    else
        [[ -n "${base//[[:space:]]/}" ]] || base="$HOME/.config"
        printf '%s' "$base/sbatchman"
    fi
}

# write_sync_block: runs the embedded Python with the SYNC_* variables. Its own message says why a
# write failed.
write_sync_block() {
    local dir rc=0 answer
    dir="$(sync_config_dir)" || return 1
    python3 -I -c "$SYNC_PY" write "$dir" "$SYNC_CLUSTER" "$SYNC_HOST" "$SYNC_USER" "$SYNC_PORT" "$SYNC_REMOTE" "$ROOT" "$DRY_RUN" "$REPLACE_SYNC" || rc=$?
    # Exit status 3: the file has a block that pushes another clone, and it is left as it is (the
    # warning is printed). A person at a terminal can still say yes; a script, a pipe or a dry run is
    # not asked and goes on.
    if [[ $rc -eq 3 ]]; then
        if [[ $DRY_RUN -eq 0 && -t 0 && -t 2 ]]; then
            read -r -p "$REPLACE_PROMPT" answer || answer=n
            case "$answer" in
                [Yy] | [Yy][Ee][Ss])
                    python3 -I -c "$SYNC_PY" write "$dir" "$SYNC_CLUSTER" "$SYNC_HOST" "$SYNC_USER" "$SYNC_PORT" "$SYNC_REMOTE" "$ROOT" "$DRY_RUN" 1
                    return $?
                    ;;
            esac
        fi
        return 0
    fi
    return "$rc"
}

# The question a person at a terminal gets (default yes, Enter accepts). The text sits in one
# variable so a test can find it.
SYNC_PROMPT="Add a sync block for the umbrella to remotes-config.toml, so 'sbatchman sync' can push your edits to the cluster? [Y/n] "

# The question for a sync block that pushes another clone (default no).
REPLACE_PROMPT="Replace it? [y/N] "

# sync_ask: the answers fill the same SYNC_* variables as the flags. An empty or invalid answer, or
# a no, writes nothing and says so.
sync_ask() {
    local answer name known="no" value
    read -r -p "$SYNC_PROMPT" answer || answer=n
    case "$answer" in
        "" | [Yy] | [Yy][Ee][Ss]) ;;
        *)
            echo "install.sh: note: no sync block written (you answered no)"
            return 1
            ;;
    esac
    read -r -p "Cluster name [leonardo]: " name || name=""
    [[ -n "$name" ]] || name=leonardo
    if [[ ! "$name" =~ ^[A-Za-z0-9_.-]+$ ]]; then
        echo "install.sh: note: no sync block written (the cluster name may only contain letters, digits, '_', '.' and '-')"
        return 1
    fi
    SYNC_CLUSTER="$name"
    # A cluster block that is already in the file keeps its host, user and port: they are not asked again.
    if [[ -n "${HOME:-}" ]] && value="$(sync_config_dir)"; then
        known="$(python3 -I -c "$SYNC_PY" probe "$value" "$SYNC_CLUSTER" "" "" "" "" "$ROOT" 0 0 2>/dev/null)" || known="no"
    fi
    if [[ "$known" != yes ]]; then
        read -r -p "Login address of the cluster (the host you ssh to): " SYNC_HOST || SYNC_HOST=""
        read -r -p "Your user name there: " SYNC_USER || SYNC_USER=""
        read -r -p "ssh port [22]: " SYNC_PORT || SYNC_PORT=""
        [[ -n "$SYNC_PORT" ]] || SYNC_PORT=22
        if [[ ! "$SYNC_HOST" =~ ^[A-Za-z0-9_.:-]+$ || ! "$SYNC_USER" =~ ^[A-Za-z0-9_.:-]+$ ]]; then
            echo "install.sh: note: no sync block written (the address and the user name are needed, letters, digits, '_', '.', ':' and '-' only)"
            return 1
        fi
        if ! valid_port "$SYNC_PORT"; then
            echo "install.sh: note: no sync block written (the port must be a number from 1 to 65535)"
            return 1
        fi
    fi
    read -r -p "Umbrella folder on the cluster (for example ~/crab-sbatchman): " SYNC_REMOTE || SYNC_REMOTE=""
    if [[ -z "$SYNC_REMOTE" ]]; then
        echo "install.sh: note: no sync block written (no folder on the cluster given)"
        return 1
    fi
    SYNC_CLUSTER_GIVEN=1
    return 0
}

# Without rsync, 'sbatchman sync' falls back to sftp (resolve_backend in ssh.py), which matches an
# exclude by file name only, ignores folder patterns such as CRAB/.venv and ignores --dry-run: it
# would push the laptop's venv over the cluster's. So no block is written, and nothing is asked.
# The question runs only when stdin and stderr are both a terminal: read -p writes the prompt to
# stderr, and a pipe (2>&1 | grep ...) would hide it while the install waits for an answer.
if [[ "$ROLE" == laptop && $NO_SYNC -eq 0 ]]; then
    if ! command -v rsync >/dev/null 2>&1; then
        echo "install.sh: warning: rsync is not installed; no sync block written. Install rsync, then run ./install.sh --role laptop again." >&2
    else
        if [[ $SYNC_CLUSTER_GIVEN -eq 0 ]]; then
            if [[ -t 0 && -t 2 ]]; then
                sync_ask || true
            else
                echo "install.sh: note: no sync block written (pass --sync-cluster NAME ...)" >&2
            fi
        fi
        if [[ $SYNC_CLUSTER_GIVEN -eq 1 ]]; then
            if ! write_sync_block; then
                SYNC_FAILED=1
            fi
        fi
    fi
fi

# 8. The self-check: one OK or FAIL line per check, a summary, exit status 1 if any failed.
# It submits no job: the launch check is a dry run. A failed check does not stop the later ones.
CHECKS_FAILED=0
SMOKE_FILE="smoke.yaml"
SMOKE_DIR="$ROOT/benchmarks/blink"

check_ok() {
    printf 'OK %s\n' "$1"
}

check_fail() {
    printf 'FAIL %s: %s\n' "$1" "$2"
    CHECKS_FAILED=$((CHECKS_FAILED + 1))
}

# one_line TEXT: the text on one line, cut at 300 characters ("(no output)" when empty).
one_line() {
    local text="${1//$'\n'/ }"
    [[ -n "${text// /}" ]] || text="(no output)"
    printf '%s' "${text:0:300}"
}

# Reads a jobs file and writes one JSON file per config.json it would create (every value of
# its variables, the heredoc of each job), the same way tests/test_benchmarks.py does. Prints
# the paths; any problem goes to stderr with exit status 1.
IFS= read -r -d '' EXTRACT_PY <<'PY' || true
import itertools
import json
import re
import sys
from pathlib import Path

import yaml

path, outdir, crab_dir = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
try:
    doc = yaml.safe_load(path.read_text())
except (OSError, yaml.YAMLError) as error:
    sys.exit(f"cannot read it as YAML: {error}")
if not isinstance(doc, dict) or not isinstance(doc.get("jobs"), list) or not doc["jobs"]:
    sys.exit("it has no 'jobs' list")
top_variables = doc.get("variables") or {}
heredoc = re.compile(r"<<'?JSON'?\n(.*?)\nJSON\n", re.DOTALL)
count = 0
for job in doc["jobs"]:
    preprocess = job.get("preprocess", "") if isinstance(job, dict) else ""
    match = heredoc.search(str(preprocess))
    if not match:
        sys.exit("a job has no config.json heredoc (<<JSON ... JSON) in its preprocess")
    # A job's own `variables:` (the dashboard's "This group") override the top-level ones key by
    # key, the same rule as SbatchMan's: merged_job_vars = {**global, **job} in
    # sbatchman/src/sbatchman/core/launcher.py (line 796).
    variables = {**top_variables, **(job.get("variables") or {})}
    names = list(variables)
    for name in names:
        if not isinstance(variables[name], list):
            variables[name] = [variables[name]]
    for values in itertools.product(*(variables[name] for name in names)):
        text = match.group(1)
        for name, value in zip(names, values):
            text = text.replace("{" + name + "}", str(value))
        text = text.replace("$SBATCHMAN_WD", str(path.parent)).replace("$CRAB_ROOT", crab_dir)
        left = re.findall(r"\{[a-z_]+\}", text)
        if left:
            sys.exit(f"the embedded config still has the unfilled variable {left[0]}")
        try:
            json.loads(text)
        except ValueError as error:
            sys.exit(f"the embedded config is not valid JSON: {error}")
        count += 1
        out = outdir / f"{path.stem}-{count}.json"
        out.write_text(text + "\n")
        print(out)
PY

# check_jobs_file FILE OUTDIR: every config of the jobs file passes `crab validate`.
check_jobs_file() {
    local file="$1" outdir="$2" rel out json count=0 total=0
    local all=() picked=()
    rel="${file#"$ROOT"/}"
    mkdir -p "$outdir"
    if ! out="$("$VENV_BIN/python" -c "$EXTRACT_PY" "$file" "$outdir" "$CRAB_DIR" 2>&1)"; then
        check_fail "jobs file $rel" "$(one_line "$out")"
        return 0
    fi
    while IFS= read -r json; do
        [[ -f "$json" ]] || continue
        all+=("$json")
    done <<<"$out"
    total=${#all[@]}
    if [[ $total -eq 0 ]]; then
        check_fail "jobs file $rel" "no config to validate"
        return 0
    fi
    # Without --full-check only the first and the last combination go through crab validate.
    if [[ $FULL_CHECK -eq 1 || $total -le 2 ]]; then
        picked=("${all[@]}")
    else
        picked=("${all[0]}" "${all[$((total - 1))]}")
    fi
    for json in "${picked[@]}"; do
        count=$((count + 1))
        if ! out="$(CRAB_PATH_WRAPPERS="$ROOT/crab-wrappers" CRAB_ROOT="$CRAB_DIR" "$VENV_BIN/crab" validate "$json" 2>&1)"; then
            check_fail "jobs file $rel" "crab validate: $(one_line "$out")"
            return 0
        fi
    done
    check_ok "jobs file $rel passes crab validate ($count config(s))"
}

# The dry-run launch writes into the SbatchMan project it finds (the configs of the cluster and
# its cache), so it runs in a throw-away copy: the benchmark's real project stays as it is.
CHECK_TMP=""
# The folder the jobs-file checks write into.
CHECK_JOBS_TMP=""

# Removes both folders: exactly what mktemp made, never an empty name.
check_cleanup() {
    if [[ -n "$CHECK_TMP" ]]; then
        rm -rf "$CHECK_TMP"
    fi
    CHECK_TMP=""
    if [[ -n "$CHECK_JOBS_TMP" ]]; then
        rm -rf "$CHECK_JOBS_TMP"
    fi
    CHECK_JOBS_TMP=""
}

# Removes the folders when the script ends or is interrupted, and ends the interrupted run.
check_traps_on() {
    trap check_cleanup EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
}

check_traps_off() {
    trap - EXIT INT TERM
}

# dry_run_launch_in_copy: runs `sbatchman init` and `sbatchman launch -f smoke.yaml --dry-run` in a
# temporary copy that holds the smoke jobs file and links to configs and .local. The jobs file's
# relative "configs:" line reaches configs/clusters.yaml, whose include_variables reaches
# .local/site.yaml. Sets LAUNCH_OUT to the output and returns the status. The copy is removed when
# the launch ends, fails, or the script is interrupted.
dry_run_launch_in_copy() {
    local copy status=0
    LAUNCH_OUT=""
    check_traps_on
    if ! CHECK_TMP="$(mktemp -d "${TMPDIR:-/tmp}/crab-umbrella-check.XXXXXX")"; then
        CHECK_TMP=""
        LAUNCH_OUT="cannot create a temporary folder under ${TMPDIR:-/tmp}"
        status=1
    else
        copy="$CHECK_TMP/benchmarks/blink"
        if LAUNCH_OUT="$(
            export PATH="$VENV_BIN:$PATH" SBATCHMAN_CLUSTER_NAME="$cluster_name" CRAB_PATH_WRAPPERS="$ROOT/crab-wrappers"
            {
                mkdir -p "$copy" &&
                    cp "$SMOKE_DIR/$SMOKE_FILE" "$copy/$SMOKE_FILE" &&
                    ln -s "$ROOT/configs" "$CHECK_TMP/configs" &&
                    ln -s "$ROOT/.local" "$CHECK_TMP/.local" &&
                    cd "$copy" &&
                    "$VENV_BIN/sbatchman" init &&
                    "$VENV_BIN/sbatchman" launch -f "$SMOKE_FILE" --dry-run
            } 2>&1
        )"; then
            status=0
        else
            status=1
        fi
    fi
    check_cleanup
    check_traps_off
    return "$status"
}

check_install() {
    local file rel out found resolved tool problem dir n=0
    echo
    if [[ $DRY_RUN -eq 1 ]]; then
        echo "would check: python 3.11 or newer in the venv"
        echo "would check: sbatchman is installed from the sbatchman/ folder"
        echo "would check: crab resolves inside CRAB/.venv/bin"
        echo "would check: sbatchman resolves inside CRAB/.venv/bin"
        echo "would check: the wrappers folders are not empty"
        for file in "$ROOT"/benchmarks/*/*.yaml; do
            [[ -f "$file" ]] || continue
            echo "would check: jobs file ${file#"$ROOT"/} passes crab validate"
        done
        if [[ "$ROLE" == cluster ]]; then
            echo "would check: sbatchman launch --dry-run on benchmarks/blink/$SMOKE_FILE (submits nothing)"
        fi
        return 0
    fi
    echo "Checking the install (no Slurm job is submitted):"

    # a. Python and SbatchMan in the venv.
    if "$VENV_BIN/python" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
        check_ok "python 3.11 or newer in the venv"
    else
        found="$("$VENV_BIN/python" --version 2>&1 || true)"
        check_fail "python in the venv" "CRAB/.venv/bin/python needs 3.11 or newer, found: $(one_line "$found")"
    fi
    if sbatchman_installed_location; then
        found="$SBATCHMAN_FOUND"
        if [[ "$found" == "$ROOT/sbatchman" ]]; then
            check_ok "sbatchman is installed from the sbatchman/ folder"
        elif [[ -n "$found" ]]; then
            check_fail "sbatchman folder" "pip show sbatchman says 'Editable project location: $found', expected '$ROOT/sbatchman'"
        else
            check_fail "sbatchman folder" "pip show sbatchman has no 'Editable project location:' line, expected '$ROOT/sbatchman'"
        fi
    else
        check_fail "sbatchman folder" "pip show sbatchman failed: $(one_line "$PIP_SHOW_OUT")"
    fi

    # b. The two commands resolve inside the venv once env.sh has put it first on PATH.
    for tool in crab sbatchman; do
        resolved="$(PATH="$VENV_BIN:$PATH" command -v "$tool" || true)"
        if [[ "$resolved" == "$VENV_BIN/$tool" ]]; then
            check_ok "$tool resolves inside CRAB/.venv/bin"
        else
            found="${resolved#"$ROOT"/}"
            check_fail "$tool in the venv" "it resolves to ${found:-nothing}, not CRAB/.venv/bin/$tool"
        fi
    done

    # c. The wrappers: the folder env.sh exports and the link the jobs use.
    problem=""
    for dir in "$ROOT/crab-wrappers" "$CRAB_DIR/wrappers"; do
        if [[ ! -d "$dir" ]]; then
            problem="${dir#"$ROOT"/} is not a folder (run: git submodule update --init)"
        elif ! compgen -G "$dir/*" >/dev/null; then
            problem="${dir#"$ROOT"/} is empty (run: git submodule update --init)"
        fi
        [[ -z "$problem" ]] || break
    done
    if [[ -z "$problem" ]]; then
        check_ok "wrappers folders are not empty"
    else
        check_fail "wrappers folder" "$problem"
    fi

    # d. Every shipped jobs file: its embedded configs pass `crab validate`.
    check_traps_on
    if ! CHECK_JOBS_TMP="$(mktemp -d "${TMPDIR:-/tmp}/crab-umbrella-check-jobs.XXXXXX")"; then
        CHECK_JOBS_TMP=""
        check_fail "jobs files" "cannot create a temporary folder under ${TMPDIR:-/tmp}"
    else
        for file in "$ROOT"/benchmarks/*/*.yaml; do
            [[ -f "$file" ]] || continue
            n=$((n + 1))
            check_jobs_file "$file" "$CHECK_JOBS_TMP/$n"
        done
    fi
    check_cleanup
    check_traps_off

    # e. Cluster only: SbatchMan reads the smoke file and lists its jobs; nothing is submitted.
    if [[ "$ROLE" == cluster ]]; then
        if [[ ! -f "$SMOKE_DIR/$SMOKE_FILE" ]]; then
            check_fail "sbatchman launch --dry-run" "benchmarks/blink/$SMOKE_FILE is missing"
        elif dry_run_launch_in_copy; then
            check_ok "sbatchman launch --dry-run on benchmarks/blink/$SMOKE_FILE (submits nothing)"
        else
            check_fail "sbatchman launch --dry-run on benchmarks/blink/$SMOKE_FILE" "$(one_line "$LAUNCH_OUT")"
        fi
    fi

    if [[ $CHECKS_FAILED -eq 0 ]]; then
        echo "install.sh: all checks passed"
    else
        echo "install.sh: $CHECKS_FAILED check(s) failed"
    fi
}

if [[ $NO_CHECK -eq 0 ]]; then
    check_install
fi

if [[ $DRY_RUN -eq 1 ]]; then
    echo "install.sh finished: role $ROLE (dry run, nothing was changed)"
else
    echo "install.sh finished: role $ROLE"
    echo "Next: source env.sh"
fi

# The self-check's verdict: a failed check, or a sync block that could not be written, makes the
# whole run exit 1.
[[ $CHECKS_FAILED -eq 0 && $SYNC_FAILED -eq 0 ]] || exit 1
