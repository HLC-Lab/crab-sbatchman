# Releasing

How the maintainer moves the pinned CRAB, crab-wrappers and SbatchMan versions of this repository. Run the steps in order and stop at the first failure.

## Release CRAB and the wrappers

1. In the CRAB repository, on `develop`, set `__version__` in `src/crab/__init__.py` to X.Y.Z and commit it. Run `make verify-full`: it must end with `[verify-full] all green`.
2. Merge `develop` into `sbatchman`. Merge, never rebase.

   ```bash
   git checkout sbatchman && git merge -m 'chore: merge develop into sbatchman' develop
   ```

   A conflict appears only in `src/crab/web/static/`, where asset names carry a hash. Run `npm run build` in `src/crab/webui`, add that folder and commit the merge. Run `make verify-full` on `sbatchman` too.
3. In the crab-wrappers repository, run `CRAB_PATH_WRAPPERS="$PWD" crab wrappers test --strict`. The last line must say `0 failed`.
4. Write the release notes in a file with `Breaking`, `Added`, `Changed` and `Fixed` headings. Create annotated tags from it with `git tag -a <tag> -F notes.md --cleanup=verbatim`, because git drops lines that start with `#` otherwise: `vX.Y.Z` on `develop`, `vX.Y.Z+sbatchman` on `sbatchman`, and `vX.Y.Z` in crab-wrappers.
5. Before any push, scan the commits and the diff of each branch for user names, host names, account names, personal addresses and AI trailers. This command lists trailers:

   ```bash
   git log origin/sbatchman..sbatchman --format=%B | grep -i -E 'co-authored-by|generated with'
   ```

6. Push the branches and tags, then wait until CI is green on every ref.
7. Advance `master`, the default branch of CRAB, to the release commit: `git push origin vX.Y.Z^{commit}:refs/heads/master`.
8. Create a GitHub release from each tag with `gh release create <tag> --verify-tag --notes-file <notes>`, so the latest release shown on each repository is the new one. In CRAB that is `vX.Y.Z`, not the `+sbatchman` one.

## Pin the new versions here

1. Check out the two tags in the submodules, then read the result.

   ```bash
   git -C CRAB fetch --tags && git -C CRAB checkout vX.Y.Z+sbatchman
   git -C crab-wrappers fetch --tags && git -C crab-wrappers checkout vX.Y.Z
   git submodule status
   git add CRAB crab-wrappers sbatchman
   ```

   Stage the gitlinks before step 2: the script and the tests read the pinned commits from the index. `git status` must show nothing for `sbatchman`: the SbatchMan pin only moves as [Move the SbatchMan pin](#move-the-sbatchman-pin) says.

2. Run `python tests/pins.py --write`. It rewrites the CRAB tag in the docs links and the SbatchMan version from `sbatchman/pyproject.toml`. Read what changed with `git diff`.
3. Run `pip install pytest pyyaml`, then `python -m pytest -q` from the repository root, without a sandbox. It must end with `passed`.
4. Commit `CRAB`, `crab-wrappers` and the changed docs as `chore: pin CRAB to vX.Y.Z+sbatchman`.
5. Tag that commit `vX.Y.Z` with `git tag -a vX.Y.Z -m 'CRAB vX.Y.Z'`, so the three matching versions have one name, then push the branch and the tag.
6. Wait for the `macos.yml` run that the push starts. If none started, run `gh workflow run macos.yml`.

## Move the SbatchMan pin

The pin of SbatchMan is a commit of the `sbatchman/` submodule, not a version number. The upstream version stays the same from one commit to the next, so only the commit tells them apart. The installer installs that folder as it is (`pip install -e`).

1. Pick the commit. This takes the tip of the branch named in `.gitmodules`:

   ```bash
   git submodule update --remote sbatchman
   ```

   To pin another commit instead, run `git -C sbatchman fetch && git -C sbatchman checkout <commit>`. When upstream tags a release on the Python package index, pin the commit of that tag. Then stage the new commit and read it:

   ```bash
   git add sbatchman
   git submodule status sbatchman
   ```

2. Pin the same commit in CRAB, because CRAB's tests must run against the SbatchMan that this repository installs. In the CRAB repository, on the `sbatchman` branch, change the line that names `sbatchman` in the `dev` extra of `pyproject.toml` to `sbatchman @ git+https://github.com/LorenzoPichetti/SbatchMan.git@<full commit>`, commit it as `chore: pin SbatchMan to <short commit>` and run `make verify-full`. Do this before the CRAB release that this repository pins next: [Release CRAB and the wrappers](#release-crab-and-the-wrappers) has the steps.
3. Run `python tests/pins.py --write`. It rewrites the SbatchMan version in the docs when `sbatchman/pyproject.toml` changed. Read what changed with `git diff`.
4. Run `python -m pytest -q` from the repository root, without a sandbox. It must end with `passed`. A real install on a cluster is the better check: `./install.sh` must end with `all checks passed`.
5. Commit the gitlink and the changed docs:

   ```bash
   git commit -m 'chore: pin SbatchMan to <short commit>'
   ```
