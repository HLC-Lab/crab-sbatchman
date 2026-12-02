# Quantum ESPRESSO benchmarks

Quantum ESPRESSO `pw.x` alone on one to four nodes, against Blink incast noise and next to a Blink all-to-all, and `cp.x` alone. Without `disk_io = 'none'`, `pw.x` leaves about 1.6 GB of wavefunction files in every run folder (measured on Leonardo, one node with 4 GPUs). The input sets it, so a run leaves nothing. Every jobs file also sets `"retain_files": false`, so CRAB removes the folder of every successful run. A failed run keeps its folder for debugging. Launch as in [Launch](../../docs/launch.md) and read as in [Results](../../docs/results.md).

| File | What it is |
|---|---|
| `qe-alone.yaml` | `pw.x` alone on 2 nodes, the reference run (1 job). |
| `qe-scaling.yaml` | `pw.x` alone on 1, 2 and 4 nodes: the strong-scaling run (3 jobs). |
| `qe-noise.yaml` | `pw.x` against Blink incast noise on 4 nodes (1 job, up to 10 runs of each of 6 experiments). |
| `qe-vs-incast-sizes.yaml` | `pw.x` alone, then against Blink incast noise at three message sizes, one experiment per job so the dashboard editor opens it (4 jobs). |
| `qe-vs-a2a.yaml` | `pw.x` and the Blink all-to-all co-running on 4 nodes, both measured, each also alone (1 job). |
| `cp-alone.yaml` | `cp.x` (damped electron dynamics, 250 steps) alone on 1 node, about 20 s per run. It writes a restart folder of about 190 MB per run, which `"retain_files": false` removes (1 job). |
| `qe/` | The `pw.x` and `cp.x` inputs and `get-upf.sh`, which downloads the pseudopotential. |
| `plots.json` | Two starter plots for `sbatchman visualize`. |

## Why 4 nodes

`pw.x` needs 2 nodes for its traffic to cross the network. On 1 node it never leaves the node and the aggressor cannot reach it. The Blink aggressor gets the other 2 nodes. The nodes are exclusive, so nothing else runs there. On shared nodes the noise showed no slowdown. `qe-vs-a2a.yaml` uses the same 4-node split, with QE on 2 nodes and the all-to-all on the other 2. `qe-scaling.yaml` starts at 1 node, where the run never leaves the node: that is the bottom of its scaling curve.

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

## Run QE under srun

The cause: QE asks MPI for full thread support (`MPI_THREAD_MULTIPLE`). The QE module puts the single-thread build of UCX, the network library under Open MPI, on the library path, and that build cannot give it. Open MPI then drops UCX and keeps only a transport that cannot reach the other ranks. The HPC-X `mpirun` is a script that puts the thread-safe build (`ucx/mt`) first, so ranks started by `mpirun` work. To see the reason yourself, run once with `OMPI_MCA_pml=ucx OMPI_MCA_pml_ucx_verbose=100` set: the error reads `UCP worker does not support MPI_THREAD_MULTIPLE`.

To run QE under `srun`, put the thread-safe build first with one more pre-run command, after the module load. CRAB writes the pre-run commands into the same script that starts the launcher, so the setting reaches `srun`:

```bash
module load profile/chem-phys quantum-espresso
crab receipts set qe-v7 --binary "$(command -v pw.x)" --launcher srun --pre-run "module load profile/chem-phys quantum-espresso" --pre-run 'export LD_LIBRARY_PATH=$(dirname $HPCX_MPI_HOME)/ucx/mt/lib:$(dirname $HPCX_MPI_HOME)/ucx/mt/lib/ucx:$LD_LIBRARY_PATH'
```

- Run both lines on the cluster's login node: the module puts `pw.x` on `PATH`, and `--binary` records its full path.
- `--launcher srun` stores `srun` in the receipt, which wins over the `mpirun` the QE wrapper asks for.
- The first `--pre-run` loads the QE module in the job, which sets `HPCX_MPI_HOME`.
- The second `--pre-run` puts `ucx/mt` before the single-thread UCX on the library path. The single quotes keep `$(...)` and `$LD_LIBRARY_PATH` for the job to expand.

On Leonardo, the same `export` line in a Slurm job script, before `srun pw.x`, gave the same total energy as `mpirun`, on 1 node (4 ranks) and on 2 nodes (8 ranks), in about the same time. The same receipt then ran `pw.x` through `crab run` under `srun` on 2 nodes (8 ranks, 3 runs, all converged, 2026-12-02). Do not use `srun --mpi=pmi2`: this Open MPI has no PMI-2 support and stops at start.
