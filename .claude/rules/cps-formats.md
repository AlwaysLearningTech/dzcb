---
paths:
  - "src/dzcb/anytone.py"
  - "tests/test_anytone.py"
---

# Anytone CPS formats

- Source of truth: CSVs exported by the CPS itself. The maintainer's exports are in `~/Library/CloudStorage/OneDrive-Personal/Documents/Radio/Codeplugs/Anytone */`.
- Match column names exactly, including CPS typos and spacing (`Longtitude`, `"Zone Hide "` with a trailing space, `Exclude channel from roaming` vs `Exclude Channel From Roaming`).
- Defaults: numeric flags are `"0"`/`"1"` where the export uses them, not `Off`/`On`.
- Write the TX color code column (`TxCC` 878, `txcc` 890, `TXCC` 578 1.22) from the channel's color code for digital channels.
- 578 1.22 renames `Contact*` to `Contact/TG*` and `Color Code` to `Rx Color Code`, and uses the 878's 10-column talkgroup file.
- `GPSRoaming.CSV` always has 32 rows. The 578 1.22 and 890 use 16 and fill the rest with `255` / `255.00` / `33488895`; the 878 uses 32 and marks empty rows with zone `255`.
- Filenames differ per model: 578 `ContactTalkGroups.CSV`; 890 `DMRTalkGroups.CSV` and `DMRZone.CSV`.
- Frequency ranges: 578 includes 220 MHz; 878 and 890 are 2 m / 70 cm only.
