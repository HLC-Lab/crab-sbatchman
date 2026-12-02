# Contributing

Send each change to the repository that owns the files.

| You want to add or fix | It belongs in | Where |
|---|---|---|
| A wrapper (the parser of a benchmark's output) or its samples | crab-wrappers | `https://github.com/HLC-Lab/crab-wrappers`, pull request with its template |
| A benchmark's jobs files and plots | this repository | `benchmarks/<benchmark>/` |
| The Slurm configuration of a cluster | this repository | `configs/<cluster>.yaml` and `site/<cluster>.env` |
| A bug or feature in `crab` | CRAB | `https://github.com/HLC-Lab/CRAB` |
| A bug in `sbatchman` | SbatchMan | the SbatchMan repository (`sbatchman/` here is a submodule of it) |

## Add a wrapper

Wrappers live in `crab-wrappers/`, a submodule of this repository. Clone `crab-wrappers` on its own, not through this repository.

1. Write the wrapper and add real samples. Scrub the samples of usernames, accounts and host names.
2. Run the wrapper tests from the `crab-wrappers` clone:

    ```bash
    CRAB_PATH_WRAPPERS="$PWD" crab wrappers test --strict
    ```

3. Open the pull request and fill in its template: where the samples come from and the last lines of the test output.

The output ends with `0 failed` when the wrapper is accepted.

## Add a benchmark folder

A benchmark folder holds everything one benchmark needs to run through SbatchMan:

- One jobs file (`*.yaml`) for each campaign.
- `plots.json`, which `sbatchman visualize` reads.
- `parser.py`, a symbolic link to `../parser.py`.
- `README.md`, which names the binary, its modules and the campaigns.

The folder holds no source code and no binary. The benchmark's own code and build stay wherever you keep them (your repository, a module, a build folder), and the README names where. Adding the benchmark as a git submodule is optional, never required. Only the wrapper (in `crab-wrappers`, or local), the jobs files and the plots are collected.

Copy `benchmarks/blink/` and change it. The installer runs `sbatchman init` in every `benchmarks/*/` folder that holds a jobs file, so no other registration is needed. Jobs files point at the cluster file with `configs: ../../configs/clusters.yaml`.

The tests in `tests/test_benchmarks.py` run `crab validate` on every combination of every jobs file. Add the folder and its jobs files to the lists at the top of that test file.

## Add a configs file

`configs/clusters.yaml` is the one configs file, with one block for each cluster: the Slurm partition, the quality of service, the modules and the `crab` paths. A new cluster is one more block, not one more file. An edit here reaches the cluster with `sbatchman sync`; no reinstall is needed.

1. Add a block at the left margin of `configs/clusters.yaml`. Start from the commented skeleton at the bottom of the file and give the block the name of the cluster.
2. Set `partition` and `qos` to the literals of your site, and keep the `{account}` and `{crab_dir}` placeholders. `./install.sh` writes the account and the `CRAB` path into `.local/site.yaml`, which git ignores and the file includes.
3. Copy `site/leonardo.env` to `site/<cluster>.env`. It holds the account placeholder and comments.
4. Install with `./install.sh --cluster <cluster>`. The installer stops if the block or `site/<cluster>.env` is missing.

A partner who runs another cluster in their own checkout reads [Another cluster](docs/presets.md#another-cluster).

Never write a real account, user name or host name in a tracked file.

This repository does not use CRAB presets. Cluster settings live in the configs file.

## Run the tests

The tests use stubs and need no cluster. From the repository root:

```bash
pip install -e ./CRAB pytest pyyaml
```

```bash
python -m pytest -q
```

The output ends with `passed`. The submodules must be checked out: run `git submodule update --init` when `CRAB/`, `crab-wrappers/` or `sbatchman/` is empty.

## Change the pinned versions

The submodules point at fixed CRAB, crab-wrappers and SbatchMan versions. Do not change them in a pull request. The maintainer updates them, as [RELEASING.md](RELEASING.md) describes.

The upstream SbatchMan repository has no `LICENSE` file on GitHub, and its metadata says MIT.
