# Connect the laptop to the cluster

SbatchMan needs to know where the cluster is. It uses the address to copy your edits to the cluster (`sbatchman sync`) and to copy the results back to your laptop (`sbatchman fetch`). It reads the address from `remotes-config.toml` on your laptop. The dashboard opens no connection of its own: it reads and writes the umbrella folder on your laptop, and its **Sync now** button runs `sbatchman sync` with this file ([Write the jobs file](campaigns.md#in-the-dashboard)).

SbatchMan needs three values: the address you ssh to, your username there and the port. Replace `<login-host>` with the address and `<your-user>` with the username. It also needs a name for the cluster, a label you choose. The examples use `leonardo`. Install the umbrella on the cluster and on your laptop first, as in [Install](install.md).
Two more placeholders name the umbrella folder, the `crab-sbatchman` folder that `git clone` made. `<umbrella-dir>` is its full path on the cluster. `<laptop-dir>` is its full path on your laptop. To print a full path, run `pwd` inside the folder, on the machine it belongs to. Do not use a relative path: SbatchMan reads a relative local path from the folder where you run the command. A path that starts with `~` is fine.

## Add the cluster to SbatchMan

The laptop install can write this file for you, with the block of the next section as well: see [Send your edits to the cluster](#send-your-edits-to-the-cluster). To write it by hand, save this as `remotes-config.toml` in the SbatchMan config folder on your laptop, or add it to the file if it exists. The folder is `~/.config/sbatchman/` on Linux and `~/Library/Application Support/sbatchman/` on macOS. Make it first when it does not exist: run `mkdir -p ~/.config/sbatchman` on Linux, or `mkdir -p ~/Library/Application\ Support/sbatchman` on macOS (the backslash keeps the space in the name). No output is a good result.

```toml
[[clusters]]
name = "leonardo"
host = "<login-host>"
port = 22
user = "<your-user>"
```

The `name` here is a label too. If your cluster name is not `leonardo`, replace `leonardo` in this block with it. [Results](results.md#fetch-and-plot) shows the same block. SbatchMan matches the `-c` value against it on its copy commands, such as `sbatchman fetch -c leonardo`, and prints it in the headers of their output. The `SBATCHMAN_CLUSTER_NAME` setting that names the cluster in the configs file on the cluster is a separate matter, described in [Configs file](presets.md#another-cluster).
If `remotes-config.toml` already holds old `[[clusters]]` blocks, `sbatchman fetch` fetches every one of them, the stale ones too. In the config folder, run `mkdir -p archive && mv remotes-config.toml archive/` to move the old file into an `archive` folder (`mkdir -p` makes the folder, `mv` moves the file), then save the new block as a new file. Or comment the stale blocks out with `#`. To add or fix a block without editing the file, run `sbatchman remotes-config`: it opens a text interface that edits the same file.

[Results](results.md#fetch-and-plot) tells you to add `fetch_dirs` lines under this block and a `[global]` section to the same file, and shows the finished file. Keep this block: Results adds no second one.

## Send your edits to the cluster

Edit the umbrella folder on your laptop, run `sbatchman sync` (or press **Sync now** in the dashboard), then launch on the cluster. `./install.sh --role laptop` asks if you want the sync block shown here added to `remotes-config.toml`: answer yes, then give the cluster name, its address, your user name and the umbrella folder on the cluster (`<umbrella-dir>`). The installer first saves a copy of the file next to it (the name ends with the date and the time) and puts the copy back if the result is not valid TOML. To skip the question, or to answer it with flags, see [Reference](reference.md#installsh). With flags, quote the folder, `--sync-remote '~/crab-sbatchman'`: unquoted, your laptop's shell turns `~` into your laptop's home folder before the installer sees it. The installer asks only at a terminal, and writes no block when rsync is missing.

```toml
[[clusters.sync_dirs]]
alias = "umbrella"
local = "<laptop-dir>"
remote = "<umbrella-dir>"
excludes = [".git", "CRAB/.venv", ".local", "CRAB/local/receipts", "benchmarks/*/SbatchMan", "env.sh", "site/local.env", ".wheelhouse", "__pycache__", "*.egg-info"]
```

The block sits under the `[[clusters]]` block of your cluster, with your real paths. The `excludes` keep what belongs to one machine where it is: `.git`, the virtual environment, `.local` (the site values, `.local/site.yaml`), the receipts, each benchmark's `SbatchMan` folder, and `env.sh` and `site/local.env`, which differ on each machine. rsync must be installed on the laptop and on the cluster (`command -v rsync` prints its path). Without it SbatchMan copies with sftp, which ignores the folder excludes and `--dry-run`. In a shell where you ran `source env.sh` and that holds your ssh agent, run `sbatchman sync --dry-run`: it lists the files it would copy and copies none. Then run `sbatchman sync`: it copies them.
A good result prints `✓ umbrella done`. A line `✗ umbrella failed (rsync exit N)` means the copy failed although the command exits with 0: see [Troubleshooting](troubleshooting.md#results). The sync only adds and updates, and nothing is deleted on the cluster. `--update` skips a file that is newer on the cluster, silently: the run still prints `✓ umbrella done`. So clone the umbrella on the cluster first and edit on the laptop after: a file you edited before the clone existed is older than the clone's copy and does not arrive. If a change did not arrive, run `touch benchmarks/<benchmark>/smoke.yaml` (the changed file) on the laptop and `sbatchman sync` again. Never pass `-b sftp` for the umbrella: that backend matches an exclude by file name only, so the folder patterns do nothing and it would copy `CRAB/.venv`, `CRAB/local/receipts`, `site/local.env` and the `SbatchMan` folders over the cluster's. The `excludes` of the block shown here name no `results` folder. Only a `remotes-config.toml` that SbatchMan created holds default excludes in `[global]` (`common_excludes`: `.git`, `.venv`, `.vscode`, `__pycache__`, `build`, `target`, `bin`; `sync_excludes`: `SbatchMan`, `results`, `plots`; matched by name at any depth): a benchmark folder with one of these names is not copied. A file that the installer created has only `transfer_backend` under `[global]`, so it copies a folder named `results` or `bin`. Edit `common_excludes` and `sync_excludes` under `[global]` to change that.

If `remotes-config.toml` already has a sync block named `umbrella` for your cluster, the installer adds no second one. When the block's `local` folder is this clone, it prints `left as it is` and changes nothing. When `local` is another clone, `sbatchman sync` would keep pushing that other clone, so the installer prints a warning that names both folders and the command that replaces the block, and changes nothing. **Sync now** in the dashboard stays off in that case too, because the sync would push the other clone. Run that command to replace it, for example `./install.sh --role laptop --sync-cluster leonardo --sync-remote '~/crab-sbatchman' --replace-sync`. `--replace-sync` rewrites only that block, in place, and saves a copy of the file first as `remotes-config.toml.bak-YYYYMMDD-HHMMSS` next to it; the installer prints the copy's name. At a terminal the installer asks `Replace it? [y/N]` instead (Enter means no). If the file has two `umbrella` blocks for the cluster, the installer stops and leaves the file: edit it by hand.

Next: [Run a benchmark](launch.md).
