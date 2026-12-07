## What and why

## How it was checked

- [ ] `python -m pytest plant/tests twin/tests eval/tests live/tests energy/tests -q` passes
- [ ] The tests of each changed package pass from its folder (api, correlation, scada, vplc: `python -m pytest tests`)
- [ ] The console tests pass when the console changed (`node --test tests/<file>.test.mjs` in `dashboard/`)
- [ ] `python scripts/check_commit.py --staged` passes
- [ ] `README.md` or the deploy instructions are updated where the behavior changed

## Data and credentials

- [ ] No data, documents, binaries, credentials or personal paths
