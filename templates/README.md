# Templates

This folder holds two SbatchMan jobs files for apps run by CRAB. Every key has a comment that
says what it does and what to change, and the CRAB JSON each writes is embedded in the
`preprocess` script, with a comment block that describes each JSON key.

| File | What it is |
|---|---|
| `jobs-template.yaml` | One app alone on 2 nodes (1 job). |
| `jobs-noise-template.yaml` | Your app against Blink incast noise on 4 nodes: the same app alone, then next to the aggressor (1 job). |

To use either, copy it into a benchmark folder, for example `benchmarks/<app>/`, rename it, edit
the lines marked `Change:` (the node counts, the tag, the wrapper `path` and its `args`), and check
it from that folder with `sbatchman launch -f <file>.yaml --dry-run`. The copy's `configs:` line
needs `../../configs/clusters.yaml` there: in `templates/` it points one level up.

As shipped both run Blink and pass `crab validate` unedited, so the shape is a safe reference for
your own app. `tests/test_templates.py` keeps them valid.

The folder is a stub for partners: nothing reads it, and deleting it breaks nothing.
