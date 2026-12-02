# Reference

Look up the options of `install.sh`, what `env.sh` sets, the files of the repo and the known limits.

## `install.sh`

```bash
./install.sh [--role cluster|laptop] [--cluster NAME] [--account NAME] [--skip-account-check] [--no-check] [--full-check] [--dry-run] [--offline] [--sync-cluster NAME --sync-remote PATH [--sync-host HOST] [--sync-user USER] [--sync-port N] | --no-sync] [-h|--help]
```

| Flag | Meaning |
|---|---|
| `--role ROLE` | `cluster` (default): CRAB, SbatchMan and the site values the configs file includes. `laptop`: CRAB with the web dashboard and SbatchMan with its plots and its fetch and sync commands. |
| `--cluster NAME` | The cluster this install is for (cluster role). It picks `site/NAME.env`, the block `NAME` in `configs/clusters.yaml` and the `SBATCHMAN_CLUSTER_NAME` that `env.sh` exports. Letters, digits, `_`, `.` and `-`. The installer saves the name in `site/local.env` (like the account), so later runs need no flag. Without the flag it takes the `SBATCHMAN_CLUSTER_NAME` of your shell, then the one in `site/local.env`, then `leonardo`. |
| `--account NAME` | Slurm account to charge, saved in `site/local.env` (cluster role). Letters, digits, `_`, `.` and `-`. The installer resolves and checks it first: with `sacctmgr` on `PATH`, a name that is not one of your Slurm accounts stops the run before anything is installed. |
| `--skip-account-check` | Do not look the account up with `sacctmgr`. The name is still checked for allowed characters. |
| `--no-check` | Skip the self-check at the end. The check prints one `OK` or `FAIL` line per item and submits no Slurm job. |
| `--full-check` | In the self-check, run `crab validate` on every variable combination of each jobs file. Without it the check runs the first and the last combination only. |
| `--dry-run` | Print every command and file write, run and write nothing. |
| `--offline` | Use no network: every `pip` call reads wheels only from the folder in the environment variable `WHEELHOUSE` (default `.wheelhouse` in the umbrella folder). The installer stops if that folder is missing. Fill it on a machine with network, then copy the folder over. Run this in the umbrella folder: `pip download -d .wheelhouse setuptools pandas typer textual rich PyYAML platformdirs paramiko tomli_w`. `setuptools` builds the editable install of `sbatchman/`, and the other names are the packages SbatchMan needs. For the laptop role add `pysqlite3 matplotlib seaborn numpy`. CRAB needs its own packages too: `CRAB/pyproject.toml` lists them. |
| `--sync-cluster NAME` | Laptop role only. Add a sync block for the umbrella folder to the `[[clusters]]` block `NAME` of SbatchMan's `remotes-config.toml`, so `sbatchman sync` can push your edits to the cluster. The installer backs the file up first, next to it (the name ends with the date and the time), and puts the backup back if the result does not parse. It creates the cluster block when the file has none. A block with the alias `umbrella` for the same folder is left as it is. One for another folder is also left as it is, with a warning, unless you pass `--replace-sync`. The cluster role refuses the flag. |
| `--replace-sync` | Laptop role only, with `--sync-cluster`. Replace an existing `umbrella` sync block that points at another clone of the umbrella with one for this clone. Only that block changes, in place, after a backup of the file next to it (`remotes-config.toml.bak-YYYYMMDD-HHMMSS`). Without the flag the installer warns and, at a terminal, asks `Replace it? [y/N]`. See [Send your edits to the cluster](connect.md#send-your-edits-to-the-cluster). |
| `--sync-remote PATH` | The umbrella folder on the cluster, for example `--sync-remote '~/crab-sbatchman'`. Keep the quotes: without them your shell turns `~` into your home folder on the laptop, and the installer warns when the value starts with it. Needed with `--sync-cluster`. |
| `--sync-host HOST`, `--sync-user USER`, `--sync-port N` | The login address, the user name there and the ssh port (default `22`). Used only to create a cluster block that the file does not have yet. |
| `--no-sync` | Laptop role only. Write no sync block and do not ask. Without `--sync-cluster` and `--no-sync`, the laptop install asks at a terminal (Enter means yes), then for the cluster name (default `leonardo`), the address, your user name, the ssh port and the umbrella folder on the cluster. It asks only when stdin and stderr are both a terminal: with a pipe or a script it prints a note and writes nothing. Without rsync on `PATH` it writes no block either and says so: SbatchMan would copy with sftp, which ignores the folder excludes. |
| `-h`, `--help` | Print the usage and exit. |

SbatchMan comes from the `sbatchman/` folder of the umbrella, not from the package index (an editable install, version `2.0.4`). The installer runs `pip install -e` on that folder every time. The cluster role installs it as it is. The laptop role adds the extras `visualization` (the plots) and `ssh` (`sbatchman fetch`, `sync` and `remotes-config`).

| Exit code | Meaning |
|---|---|
| 0 | Done, and every check passed or was skipped. |
| 1 | An environment problem (Python older than 3.11, CRAB or the configs file missing, an unknown placeholder or an angle-bracket token), an account that `sacctmgr` does not list for you, or a failed check. |
| 2 | A bad argument, a bad value, or no Slurm account. |

## Environment

`env.sh` holds no absolute path: it finds its own folder when sourced, in bash and in zsh. What it sets depends on the role.

| Setting | Role | Value |
|---|---|---|
| `PYTHONPATH`, `PYTHONHOME` | both | Unset. |
| Virtual environment | both | `CRAB/.venv`, activated. |
| `CRAB_PATH_WRAPPERS` | both | The `crab-wrappers/` folder of the umbrella. |
| `SBATCHMAN_CLUSTER_NAME` | cluster | The cluster name of the install (`--cluster`), `leonardo` when none is given. |
| `CRAB_UMBRELLA_ROOT` | both | The absolute path of the umbrella folder. |
| `CRAB_WEB_PORT` | laptop | `8899`, or the value already set in the shell. |

It ends by printing the paths of `crab` and `sbatchman`.

`install.sh` reads `site/NAME.env` for the cluster name `NAME`, then `site/local.env`, so a variable in `site/local.env` wins. A missing `site/NAME.env` stops the install. The cluster name itself comes from `--cluster` (saved in `site/local.env` by the installer), never from `site/NAME.env`. The installer writes the account and the path of `CRAB/` into `.local/site.yaml`, which `configs/clusters.yaml` includes.

| File | In git | Holds |
|---|---|---|
| `site/leonardo.env` | yes | `SLURM_ACCOUNT` (the placeholder `<YOUR_ACCOUNT>`) and comments. The partition and the QOS are literals in the `leonardo` block of `configs/clusters.yaml`. It holds no cluster name. |
| `site/local.env` | no | Your `SLURM_ACCOUNT` and the `SBATCHMAN_CLUSTER_NAME` the installer saves when you pass `--cluster`. |

## Files

`no` means a maintainer changes the file, `generated` means `install.sh` or SbatchMan writes it.

| Path | Holds | You can change it |
|---|---|---|
| `install.sh` | The installer. | no |
| `env.sh` | The environment for your role. | generated |
| `benchmarks/` | One folder per benchmark: jobs files, parser, plots. | yes |
| `benchmarks/<benchmark>/SbatchMan/` | The SbatchMan project of the benchmark: records and results. | generated |
| `configs/` | The SbatchMan configs file (`clusters.yaml`), one block for each cluster. Every jobs file loads it. | yes |
| `site/leonardo.env` | Shared site settings. | no |
| `site/local.env` | Your site settings. | yes |
| `templates/` | Commented templates of jobs files and the CRAB configs they write. | no |
| `docs/` | The documentation pages. | no |
| `mkdocs.yml` | The documentation site settings. | no |
| `tests/` | The checks that keep the installer and the docs true. | no |
| `CRAB/` | The CRAB submodule, pinned. | no |
| `CRAB/.venv/`, `CRAB/wrappers` | The virtual environment and the link to `crab-wrappers/`. | generated |
| `sbatchman/` | The SbatchMan submodule, pinned to one commit. The installer installs SbatchMan from this folder. | no |
| `crab-wrappers/` | The wrappers submodule, pinned. | no, except a shared wrapper that goes to the crab-wrappers repository |
| `.local/` | The site values, `.local/site.yaml`: your account and the path of `CRAB/`. | generated |

## Known limits

- Login nodes can rotate. A fetch lands on whichever node answers.
- `sbatchman sync` and `sbatchman fetch` use ssh, which checks the host key against `~/.ssh/known_hosts`. A login address
  that rotates over several nodes shows a different key on each node, so `known_hosts` needs all of them. Collect them
  once on your laptop:

  ```bash
  # Ask the login address for its keys 10 times; sort -u keeps one copy of each key.
  for i in $(seq 10); do ssh-keyscan <login-host>; done | sort -u >> ~/.ssh/known_hosts
  ```

- `sbatchman visualize` listens on the fixed port 8765.
- The umbrella pins CRAB and the wrappers to commits. `crab update` does not apply: it stops with a message. Update the umbrella instead, as [Update](install.md#update) describes.
- A Python virtual environment is not relocatable. After you move the umbrella folder, run `./install.sh` again.
