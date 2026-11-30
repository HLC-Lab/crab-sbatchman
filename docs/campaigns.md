# Write the jobs file

A jobs file is the YAML file that SbatchMan launches: which jobs to run, on how many nodes, and what each job runs. Write it by hand on the cluster login node, or in the `crab web` dashboard on your laptop. Both give the same file. A file you write by hand on your laptop reaches the cluster with `sbatchman sync`: edit on the laptop, run `sbatchman sync`, launch on the cluster ([Send your edits to the cluster](connect.md#send-your-edits-to-the-cluster)).

## Before you start

- The umbrella installed on the cluster (see [Install](install.md)), with `source env.sh` run in your shell.
- A benchmark you can run: Blink or Quantum ESPRESSO (see [Run a benchmark](launch.md)) or your own (see [Wrap and register your benchmark](benchmarks.md)).

The jobs file names a SbatchMan config, which holds the modules and the GPUs of its jobs. If neither `crab_run_{nodes}` (CPU) nor `crab_qe_{nodes}` (4 GPUs per node) fits your application, add a config first: [Add your config](presets.md#add-your-config).

## By hand

### Save the file

Make the folder `benchmarks/<benchmark>`. It sits two levels under the umbrella root, because the file loads `../../.local/configs.yaml`. Save this file in it as `<job>.yaml`. It is `benchmarks/blink/smoke.yaml` without the comments.

```yaml
configs: ../../.local/configs.yaml
variables:
  nodes:
    - 2
jobs:
  - config: crab_run_{nodes}
    tag: a2a-smoke-{nodes}
    preprocess: |
      mkdir -p "$SBATCHMAN_JOB_DIR"
      cat > "$SBATCHMAN_JOB_DIR/config.json" <<'JSON'
      {
        "schema_version": 2,
        "global_options": {"numnodes": "{nodes}", "ppn": "4", "name": "a2a-smoke-{nodes}"},
        "experiments": {
          "run": {
            "apps": {
              "0": {"path": "blink/alltoall/alltoall_b.py", "args": "-msgsize 1048576 -iter 100",
                    "collect": true, "start": "0", "end": ""}
            }
          }
        }
      }
      JSON
    command: crab worker --workdir "$SBATCHMAN_JOB_DIR"
```

For the toy `myapp` of [Wrap and register your benchmark](benchmarks.md), use `myapp` as `<benchmark>` and save this as `benchmarks/<benchmark>/smoke.yaml`. The toy takes no flags, so `"args"` is empty:

```yaml
configs: ../../.local/configs.yaml
variables:
  nodes:
    - 2
jobs:
  - config: crab_run_{nodes}
    tag: myapp-smoke-{nodes}
    preprocess: |
      mkdir -p "$SBATCHMAN_JOB_DIR"
      cat > "$SBATCHMAN_JOB_DIR/config.json" <<'JSON'
      {
        "schema_version": 2,
        "global_options": {"numnodes": "{nodes}", "ppn": "2", "name": "myapp-smoke-{nodes}"},
        "experiments": {
          "run": {
            "apps": {
              "0": {"path": "myapp/myapp.py", "args": "", "collect": true, "start": "0", "end": ""}
            }
          }
        }
      }
      JSON
    command: crab worker --workdir "$SBATCHMAN_JOB_DIR"
```

`nodes` 2 with `"ppn"` 2 start the 4 ranks of the toy's `ranks=4`. The toy prints from one rank only, so a run gives the 3 rows of its `expected.json`. A program that printed on every rank would give the toy wrapper many more rows, 12 for 4 ranks, because the wrapper reads the lines of all ranks in one output.

For your own application, change `myapp` to the name of your benchmark in `tag` and `"name"` (they stay equal), and to your wrapper in `"path"`. Change `"args"` to your flags, and `nodes` and `"ppn"` to values that your config allows. [Change the keys](#change-the-keys) explains each.

### Change the keys

Change the keys of the jobs file you need:

| Key | Meaning |
|---|---|
| `variables` | SbatchMan runs one job per value. Write `{nodes}` where the value goes. |
| `config` | The name of a config in the configs file. Include every variable that has several values, as the config's `name` does, or configs overwrite one another ([Fields of a config](presets.md#fields-of-a-config)). |
| `tag` | The job name and its result folder. Keep it equal to `"name"` in the JSON. |

Change the keys of the CRAB JSON you need. [The commented template](https://github.com/HLC-Lab/crab-sbatchman/blob/main/templates/jobs-template.yaml) says what to change in each.

| Key | Meaning |
|---|---|
| `"schema_version"` | The format of the file. Keep `2`. |
| `"global_options"` | The settings of the whole job: `"numnodes"`, `"ppn"` and `"name"`. |
| `"numnodes"` | The nodes of the job, from `{nodes}`. Stay within the config's `nodes`. |
| `"ppn"` | The ranks per node of each app. Stay within the config's `tasks_per_node`. |
| `"name"` | The name of the run. Keep it equal to `tag`. |
| `"experiments"` | One entry per experiment. They run one after another, in sorted name order. |
| `"apps"` | The applications of an experiment, keyed `"0"`, `"1"` and so on. They run together in every run. |
| `"path"` | The wrapper of the app, such as `myapp/myapp.py` for the wrapper of [Wrap and register your benchmark](benchmarks.md). |
| `"args"` | The command-line flags of the app. |
| `"collect"` | `true` stores the app's metrics, `false` skips them. Use `false` for noise apps. |
| `"start"` | The delay in seconds before the app starts, or `"s0"` to start when app 0 has finished. |
| `"end"` | `""` waits for the app to finish, `"f"` stops it when the other apps have finished. |

Write the heredoc marker quoted (`<<'JSON'`) so the shell leaves the JSON as it is. Write `$SBATCHMAN_JOB_DIR` for the job folder: SbatchMan does not replace `{EXP_DIR}` there. To co-run applications, add apps `"1"`, `"2"` with a `partition`, as in `benchmarks/blink/blink-noise.yaml`.

### Check the file

Only the installer validates the CRAB JSON in a jobs file. It runs `sbatchman init` in the new folder. Then, for each `benchmarks/*/*.yaml` file, it fills in the `variables`, takes the JSON out of the `<<JSON` heredoc and runs `crab validate` on it. It checks the first and the last combination of the variables, and `--full-check` checks them all. A wrong `"path"` or invalid JSON fails there. It does not catch a misspelled key, or a `config`, `tag` or `nodes` value that your config does not have: the dry run on the cluster catches the `config` and `nodes` values. Do not run `crab validate` on the jobs file yourself: the command reads a CRAB JSON file, and fails on the YAML with `not valid JSON`.

On a laptop, run the installer with the laptop role. A bare `./install.sh` there installs the cluster role (see [Another cluster](presets.md#another-cluster)):

```bash
./install.sh --role laptop --no-sync 2>&1 | grep -E 'jobs file|install.sh:'
```

`--no-sync` keeps this check free of the sync block question and its note. The command runs in the umbrella folder and prints one line for each jobs file and the verdict. A good result has `OK jobs file benchmarks/<benchmark>/<job>.yaml passes crab validate` for your file and ends with `install.sh: all checks passed`. A failure prints `FAIL jobs file` with the reason. The `grep` hides other errors and the exit code: without the line `install.sh: all checks passed`, run the command again without the `grep`.

On the cluster, run `./install.sh` for the same check. Run it for a new benchmark folder even if you do not need the check: it runs `sbatchman init` in every folder of `benchmarks/` that holds a `.yaml` file, and a folder becomes a SbatchMan project only then. Save the jobs file first. Without the project, `sbatchman launch` stops with `Error: SbatchMan root not found. Please run 'sbatchman init' or specify a directory.` Then check what SbatchMan would submit, without submitting anything:

```bash
cd benchmarks/<benchmark> && sbatchman launch -f <job>.yaml --dry-run
```

Run the dry run on the cluster only. On a laptop it stops with `Configuration file ../../.local/configs.yaml does NOT exist`, because only the cluster install writes that file.

## In the dashboard

The dashboard writes the same file into a benchmark folder of the umbrella on the cluster, and keeps a copy on your laptop. It does not launch the jobs. Each field writes a key of [the tables](#change-the-keys), whose rows say what the key means.

1. In `crab web` on your laptop, connect the cluster as in [Connect](connect.md#add-the-cluster-in-crab-web), then open **SbatchMan**.
2. Type the campaign name in the field next to **Save**. The file is that name in lower case with dashes, such as `myapp-scaling.yaml`.
3. Under **Write to cluster**, pick the cluster. In **Benchmark folder**, pick a folder of `benchmarks/`, or type a new name to make one. Empty uses the first folder.
4. In **Group**, fill **Tag**, **SbatchMan config**, **Nodes** and **Processes per node**. They write `tag`, `config`, `"numnodes"` and `"ppn"`. The config field suggests the names in `.local/configs.yaml`, the one name the installer writes ([Another cluster](presets.md#another-cluster)).
5. In the **Variables** card, press **+ Add variable** under **This group**, give a name and comma-separated values. They write `variables`. A variable that every group shares is edited once, under **Shared variables** in **Jobs file settings**: each group lists it read-only, and **Replace for this group** copies it into the group's own list.
6. Under **Experiment**, press **+ Add app**, then **Choose wrapper…**, pick a wrapper and write its args. They write `"path"` and `"args"`. The app's **collect metrics**, **Starts** and **Ends** write `"collect"`, `"start"` and `"end"`. **+ Add attribute** sets a key the wrapper reads. Press **+** beside **Groups** for another group.
7. Press **Write files**. If a problem count shows beside it, press the count to see what blocks the write. The page then shows the path it wrote.
8. On the cluster, follow [Check the file](#check-the-file). If the page said `New folder`, the `./install.sh` run is required: it makes the folder a SbatchMan project.

![The SbatchMan page with a campaign ready to write](img/dashboard-campaign.png)
![The write panel and the notice after a write into a new folder](img/dashboard-written.png)

The file starts with `configs: ../../.local/configs.yaml`, for every cluster (see [Another cluster](presets.md#another-cluster)). Fill **Configs file** under **Jobs file settings** only to name another configs file. The same card has two checkboxes, both checked: **Keep run files** and **Save app output**. Unchecking one writes `"retain_files": false` or `"save_app_output": false` into every group. The QE examples set `"retain_files": false`, so uncheck **Keep run files** for a QE campaign. A group with a shell variable such as `$CRAB_ROOT` in a wrapper attribute gets an unquoted `<<JSON` heredoc, so the shell expands it.

Next: [Run a benchmark](launch.md).
