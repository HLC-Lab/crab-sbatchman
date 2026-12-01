# Run a benchmark

Run a benchmark that is already supported, Blink first, from registering it to finding its results. Quantum ESPRESSO (`benchmarks/qe`) has its own short block, [Register and launch Quantum ESPRESSO](#register-and-launch-quantum-espresso), because its `crab setup` answers differ. Run every step on the cluster login node. [Results](results.md) then copies the results to your laptop. To launch the jobs files of several benchmarks in one run, SbatchMan has `sbatchman campaign`: the [Glossary](glossary.md) says what it takes.

## Before you start

- You installed the umbrella on the cluster, as in [Install](install.md#install-on-the-cluster). The installer saved your Slurm account, so no step here asks for it. If you do not remember the account name, [Install](install.md#install-on-the-cluster) shows how to look it up: `saldo -b` on Leonardo, `sacctmgr show assoc user=$USER format=account` elsewhere.
- You told SbatchMan where the cluster is, as in [Connect](connect.md). Launching needs no connection. Copying the results does.
- You edit files such as a jobs file or a wrapper on your laptop? Run `sbatchman sync` there after each edit, then launch here: [Send your edits to the cluster](connect.md#send-your-edits-to-the-cluster) sets it up.
- You ran `source env.sh` in this shell. Run it again in every new shell, and in every shell after each `./install.sh`: the installer rewrites `env.sh`.

## Register Blink

Register a benchmark once on each cluster. The wizard writes a receipt, a small file that records where the binary is and which modules it needs. Jobs read it. Any benchmark that `crab setup` offers registers the same way.

```bash
crab setup
```

1. Choose "Install or configure a supported benchmark".
2. Tick the Blink Suite and untick the others.
3. At the strategy prompt, type `4` for "Download and compile from source layout". Enter picks `1`, auto-detect, which does not build Blink. For a binary that is already built, type `2` for "Provide explicit manual path layout" and give its path.
4. At the module prompt, type the Leonardo line. It loads the modules of `crab_run_{nodes}` in `configs/clusters.yaml`, plus CUDA and CMake for the build. CRAB saves it in the receipt, so jobs load the same modules.

   ```text
   module load gcc/12.2.0 openmpi/4.1.6--gcc--12.2.0-cuda-12.2 cuda/12.2 cmake/3.27.9
   ```

5. At the GPU backend prompt, type `cuda`. CRAB's own documentation checked this answer with that module line on Leonardo. Enter picks `auto`.

On another cluster, change the module answer. At the module prompt type `module load` and the modules of your site: a compiler, an MPI that puts `mpicc` and `mpirun` on `PATH`, and CMake. Leave out the CUDA module on a cluster without GPUs. This line and the `modules` of `crab_run_{nodes}` in your configs file are two settings, and CRAB does not compare them. The configs file's modules load in the job script before CRAB starts, and must put `mpirun` on `PATH`. The receipt's line loads again in front of each app. Use the same compiler and MPI in both, as Leonardo's two lines do. The receipt line can also hold what only the build needs, such as CMake. If `cmake` or `mpicc` is missing, or the module line fails, the wizard says why, waits for Enter and ends without building. Its last panel still says the setup is complete. Run `crab setup` again from step 1. For the GPU question you can type `off` on a cluster without GPUs: it builds Blink for the CPU only, even if a CUDA toolkit is loaded. Enter (`auto`) works too: it gives a CPU-only build when CMake finds no CUDA or HIP toolkit. To find module names, see [Check the limits of your site](presets.md#check-the-limits-of-your-site).

The wizard clones and builds Blink and prints the build log. Then run `crab list-benchmarks`. A good result prints `Installed benchmarks (1):` and the line `blink  (source)`.

## Register and launch Quantum ESPRESSO

Quantum ESPRESSO (QE) lives in `benchmarks/qe`. Start with two of its jobs files: `qe-alone.yaml` runs `pw.x` on 2 nodes, `cp-alone.yaml` runs `cp.x` on 1 node. Register it once on each cluster, like Blink, but with other answers. The wizard here finds QE through the cluster's module system and builds nothing.

1. Download the pseudopotential once, on the login node. It is not in git, and compute nodes have no internet.

   ```bash
   benchmarks/qe/qe/get-upf.sh
   ```

2. Start the wizard.

   ```bash
   crab setup
   ```

3. Choose "Install or configure a supported benchmark", then tick Quantum ESPRESSO v7 and untick the others.
4. At the strategy prompt, type `3`, the option that maps QE through the cluster's Environment Module system. Enter would pick `1`, auto-detect.
5. At the module prompt, type the Leonardo line. CRAB saves it in the receipt, so every job loads the same modules.

   ```text
   module load profile/chem-phys quantum-espresso
   ```

   On another cluster, type `module load` and the name of your site's QE module. [Check the limits of your site](presets.md#check-the-limits-of-your-site) says how to find it.
6. At the executable prompt, press Enter. It picks `pw.x`. The `cp.x` jobs find `cp.x` in the same folder.

Then check the receipt:

```bash
crab list-benchmarks
grep launcher CRAB/local/receipts/qe-v7.json
```

The first command lists the receipts. The second prints the launcher the receipt sets. A good result lists `qe-v7  (module)` and prints a line with `"launcher_override": "mpirun"`. QE needs `mpirun`: the QE module of Leonardo uses an Open MPI that aborts in `MPI_Init` under `srun`. The wizard stores `mpirun` for QE, and so does `crab receipts set` for `qe-v7` when you give no `--launcher`. The QE wrapper also asks for `mpirun`. A `launcher_override` in the receipt or a `"launcher"` option in an experiment wins over the wrapper. The wizard ends with `All receipt setups have been synchronised successfully`, and its log has a `saved ... (sha256 ok)` line.

Launch from the QE folder. `cd` moves into it, because each benchmark folder is one SbatchMan project. `--dry-run` prints the jobs without submitting them. `-f` names the jobs file.

```bash
cd benchmarks/qe
sbatchman launch -f qe-alone.yaml --dry-run
sbatchman launch -f qe-alone.yaml
sbatchman launch -f cp-alone.yaml
```

The dry run prints `Would generate crab_qe_2 / qe-alone-2n` and ends with `This was a dry-run. No job has run.` Like the smoke test's, it also prints `Submitted successfully 1 jobs.`, which is wrong: nothing is submitted. The first dry run also prints ten lines that start with a check mark and end with `saved`, one for each node count of the configs file: that is normal. A real launch prints `Submitted crab_qe_2 / qe-alone-2n`, and the `cp-alone.yaml` launch prints a `Submitted` line for `cp-alone-1n`. Follow the jobs with `sbatchman status`, as in [Follow the jobs](#follow-the-jobs).

QE's input sets `disk_io = 'none'`, so a run leaves no wavefunction files (without it, about 1.6 GB per run). The jobs files also remove the folder of each successful run, and keep the wrapper's output file (`pw.out` or `cp.out`) as an artifact. A failed run keeps its whole folder for debugging. `qe-noise.yaml` runs QE next to Blink and needs more setup: `benchmarks/qe/README.md` has it.

## Launch the smoke test

`smoke.yaml` is the jobs file of the smoke test: one all-to-all alone on 2 nodes. The configs file sets a 30-minute limit. Run it first. It shows that the project, the configs file and CRAB's worker all work. Each benchmark folder is one SbatchMan project: run the commands of this section and the next ones in `benchmarks/blink`. For your own benchmark, run the same commands in its folder with your jobs file.

1. See the jobs without submitting them.

   ```bash
   cd benchmarks/blink
   sbatchman launch -f smoke.yaml --dry-run
   ```

   The command prints `Would generate crab_run_2 / a2a-smoke-2` for the job. It then also prints `Submitted successfully 1 jobs.`, which is wrong: nothing is submitted, as its last line `This was a dry-run. No job has run.` says. Confirm with `squeue --me`.

2. Launch the job.

   ```bash
   sbatchman launch -f smoke.yaml
   ```

   A good result prints `Submitted crab_run_2 / a2a-smoke-2` and ends with `Submitted successfully 1 jobs.` Read the number: a failed `sbatch` prints `Failed to submit job:` and the exit code stays 0.

## Follow the jobs

```bash
sbatchman status
```

The table lists the Slurm job id, cluster, status, config, tag, category and command of each job. It asks Slurm again every 90 seconds. Press `r` to ask now, Enter on a job to read its `stdout.log` and `stderr.log`, and `q` to quit. The status is `QUEUED` (waiting in the Slurm queue), `RUNNING`, `COMPLETED` (the job's command exited with 0: the good result), `FAILED` (it exited with another code), `CHECK_FAIL` (the job's check command failed), `FAILED_SUBMISSION` (Slurm refused the job), `CANCELLED` or `TIMEOUT` (the job reached its time limit).

## Run a job again

SbatchMan refuses a job whose cluster, config and tag match a job already in the project, archived and failed jobs included. The launch prints `Skipping job:` and `Submitted successfully 0 jobs`. Change the tag to get a new job: the earlier data stays under the earlier tag.

1. In the jobs file, add a suffix to the `tag` and to the `"name"` in the JSON of `preprocess`. Keep the two equal. In `smoke.yaml`, change `tag: a2a-smoke-{nodes}` to `tag: a2a-smoke-{nodes}-r2`, and `"name": "a2a-smoke-{nodes}"` to `"name": "a2a-smoke-{nodes}-r2"`.
2. Launch the file again.

   ```bash
   sbatchman launch -f smoke.yaml
   ```

To submit an unchanged job again, add `--force`. The run gets a new timestamp folder next to the earlier one.

```bash
sbatchman launch -f smoke.yaml --force
```

## Cancel a job

SbatchMan has no cancel command. Read the job id in `sbatchman status`, then run the Slurm command:

```bash
scancel <job-id>
```

`crab cancel <job-id>` also cancels a Slurm job: it runs `scancel` for an id of digits only.

## Find the results

Each job writes to this folder of the benchmark folder:

```text
SbatchMan/experiments/<cluster>/<config>/<tag>/<timestamp>/
```

It holds the job's `stdout.log` and `stderr.log`, and one folder for each experiment. A finished job has a `data_app_0.csv` with rows in its experiment folder. The plots come from `sbatchman visualize` (port 8765) on your laptop, not from `crab web`.

Next: [Results](results.md).
