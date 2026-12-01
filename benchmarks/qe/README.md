# Quantum ESPRESSO benchmarks

Quantum ESPRESSO `pw.x` alone and against Blink incast noise, and `cp.x` alone. Without `disk_io = 'none'`, `pw.x` leaves about 1.6 GB of wavefunction files in every run folder (measured on Leonardo, one node with 4 GPUs). The input sets it, so a run leaves nothing. Every jobs file also sets `"retain_files": false`, so CRAB removes the folder of every successful run. A failed run keeps its folder for debugging. Launch as in [Launch](../../docs/launch.md) and read as in [Results](../../docs/results.md).

| File | What it is |
|---|---|
| `qe-alone.yaml` | `pw.x` alone on 2 nodes, the reference run (1 job). |
| `qe-noise.yaml` | `pw.x` against Blink incast noise on 4 nodes (1 job, up to 10 runs of each of 6 experiments). |
| `cp-alone.yaml` | `cp.x` (damped electron dynamics, 250 steps) alone on 1 node, about 20 s per run. It writes a restart folder of about 190 MB per run, which `"retain_files": false` removes (1 job). |
| `qe/` | The `pw.x` and `cp.x` inputs and `get-upf.sh`, which downloads the pseudopotential. |
| `plots.json` | Two starter plots for `sbatchman visualize`. |

## Why 4 nodes

`pw.x` needs 2 nodes for its traffic to cross the network. On 1 node it never leaves the node and the aggressor cannot reach it. The Blink aggressor gets the other 2 nodes. The nodes are exclusive, so nothing else runs there. On shared nodes the noise showed no slowdown.

Ask Slurm to put the 4 nodes under one switch by exporting this variable in front of the launch (SbatchMan has no setting for it, and `sbatch` reads it like `--switches`):

```bash
SBATCH_REQ_SWITCH=1 sbatchman launch -f qe-noise.yaml
```

Without it the 4 nodes can be far apart in the network, and the noise may not show: a run without it on 2026-12-01 got far-apart nodes and no measurable slowdown from the aggressors. The variable is a request, and Slurm may ignore it, for example on a topology without switch tiers. After the job, check which nodes it got:

```bash
sacct -j <job id> -X -o JobID,NodeList
```

## Blink in the same job

`qe-noise.yaml` runs QE and Blink in one job. They come from different module stacks, and the second app inherits the modules of the first. So the `pre_run` of the Blink receipt, `CRAB/local/receipts/blink.json`, starts with `module purge` and then loads the modules of [Register Blink](../../docs/launch.md#register-blink), without CMake, which only the build needs:

```json
"pre_run": ["module purge", "module load gcc/12.2.0 openmpi/4.1.6--gcc--12.2.0-cuda-12.2 cuda/12.2"]
```

A run on 2026-12-01 with QE first and Blink second worked with this `pre_run`. No run without the `module purge` was tested: the need for it comes from [Apps built with different module stacks](../../docs/benchmarks.md#apps-built-with-different-module-stacks), not from a measurement here.

## How long a run takes

`pw.x` with `si-scf.in` (`ecutwfc = 60`) took 17 to 19 s per run on 2 nodes (2026-11-10). On 2026-12-01, on 2 nodes (8 ranks, 4 A100 GPUs per node), a run took 12.4 s at `ecutwfc = 40` (16 SCF iterations) and 11.1 s at `ecutwfc = 50` (11 iterations). The time follows the number of SCF iterations, not only the cutoff. Time a run on your cluster before you size a campaign. `qe/README.md` explains how to make a run longer or shorter.

## Before the first launch

The pseudopotential is not in git. Download it once on the login node (compute nodes have no internet):

```bash
benchmarks/qe/qe/get-upf.sh
```

A good result prints `saved ... (sha256 ok)`, or `already there` on a second run. Run it before the first launch: without the file `pw.x` stops with an error about the pseudopotential and every experiment fails.

QE needs `mpirun` as its launcher, and the QE wrappers set it. A `launcher_override` in the receipt or a `"launcher"` option in an experiment wins over the wrapper. `grep launcher CRAB/local/receipts/qe-v7.json` prints `"launcher_override": "mpirun"` for a receipt made by `crab setup`. Then check the jobs:

```bash
cd benchmarks/qe && sbatchman launch -f qe-alone.yaml --dry-run
```
