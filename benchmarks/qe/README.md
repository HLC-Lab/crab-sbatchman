# Quantum ESPRESSO benchmarks

Quantum ESPRESSO `pw.x` alone on one to four nodes, against Blink incast noise and next to a Blink all-to-all, and `cp.x` alone. Without `disk_io = 'none'`, `pw.x` leaves about 1.6 GB of wavefunction files in every run folder (measured on Leonardo, one node with 4 GPUs). The input sets it, so a run leaves nothing. Every jobs file also sets `"retain_files": false`, so CRAB removes the folder of every successful run. A failed run keeps its folder for debugging. Launch as in [Launch](../../docs/launch.md) and read as in [Results](../../docs/results.md).

| File | What it is |
|---|---|
| `qe-alone.yaml` | `pw.x` alone on 2 nodes, the reference run (1 job). |
| `qe-scaling.yaml` | `pw.x` alone on 1, 2 and 4 nodes: the strong-scaling run (3 jobs). |
| `qe-noise.yaml` | `pw.x` against Blink incast noise on 4 nodes (1 job). |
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

Slurm may ignore it on a topology without switch tiers. After the job, check which nodes it got:

```bash
sacct -j <job id> -X -o JobID,NodeList
```

The pseudopotential is not in git. Before the first launch, download it once on the login node (compute nodes have no internet):

```bash
benchmarks/qe/qe/get-upf.sh
```

A good result prints `saved ... (sha256 ok)`, or `already there` on a second run. Then check the jobs:

```bash
cd benchmarks/qe && sbatchman launch -f qe-alone.yaml --dry-run
```
