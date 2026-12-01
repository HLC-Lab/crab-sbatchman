# Quantum ESPRESSO input for the QE benchmarks

The jobs files `qe-alone.yaml` and `qe-noise.yaml` (one folder up) run Quantum ESPRESSO `pw.x` on
this input.

| File | What it is |
|---|---|
| `si-scf.in` | A `pw.x` self-consistent-field input for a 128-atom silicon supercell (2x2x4 diamond cells of 10.26 bohr, `ecutwfc = 60`, a 2x2x1 k-point grid). One run took 17 to 19 s on 2 Leonardo nodes with 4 GPUs each (2026-11-10), see [How long a run takes](../README.md#how-long-a-run-takes). `disk_io = 'none'` keeps `pw.x` from writing wavefunction files (about 1.6 GB per run without it, measured on Leonardo). |
| `si-cp.in` | A `cp.x` input on the same 128-atom silicon cell (`ecutwfc = 30`, 250 steps of damped electron dynamics, read by `cp-alone.yaml`). One run takes about 20 s on one Leonardo node with 4 GPUs. `cp.x` writes a restart folder of about 190 MB per run even with `disk_io = 'none'`, so the jobs file sets `"retain_files": false`. |
| `get-upf.sh` | Downloads `Si.pz-vbc.UPF` into this folder and checks its sha256. Run it on the login node before the first launch. |
| `Si.pz-vbc.UPF` | The silicon LDA norm-conserving pseudopotential `si-scf.in` names under `ATOMIC_SPECIES`. It is not in git (`.gitignore` lists it, its licence is unclear): `get-upf.sh` fetches it from the Quantum ESPRESSO pseudopotential library, <https://pseudopotentials.quantum-espresso.org/upf_files/Si.pz-vbc.UPF>. |
| `README.md` | This file. |

Run `get-upf.sh` once on the login node, from the umbrella folder:

```bash
benchmarks/qe/qe/get-upf.sh
```

It prints `saved ... (sha256 ok)`. It stops with exit code 1 and deletes the download when the sha256 differs from the expected one. A second run prints `already there` and changes nothing. Without the file `pw.x` stops at start with an error about the pseudopotential, so run the script before the first `sbatchman launch`.

The jobs files read both through `$SBATCHMAN_WD`, the folder you launch from (`benchmarks/qe`):
`input_file` and `pseudo_dir` point at this folder, so nothing needs copying. The CRAB wrapper rewrites the `outdir`
line of the input into the run folder and the `pseudo_dir` line into the app's `pseudo_dir`, so no run copies the
pseudopotential. The input carries placeholder values for both lines. No download happens on a compute node: the
pseudopotential must already be here, see `get-upf.sh` above.

The app's `args` go to `pw.x` in front of the input: `"args": "-nk 2"` runs `pw.x -nk 2 < input`, and `-nk 2` splits the
k-points into 2 pools. The jobs files leave `args` empty.

Both jobs files use the `crab_qe_<nodes>` config of `.local/configs.yaml` (filled by `install.sh` from `configs/clusters.yaml`), not `crab_run_<nodes>`.
The only QE module on Leonardo is a CUDA build behind the `profile/chem-phys` profile
(`module load profile/chem-phys quantum-espresso`): without a GPU, `pw.x` aborts at start with
`error in Message Passing (mp) module, error code 9100`. `crab_qe_<nodes>` therefore requests 4 GPUs
per node and loads that module. The receipt `crab setup` writes must load the profile too, or
`module load quantum-espresso` finds nothing.

`qe-noise.yaml` also needs a clean module environment in the `pre_run` of the Blink receipt: see "Blink in the same job" in `../README.md`.

The input is sized from the timings in [How long a run takes](../README.md#how-long-a-run-takes). CRAB repeats an
experiment until it converges: at least `minruns` successful runs (10 by default; `qe-noise.yaml` asks for 5) and at most
`maxruns` runs in all (20 by default; `qe-alone.yaml` and `qe-noise.yaml` ask for 10), each experiment within its
`timeout` (1200 s by default; the same two files ask for 300 s). `qe-noise.yaml` runs six experiments in one job under a 30-minute limit, so one run has to stay short.
To make a run longer or shorter, change the supercell, `ecutwfc` (the plane-wave cutoff, in Ry) or the k-point grid on
the `K_POINTS` line, and time it on the cluster. The cutoff alone does not set the time: the number of SCF iterations does too.

Disk: with `disk_io = 'none'` a run leaves nothing but a few KB. The jobs files also set `"retain_files": false`, so CRAB deletes the folder of every successful run. `pw.out` is copied first and kept under `<experiment>/artifacts/run_<n>/app_0/pw.out` (for `cp.x`, `cp.out`); the metrics stay in the results. A failed run keeps its whole folder for debugging.
