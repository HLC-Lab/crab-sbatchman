# Connect the laptop to the cluster

The cluster is registered in two places, because two tools use it. The dashboard keeps its own cluster profile: it browses the wrappers on the cluster and writes jobs files there. It does not launch jobs or show their state; SbatchMan does that on the cluster. SbatchMan reads `remotes-config.toml` and uses it to copy the results to your laptop; the dashboard does not write that file.

Both need the same three values: the address you ssh to, your username there and the port. Replace `<login-host>` with the address and `<your-user>` with the username. Both also need a name for the cluster, a label you choose. The examples use `leonardo`. Install the umbrella on the cluster and on your laptop first, as in [Install](install.md).
Two more placeholders name the umbrella folder, the `crab-sbatchman` folder that `git clone` made. `<umbrella-dir>` is its full path on the cluster. `<laptop-dir>` is its full path on your laptop. To print a full path, run `pwd` inside the folder, on the machine it belongs to. Do not use a relative path: SbatchMan reads a relative local path from the folder where you run the command. A path that starts with `~` is fine.

## Add the cluster in crab web

1. In the umbrella folder (`crab-sbatchman`), run `source env.sh`: the `crab` command lives in its virtual environment. Then start the dashboard on your laptop, not on the cluster, from the shell that holds your ssh agent. It finds the agent through `SSH_AUTH_SOCK`.

   ```bash
   source env.sh
   crab web
   ```

   The command keeps running in that terminal; stop it with Ctrl-C. It prints `[*] CRAB web dashboard → http://127.0.0.1:8899  (Ctrl-C to stop)` and tries to open your browser. If no browser opens, open `http://127.0.0.1:8899` yourself. The dashboard answers only on your own machine, but it has no login: on a computer shared with other people, anyone logged in there could use the cluster connections it holds. Run it on a computer that only you use.

   To check without a browser, run `curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8899/` in a second terminal while `crab web` runs. A good result is `200`. This proves only that the dashboard page answers. The API behind it needs the session token of the page you opened, so a `curl` to an address that starts `/api/` answers `auth_required`.

2. Open **Remotes** and press **+ Add cluster**.
3. Fill in the fields.

   | Field | Value |
   |---|---|
   | Name | your cluster name, for example `leonardo` |
   | Transport | `ssh` |
   | Host, User | `<login-host>`, `<your-user>` |
   | Port | `22` |
   | Auth | agent (ssh-agent / cert) |
   | Host key | strict (for rotating login nodes, see [Known limits](reference.md#known-limits)) |
   | Install dir | `<umbrella-dir>` |
   | Crab command | Empty |

   The Name is only a label that the dashboard keeps for this profile. The dashboard also uses it as the name of the profile's folder on your laptop, so use only letters, digits, `.`, `_` and `-`, and not `local`. Nothing on the cluster and nothing in SbatchMan reads it.

4. Press **Save**.
5. Press **Connect** next to the cluster. The dot turns green and the button says **Disconnect**.

![The Add cluster form filled in, before Save](img/add-cluster.png)

If Connect says no SSH key is loaded in your agent, log in the way you do for the cluster, for example with `ssh-add`, in the shell that runs `crab web`. Then start `crab web` again.
Host key `strict` checks your `~/.ssh/known_hosts`. Run `ssh <login-host>` once first, so the file holds the host key.

Do not press **Install CRAB** for this cluster: the umbrella already installed it.
If a profile with that name exists, the form says so under Name and Save stays off: pick another name.

## Add the cluster to SbatchMan

The laptop install can write this file for you, with the block of the next section as well: see [Send your edits to the cluster](#send-your-edits-to-the-cluster). To write it by hand, save this as `remotes-config.toml` in the SbatchMan config folder on your laptop, or add it to the file if it exists. The folder is `~/.config/sbatchman/` on Linux and `~/Library/Application Support/sbatchman/` on macOS. Make it first when it does not exist: run `mkdir -p ~/.config/sbatchman` on Linux, or `mkdir -p ~/Library/Application\ Support/sbatchman` on macOS (the backslash keeps the space in the name). No output is a good result.

```toml
[[clusters]]
name = "leonardo"
host = "<login-host>"
port = 22
user = "<your-user>"
```

The `name` here is a label too. If your cluster name is not `leonardo`, replace `leonardo` in this block with it. [Results](results.md#fetch-and-plot) shows the same block. SbatchMan matches the `-c` value against it on its copy commands, such as `sbatchman fetch -c leonardo`, and prints it in the headers of their output. It need not equal the dashboard name. The `SBATCHMAN_CLUSTER_NAME` setting that names the cluster in the configs file on the cluster is a separate matter, described in [Configs file](presets.md#another-cluster).
If `remotes-config.toml` already holds old `[[clusters]]` blocks, `sbatchman fetch` fetches every one of them, the stale ones too. In the config folder, run `mkdir -p archive && mv remotes-config.toml archive/` to move the old file into an `archive` folder (`mkdir -p` makes the folder, `mv` moves the file), then save the new block as a new file. Or comment the stale blocks out with `#`. To add or fix a block without editing the file, run `sbatchman remotes-config`: it opens a text interface that edits the same file.

[Results](results.md#fetch-and-plot) tells you to add `fetch_dirs` lines under this block and a `[global]` section to the same file, and shows the finished file. Keep this block: Results adds no second one.

## Send your edits to the cluster

Edit the umbrella folder on your laptop, run `sbatchman sync`, then launch on the cluster. `./install.sh --role laptop` asks if you want the sync block shown here added to `remotes-config.toml`: answer yes, then give the cluster name, its address, your user name and the umbrella folder on the cluster (`<umbrella-dir>`). The installer first saves a copy of the file next to it (the name ends with the date and the time) and puts the copy back if the result is not valid TOML. To skip the question, or to answer it with flags, see [Reference](reference.md#installsh). With flags, quote the folder, `--sync-remote '~/crab-sbatchman'`: unquoted, your laptop's shell turns `~` into your laptop's home folder before the installer sees it. The installer asks only at a terminal, and writes no block when rsync is missing.

```toml
[[clusters.sync_dirs]]
alias = "umbrella"
local = "<laptop-dir>"
remote = "<umbrella-dir>"
excludes = [".git", "CRAB/.venv", ".local", "CRAB/local/receipts", "benchmarks/*/SbatchMan", "env.sh", "site/local.env", ".wheelhouse", "__pycache__", "*.egg-info"]
```

The block sits under the `[[clusters]]` block of your cluster, with your real paths. The `excludes` keep what belongs to one machine where it is: `.git`, the virtual environment, `.local`, the receipts, each benchmark's `SbatchMan` folder, and `env.sh` and `site/local.env`, which differ on each machine. rsync must be installed on the laptop and on the cluster (`command -v rsync` prints its path). Without it SbatchMan copies with sftp, which ignores the folder excludes and `--dry-run`. In a shell where you ran `source env.sh` and that holds your ssh agent, run `sbatchman sync --dry-run`: it lists the files it would copy and copies none. Then run `sbatchman sync`: it copies them.
A good result prints `✓ umbrella done`. A line `✗ umbrella failed (rsync exit N)` means the copy failed although the command exits with 0: see [Troubleshooting](troubleshooting.md#results). The sync only adds and updates: `--update` skips a file that is newer on the cluster, and nothing is deleted there. Never pass `-b sftp` for the umbrella: that backend matches an exclude by file name only, so the folder patterns do nothing and it would copy `CRAB/.venv`, `CRAB/local/receipts`, `site/local.env` and the `SbatchMan` folders over the cluster's. SbatchMan's own default excludes in `[global]` also apply to the sync (`bin`, `build`, `target`, `results`, `plots`, `SbatchMan`, `.venv`, `.vscode`, matched by name at any depth, when SbatchMan created the file): a benchmark folder with one of these names is not copied. Edit `common_excludes` and `sync_excludes` under `[global]` to change that.

Next: [Run a benchmark](launch.md).
