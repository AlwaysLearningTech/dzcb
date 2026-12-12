---
paths:
  - "src/dzcb/anytone.py"
  - "tests/test_anytone.py"
---

# Anytone CPS formats

- Source of truth: CSVs exported by the CPS itself. The maintainer's exports are in `~/Library/CloudStorage/OneDrive-Personal/Documents/Radio/Codeplugs/Anytone */`.
- Match column names exactly, including CPS typos and spacing (`Longtitude`, `"Zone Hide "` with a trailing space, `Exclude channel from roaming` vs `Exclude Channel From Roaming`).
- Defaults: numeric flags are `"0"`/`"1"` where the export uses them, not `Off`/`On`.
- Write the TX color code column (`TxCC` / `txcc`) from the channel's color code for digital channels.
- Filenames differ per model: 578 `ContactTalkGroups.CSV`; 890 `DMRTalkGroups.CSV` and `DMRZone.CSV`.
- Frequency ranges: 578 includes 220 MHz; 878 and 890 are 2 m / 70 cm only.
