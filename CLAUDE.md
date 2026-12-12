# dzcb (AlwaysLearningTech fork)

DMR Zone Channel Builder. This fork's working branch is `kd7dgf/0.3.11`; upstream is `mycodeplug/dzcb` (dormant since Jan 2024). Changes meant for upstream go in small, single-topic branches off `upstream/main`.

## Commands

- Setup: `python3 -m venv .venv && .venv/bin/pip install -e . pytest`
- Tests: `.venv/bin/python -m pytest -q` (all must pass; `tests/test_integration.py` compares full output trees)
- Try it on the codeplug: `cd ../kd7dgf-codeplug && OUTPUT=/tmp/cp ../dzcb/.venv/bin/python input/generate_all.py`

## Map

- `k7abd.py` reads K7ABD CSVs into `model.Codeplug`; `model.py` holds filtering, ordering and talkgroup expansion.
- `repeaterbook.py`: authenticated export API (`DZCB_REPEATERBOOK_TOKEN`, `DZCB_REPEATERBOOK_UA`), `state_id` FIPS queries, proximity/exclusive zones, GPS roaming points.
- `anytone.py`: per-model CPS CSV field tables (`SUPPORTED_RADIOS`), GPSRoaming.CSV.
- `brandmeister.py`: talkgroup ID → name lookup for Anytone talkgroup metadata.
- `recipe.py`: `CodeplugRecipe`, the public entry point used by codeplug repos.

## Rules

- New or changed CPS formats: copy column names and default values from a real CPS export (see `.claude/rules/cps-formats.md`) and add the exact header string to `tests/test_anytone.py`.
- Never embed a RepeaterBook token or contact email; both come from the environment. Don't lengthen the RepeaterBook cache beyond the build session.
- Keep legacy formats (`578_1_11`, `868_1_39`, `878_1_21`) byte-identical to upstream; the integration test enforces it.
- Network lookups must degrade gracefully: log a warning and continue, never fail the build.
