# dzcb (AlwaysLearningTech fork)

DMR Zone Channel Builder. This fork's working branch is `kd7dgf/0.4.1`: upstream 0.4.1 (`mycodeplug/dzcb`, active again) plus the features not upstream yet: GPS roaming, digital contacts, Anytone FM/airband/zone defaults/channel overrides, quoted CSVs, and JSON codeplugs. When upstream takes one, prefer its reviewed version in the next merge. Changes meant for upstream go in small, single-topic branches off `upstream/main`. Open an upstream pull request only for a completed feature: working, tested (on the radio or in its CPS where the output is for one), documented, and with nothing left to confirm. Until then it stays on the fork.

## Commands

- Setup: `python3 -m venv .venv && .venv/bin/pip install -e . pytest`
- Tests: `.venv/bin/python -m pytest -q` (all must pass; `tests/test_integration.py` compares full output trees)
- Try it on the codeplug: `cd ../kd7dgf-codeplug && OUTPUT=/tmp/cp ../dzcb/.venv/bin/python input/generate_all.py`

## Map

- `k7abd.py` reads K7ABD CSVs into `model.Codeplug`; `model.py` holds filtering, ordering and talkgroup expansion.
- `repeaterbook.py`: website Custom CSV exports, proximity/exclusive/route zones, leads, GPS roaming points. The API is off in code (`REPEATERBOOK_API_APPROVED`) until RepeaterBook approves dzcb; never turn it on here.
- `anytone.py`: per-model CPS CSV field tables (`SUPPORTED_RADIOS`), GPSRoaming.CSV.
- `anytone_json.py`: CPS JSON codeplugs from the CSVs plus a radio's settings; `settings`, `build` and `check` commands.
- `chirp.py`: CHIRP CSVs per radio from a layout CSV (`output_chirp` recipe option), and the reader for RepeaterBook's GMRS export.
- `uvpro.py`: BTECH UV-Pro channel group CSVs (`output_uvpro` recipe option): 30 rows a file, six groups, analog only.
- `contacts.py`: RadioID contact lists with FCC names.
- `brandmeister.py`: talkgroup ID → name lookup for Anytone talkgroup metadata.
- `recipe.py`: `CodeplugRecipe`, the public entry point used by codeplug repos.

## Rules

- New or changed CPS formats: copy column names and default values from a real CPS export (see `.claude/rules/cps-formats.md`) and add the exact header string to `tests/test_anytone.py`.
- Never embed a RepeaterBook token; it comes from the environment.
- Legacy formats (`578_1_11`, `868_1_39`, `878_1_21`) match upstream except that every field is quoted, as CPS quotes them; the integration test enforces it.
- Network lookups must degrade gracefully: log a warning and continue, never fail the build.
