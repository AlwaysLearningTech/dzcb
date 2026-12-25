"""
Anytone CPS 1.06 JSON codeplugs. Encodings were taken from 890 CPS 1.06
exports of one codeplug in both CSV and JSON; the rows here are made up.
"""
import csv
import json
import shutil

import attr
import pytest

import dzcb.anytone
import dzcb.contacts
from dzcb import anytone_json
from dzcb.anytone_json import read_json_records, write_json_records

SETTINGS = [{"Beep": "0", "Work_Zone1": "3"}]


def vfo(channel_id, name, rx, keys=anytone_json.CHANNEL_KEYS):
    """A VFO channel with every field of the model, as exports have them."""
    record = {key: "0" for key in keys}
    record.update({"ID": channel_id, "Name": name, "RX_Fre": rx})
    return record


VFOS = [vfo("4001", "Channel VFO A", "430.125"), vfo("4002", "Channel VFO B", "145.125")]


@pytest.fixture
def base_dir(tmp_path):
    base = tmp_path / "base"
    base.mkdir()
    (base / "1_06-JSON.LSTJ").write_bytes(b"ChannelDadas.json\r\noption.json\r\n")
    write_json_records(base / "option.json", SETTINGS)
    write_json_records(base / "ChannelDadas.json", VFOS)
    (base / "PrivateContacts.json").write_bytes(b"")
    return base


@pytest.fixture
def csv_dir(complex_codeplug, tmp_path):
    dzcb.anytone.Codeplug_to_anytone_csv(
        complex_codeplug,
        tmp_path / "csv",
        models=["890_1_05"],
        gps_roaming=[("Z_A", 47 + 36.5 / 60, -(122 + 19.75 / 60), 80467)],
    )
    return tmp_path / "csv" / "890_1_05"


@pytest.fixture
def json_dir(csv_dir, base_dir, tmp_path):
    return anytone_json.csv_to_anytone_json(csv_dir, base_dir, tmp_path / "json")


def test_file_format(tmp_path):
    path = tmp_path / "t.json"
    write_json_records(path, [{"ID": "1", "Name": "Zone 1"}, {"ID": "2", "Name": "Zone 2"}])
    assert path.read_bytes() == (
        b'[\r\n{"ID":"1","Name":"Zone 1"}\r\n{"ID":"2","Name":"Zone 2"}\r\n]\r\n'
    )
    assert read_json_records(path)[1] == {"ID": "2", "Name": "Zone 2"}
    write_json_records(path, [])
    assert path.read_bytes() == b""
    assert read_json_records(path) == []


@pytest.mark.parametrize(
    "value,expected",
    (
        ("Off", ("0", "0", "0")),
        ("103.5", ("1", "14", "0")),
        ("131.8", ("1", "21", "0")),
        ("250.3", ("1", "49", "0")),
        ("D023N", ("2", "0", "19")),
        ("D172", ("2", "0", "122")),
        ("D245N", ("2", "0", "165")),
    ),
)
def test_encode_tone(value, expected):
    assert anytone_json.encode_tone(value, "tone") == expected


@pytest.mark.parametrize("value", ("D023I", "123.4"))
def test_encode_tone_unsupported(value):
    with pytest.raises(anytone_json.UnsupportedValue):
        anytone_json.encode_tone(value, "tone")


def test_settings_copied_unchanged(json_dir, base_dir):
    for name in ("option.json", "1_06-JSON.LSTJ", "PrivateContacts.json"):
        assert (json_dir / name).read_bytes() == (base_dir / name).read_bytes()


def test_channels(json_dir, csv_dir):
    rows = anytone_json.read_csv(csv_dir / "Channel.CSV")
    channels = read_json_records(json_dir / "ChannelDadas.json")
    assert [c["ID"] for c in channels[-2:]] == ["4001", "4002"]  # VFOs from the base
    channels = channels[:-2]
    assert len(channels) == len(rows)
    for row, ch in zip(rows, channels):
        assert list(ch) == list(anytone_json.CHANNEL_KEYS)
        assert ch["Name"] == row["Channel Name"]
        assert float(ch["RX_Fre"]) == float(row["Receive Frequency"])
        rx, tx = float(row["Receive Frequency"]), float(row["Transmit Frequency"])
        if rx == tx:
            assert ch["Dup"] == "0" and float(ch["Offset_Fre"]) == rx
        else:
            assert ch["Dup"] == ("1" if tx > rx else "2")
            assert float(ch["Offset_Fre"]) == pytest.approx(abs(tx - rx))
        assert ch["Type"] == {"A-Analog": "0", "D-Digital": "1"}[row["Channel Type"]]


def test_references_are_positions(json_dir, csv_dir):
    channels = read_json_records(json_dir / "ChannelDadas.json")
    talkgroups = read_json_records(json_dir / "Contacts.json")
    rows = anytone_json.read_csv(csv_dir / "Channel.CSV")
    digital = [
        (r, c)
        for r, c in zip(rows, channels)
        if r["Channel Type"] == "D-Digital" and r["Contact/Talk Group"]
    ]
    assert digital
    for row, ch in digital:
        assert talkgroups[int(ch["Call_ID"])]["Name"] == row["Contact/Talk Group"]

    zones = read_json_records(json_dir / "zones.json")
    members = read_json_records(json_dir / "zoness.json")
    zone_rows = anytone_json.read_csv(csv_dir / "DMRZone.CSV")
    for zone, row in zip(zones, zone_rows):
        names = [channels[int(m["CH_Index"])]["Name"] for m in members if m["zoneId"] == zone["ID"]]
        assert names == row["Zone Channel Member"].split("|")
        assert channels[int(zone["CurWorkCH"])]["Name"] == row["A Channel"]
        assert zone["CH_Count"] == str(len(names))


def test_scanlists_padded(json_dir, csv_dir):
    scan_rows = anytone_json.read_csv(csv_dir / "ScanList.CSV")
    slots = read_json_records(json_dir / "ScanList_ChannelList2_CH_Index.json")
    assert len(slots) == anytone_json.SCANLIST_SLOTS * len(scan_rows)
    first = [s["CH_Index"] for s in slots if s["ScanList_id"] == "1"]
    n = len(scan_rows[0]["Scan Channel Member"].split("|"))
    assert "-1" not in first[:n] and set(first[n:]) <= {"-1"}
    settings = read_json_records(json_dir / "ScanList_ScanSetting.json")[0]
    assert settings["Scn_LookBackTimeA"] == "15" and settings["Scn_DwellTime"] == "29"


def test_gps_roaming(json_dir):
    rows = read_json_records(json_dir / "STR_ZONE_BARS.json")
    assert rows[0] == {
        "OnOff": "1",
        "Zone": rows[0]["Zone"],
        "LatiDegree": "47",
        "LatiMinInt": "36",
        "LatiMinMark": "50",
        "LatiKind": "0",
        "LongtiDegree": "122",
        "LongtiMinInt": "19",
        "LongtiMinMark": "75",
        "LongtiKind": "1",
        "Radius": "65535",
    }
    assert len(rows) == 1 + anytone_json.GPS_ROAMING_FILLER_ROWS
    assert rows[-1] == anytone_json.GPS_ROAMING_FILLER


def test_text_fields_cut_to_16(tmp_path):
    row = {
        "No.": "1", "Radio ID": "3027", "Callsign": "", "Name": "BC 1", "City": "",
        "State": "", "Country": "Canada", "Remarks": "BM: British Columbia",
        "Call Type": "Group Call", "Call Alert": "None",
    }
    assert anytone_json.talkgroup_to_json(row)["Remarks"] == "BM: British Colu"


def test_unsupported_value_writes_nothing(csv_dir, base_dir, tmp_path):
    path = csv_dir / "Channel.CSV"
    path.write_text(path.read_text().replace('"A-Analog"', '"A+D TX A"', 1))
    with pytest.raises(anytone_json.UnsupportedValue):
        anytone_json.csv_to_anytone_json(csv_dir, base_dir, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_base_must_be_a_json_export(csv_dir, tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(ValueError):
        anytone_json.csv_to_anytone_json(csv_dir, tmp_path / "empty", tmp_path / "out")


def test_extract_settings(base_dir, tmp_path):
    write_json_records(base_dir / "ChannelDadas.json", [{"ID": "1", "Name": "RB rpt"}] + VFOS)
    write_json_records(base_dir / "zones.json", [{"ID": "1", "ZoneName": "R1"}])
    write_json_records(base_dir / "PrivateContacts.json", [{"ID": "1", "Name": "Someone"}])
    (base_dir / "Huge.json").write_bytes(b"[\r\n" + b"x" * (anytone_json.SETTINGS_MAX_BYTES + 1) + b"\r\n]\r\n")
    dest = tmp_path / "settings"
    dest.mkdir()
    (dest / "stale.json").write_text("old")
    written = anytone_json.extract_settings(base_dir, dest)
    # one model: nothing to share yet, all in its folder (no machine.json: an 890)
    assert sorted(p.name for p in dest.iterdir()) == ["D890UV"]
    model = dest / "D890UV"
    assert sorted(p.name for p in model.iterdir()) == sorted(written)
    assert set(written) == {"1_06-JSON.LSTJ", "option.json", "ChannelDadas.json", "PrivateContacts.json"}
    assert read_json_records(model / "ChannelDadas.json") == VFOS
    assert read_json_records(model / "PrivateContacts.json") == []
    assert (model / "option.json").read_bytes() == (base_dir / "option.json").read_bytes()


def test_build_from_extracted_settings(csv_dir, base_dir, tmp_path):
    settings = tmp_path / "settings"
    anytone_json.extract_settings(base_dir, settings)
    out = anytone_json.csv_to_anytone_json(
        csv_dir, anytone_json.settings_bases(settings)["D890UV"], tmp_path / "out"
    )
    channels = read_json_records(out / "ChannelDadas.json")
    assert channels[-2:] == VFOS
    # template fields fall back to the defaults CPS wrote for a dzcb build
    assert channels[0]["DisturFreq"] == anytone_json.CHANNEL_DEFAULTS["DisturFreq"]


def test_no_gps_roaming_is_all_filler(csv_dir, base_dir, tmp_path):
    (csv_dir / "GPSRoaming.CSV").unlink()
    out = anytone_json.csv_to_anytone_json(csv_dir, base_dir, tmp_path / "out")
    rows = read_json_records(out / "STR_ZONE_BARS.json")
    assert rows == [anytone_json.GPS_ROAMING_FILLER] * anytone_json.GPS_ROAMING_FILLER_ROWS


# 578 CPS 1.22: channel fields in another order, with closure and txcc
KEYS_578 = tuple(
    k for k in anytone_json.CHANNEL_KEYS if k not in ("TXCC", "Rpga_Mdc", "compand") and not k.lower().startswith("nxdn")
) + ("closure", "txcc")


def export(folder, model_type, lstj, options, keys=anytone_json.CHANNEL_KEYS):
    folder.mkdir(parents=True)
    (folder / lstj).write_bytes(b"ChannelDadas.json\r\n")
    write_json_records(folder / "machine.json", [{"id": "14", "type": model_type}])
    write_json_records(folder / "option.json", options)
    write_json_records(folder / "ToneTip_A.json", [{"Freq": "1200", "Time": "100"}])
    write_json_records(folder / "ChannelDadas.json", [vfo("4001", "VFO A", "430.125", keys)])
    write_json_records(folder / "zones.json", [{"ID": "1", "ZoneName": "R1"}])
    return folder


def test_settings_shared_across_models(tmp_path):
    settings = tmp_path / "settings"
    e890 = export(tmp_path / "890", "D890UV", "1_06-JSON.LSTJ", [{"MicLevel": "3"}])
    e578 = export(tmp_path / "578", "D578UV", "export.LSTJ", [{"MicLevel": "2"}], KEYS_578)
    anytone_json.extract_settings(e890, settings)
    anytone_json.extract_settings(e578, settings)
    assert sorted(p.name for p in (settings / "common").iterdir()) == ["ToneTip_A.json"]
    for model, lstj in (("D890UV", "1_06-JSON.LSTJ"), ("D578UV", "export.LSTJ")):
        assert sorted(p.name for p in (settings / model).iterdir()) == sorted(
            [lstj, "machine.json", "option.json", "ChannelDadas.json"]
        )
    bases = anytone_json.settings_bases(settings)
    assert bases == {m: [settings / "common", settings / m] for m in ("D578UV", "D890UV")}
    # a new 890 export changes the shared file: it moves back to the model folders
    write_json_records(e890 / "ToneTip_A.json", [{"Freq": "1000", "Time": "100"}])
    anytone_json.extract_settings(e890, settings)
    assert not (settings / "common").exists()
    assert read_json_records(settings / "D578UV" / "ToneTip_A.json") == [{"Freq": "1200", "Time": "100"}]
    assert read_json_records(settings / "D890UV" / "ToneTip_A.json") == [{"Freq": "1000", "Time": "100"}]


def test_settings_from_old_single_folder(tmp_path):
    """Settings of one export kept flat, as before the shared layout, move to their model folder."""
    settings = export(tmp_path / "settings", "D890UV", "1_06-JSON.LSTJ", [{"MicLevel": "3"}])
    (settings / "zones.json").unlink()
    e578 = export(tmp_path / "578", "D578UV", "export.LSTJ", [{"MicLevel": "2"}], KEYS_578)
    anytone_json.extract_settings(e578, settings)
    assert sorted(p.name for p in settings.iterdir()) == ["D578UV", "D890UV", "common"]
    assert read_json_records(settings / "D890UV" / "option.json") == [{"MicLevel": "3"}]


@pytest.fixture
def csv_dir_578(complex_codeplug, tmp_path):
    dzcb.anytone.Codeplug_to_anytone_csv(
        complex_codeplug,
        tmp_path / "csv",
        models=["578_1_22"],
        gps_roaming=[("Z_A", 47 + 36.5 / 60, -(122 + 19.75 / 60), 48280)],
    )
    return tmp_path / "csv" / "578_1_22"


def test_578_layout(csv_dir_578, tmp_path):
    base = export(tmp_path / "base", "D578UV", "export.LSTJ", [{"MicLevel": "2"}], KEYS_578)
    out = anytone_json.csv_to_anytone_json(csv_dir_578, base, tmp_path / "out")
    channels = read_json_records(out / "ChannelDadas.json")
    assert all(tuple(c) == KEYS_578 for c in channels)
    rows = list(csv.DictReader((csv_dir_578 / "Channel.CSV").open(encoding="utf-8")))
    for row, record in zip(rows, channels):
        assert record["txcc"] == (row["TXCC"] or row["Rx Color Code"])
        rx, tx = float(row["Receive Frequency"]), float(row["Transmit Frequency"])
        if rx != tx:
            # rounded, as CPS writes a codeplug imported from CSV
            assert record["Offset_Fre"] == anytone_json._mhz(abs(tx - rx))
    assert all(list(z) == list(anytone_json.MODELS["D578UV"]["zone_keys"]) for z in read_json_records(out / "zones.json"))
    slots = read_json_records(out / "ScanList_ChannelList2_CH_Index.json")
    assert len(slots) == 50 * len(read_json_records(out / "ScanList.json"))
    settings = read_json_records(out / "ScanList_ScanSetting.json")
    assert {(s["Scn_PriorityCh"], s["Scn_PriorityCH1"], s["Scn_PriorityCH2"]) for s in settings} == {("1", "1", "0")}
    gps = read_json_records(out / "STR_ZONE_BARS.json")
    assert gps[0]["Radius"] == "48280"
    assert gps[-1]["Radius"] == "65535"


def test_unknown_model(csv_dir, tmp_path):
    base = export(tmp_path / "base", "D168UV", "export.LSTJ", [{}])
    with pytest.raises(anytone_json.UnsupportedValue):
        anytone_json.csv_to_anytone_json(csv_dir, base, tmp_path / "out")


def test_digital_contacts_in_json(complex_codeplug, base_dir, tmp_path):
    people = [
        dzcb.contacts.Contact(3100001, "KA7AAA", "Alice", "Anderson", "Bainbridge Island", "Washington", "United States"),
    ]
    dzcb.anytone.Codeplug_to_anytone_csv(complex_codeplug, tmp_path / "csv", models=["890_1_05"], digital_contacts=people)
    out = anytone_json.csv_to_anytone_json(tmp_path / "csv" / "890_1_05", base_dir, tmp_path / "out")
    assert read_json_records(out / "RxContacts.json") == [
        {
            "ID": "1", "Valid": "1", "Call_Type": "0", "Name": "Alice Anderson", "Reserved_Name": "",
            "City": "Bainbridge Isla", "Reserved_City": "", "Code": "3100001", "Ring": "0",
            "CallSign": "KA7AAA", "Reserved_CallSign": "", "Prov": "Washington", "Reserved_Prov": "",
            "Country": "United States", "Reserved_Country": "", "Remarks": "", "Reserved_Remarks": "",
            "MyFriend": "0",
        }
    ]
    # contact lists are never kept as settings
    anytone_json.extract_settings(out, tmp_path / "settings")
    assert (tmp_path / "settings" / "D890UV" / "RxContacts.json").read_bytes() == b""


def test_no_digital_contacts_in_578_json(complex_codeplug, tmp_path):
    people = [dzcb.contacts.Contact(3100001, "KA7AAA", "Alice", "Anderson")]
    dzcb.anytone.Codeplug_to_anytone_csv(complex_codeplug, tmp_path / "csv", models=["578_1_22"], digital_contacts=people)
    base = export(tmp_path / "base", "D578UV", "export.LSTJ", [{}], KEYS_578)
    out = anytone_json.csv_to_anytone_json(tmp_path / "csv" / "578_1_22", base, tmp_path / "out")
    assert not (out / "RxContacts.json").exists()


def test_878_layout(complex_codeplug, tmp_path):
    dzcb.anytone.Codeplug_to_anytone_csv(
        complex_codeplug,
        tmp_path / "csv",
        models=["878_4_00"],
        gps_roaming=[("Z_A", 47 + 36.5 / 60, -(122 + 19.75 / 60), 48280)],
    )
    keys = tuple(k for k in KEYS_578 if k not in ("closure", "txcc"))
    base = export(tmp_path / "base", "D878UV", "4_01-JSON.LSTJ", [{}], keys)
    out = anytone_json.csv_to_anytone_json(tmp_path / "csv" / "878_4_00", base, tmp_path / "out")
    assert all(tuple(c) == keys for c in read_json_records(out / "ChannelDadas.json"))
    # only the points, no unused rows
    assert [g["Radius"] for g in read_json_records(out / "STR_ZONE_BARS.json")] == ["48280"]
    settings = read_json_records(out / "ScanList_ScanSetting.json")
    assert not any(key in s for s in settings for key in anytone_json.SCAN_HOLD_KEYS)


def test_settings_keep_shared(tmp_path):
    settings = tmp_path / "settings"
    anytone_json.extract_settings(export(tmp_path / "890", "D890UV", "1_06-JSON.LSTJ", [{"MicLevel": "3"}]), settings)
    anytone_json.extract_settings(
        export(tmp_path / "578", "D578UV", "export.LSTJ", [{"MicLevel": "2"}], KEYS_578), settings
    )
    e878 = export(tmp_path / "878", "D878UV", "4_01-JSON.LSTJ", [{"MicLevel": "1"}])
    write_json_records(e878 / "ToneTip_A.json", [{"Freq": "3000", "Time": "100"}])
    anytone_json.extract_settings(e878, settings, keep_shared=True)
    # the 878's old tone gives way to the shared one; its own settings stay its own
    assert sorted(p.name for p in (settings / "common").iterdir()) == ["ToneTip_A.json"]
    assert read_json_records(settings / "common" / "ToneTip_A.json") == [{"Freq": "1200", "Time": "100"}]
    assert read_json_records(settings / "D878UV" / "option.json") == [{"MicLevel": "1"}]


APRS = {
    "APRS RX": "On",
    "Busy Lock/TX Permit": "Channel Free",
    "Exclude Channel From Roaming": "1",
    "Ana APRS Mute": "1",
}


def test_channel_overrides(complex_codeplug, base_dir, tmp_path):
    """Settings dzcb has no field for, set per channel; 890 CPS 1.06 encodings."""
    first = complex_codeplug.channels[0]
    overrides = [{"name": first.short_name, "frequency": first.frequency, "set": APRS}]
    dzcb.anytone.Codeplug_to_anytone_csv(
        complex_codeplug, tmp_path / "csv", models=["890_1_05"], channel_overrides=overrides
    )
    rows = list(csv.DictReader((tmp_path / "csv" / "890_1_05" / "Channel.CSV").open(encoding="utf-8")))
    # the 890 spells it "Exclude channel from roaming": matched with case ignored
    assert [rows[0][k] for k in ("APRS RX", "Busy Lock/TX Permit", "Exclude channel from roaming", "Ana APRS Mute")] == [
        "On", "Channel Free", "1", "1"
    ]
    assert all(r["APRS RX"] == "Off" for r in rows[1:])
    out = anytone_json.csv_to_anytone_json(tmp_path / "csv" / "890_1_05", base_dir, tmp_path / "out")
    channels = read_json_records(out / "ChannelDadas.json")
    assert [channels[0][k] for k in ("BS_Mode", "RepLock", "roam_forbid", "ana_aprs_mute")] == ["1", "2", "1", "1"]
    assert channels[1]["BS_Mode"] == "0" and channels[1]["roam_forbid"] == "0"


def test_channel_override_needs_a_match():
    row = {"Channel Name": "APRS", "Receive Frequency": "144.39000"}
    assert dzcb.anytone.channel_override_matches({"frequency": "144.39", "set": {}}, row)
    assert dzcb.anytone.channel_override_matches({"name": "aprs", "set": {}}, row)
    assert not dzcb.anytone.channel_override_matches({"name": "APRS", "frequency": 144.8, "set": {}}, row)
    assert not dzcb.anytone.channel_override_matches({"set": {}}, row)
    only_890 = {"name": "APRS", "models": ["890"], "set": {}}
    assert dzcb.anytone.channel_override_matches(only_890, row, "890_1_05")
    assert not dzcb.anytone.channel_override_matches(only_890, row, "878_4_00")
    assert not dzcb.anytone.channel_override_matches(only_890, row)


def test_890_dcs_suffix(complex_codeplug, tmp_path):
    channels = [
        attr.evolve(ch, tone_decode="D023", tone_encode="D754")
        if isinstance(ch, dzcb.model.AnalogChannel) else ch
        for ch in complex_codeplug.channels
    ]
    cp = attr.evolve(complex_codeplug, channels=channels)
    dzcb.anytone.Codeplug_to_anytone_csv(cp, tmp_path, models=["890_1_05", "878_4_00"])
    for model, suffix in (("890_1_05", "N"), ("878_4_00", "")):
        rows = list(csv.DictReader((tmp_path / model / "Channel.CSV").open(encoding="utf-8")))
        codes = [r[f] for r in rows for f in ("CTCSS/DCS Decode", "CTCSS/DCS Encode") if r[f].startswith("D")]
        assert codes and all(c.endswith(suffix) and len(c) == 4 + len(suffix) for c in codes)


def test_friends(complex_codeplug, base_dir, tmp_path):
    people = [
        dzcb.contacts.Contact(3100001, "KA7AAA", "Alice", "Anderson"),
        dzcb.contacts.Contact(3100002, "KA7BBB", "Bob", "Builder"),
    ]
    dzcb.anytone.Codeplug_to_anytone_csv(complex_codeplug, tmp_path / "csv", models=["890_1_05"], digital_contacts=people)
    out = anytone_json.csv_to_anytone_json(tmp_path / "csv" / "890_1_05", base_dir, tmp_path / "out", friends=["ka7bbb"])
    assert [c["MyFriend"] for c in read_json_records(out / "RxContacts.json")] == ["0", "1"]


FM_STATIONS = [
    {"Frequency": "97.3", "Name": "Seattle KIRO-FM", "Scan": "Add"},
    {"Frequency": "88.5", "Name": "Seattle KNKX LP and much too long", "Scan": "Del"},
]


def test_fm_broadcast(complex_codeplug, tmp_path):
    dzcb.anytone.Codeplug_to_anytone_csv(
        complex_codeplug, tmp_path, models=["890_1_05", "878_4_00", "578_1_22"], fm_broadcast=FM_STATIONS
    )
    rows = list(csv.DictReader((tmp_path / "890_1_05" / "FM.CSV").open(encoding="utf-8")))
    assert [(r["No."], r["Frequency[MHz]"], r["Scan"], r["Name"]) for r in rows] == [
        ("1", "97.300", "Add", "Seattle KIRO-FM"),
        ("2", "88.500", "Del", "Seattle KNKX LP"),
    ]
    for model in ("878_4_00", "578_1_22"):
        with (tmp_path / model / "FM.CSV").open(encoding="utf-8") as f:
            assert next(csv.reader(f)) == ["No.", "Frequency[MHz]", "Scan"]


def test_fm_broadcast_range(complex_codeplug, tmp_path):
    with pytest.raises(ValueError):
        dzcb.anytone.Codeplug_to_anytone_csv(
            complex_codeplug, tmp_path, models=["890_1_05"], fm_broadcast=[{"Frequency": "162.55"}]
        )


def test_fm_to_json_keeps_vfo():
    rows = [{"No.": "1", "Frequency[MHz]": "97.300", "Scan": "Add"}, {"No.": "2", "Frequency[MHz]": "108.000", "Scan": "Del"}]
    base = [{"ID": "1", "Valid": "1", "Scan": "1", "RxFre": "94.9"}, {"ID": "101", "Valid": "1", "Scan": "0", "RxFre": "108"}]
    assert dzcb.anytone_json.fm_to_json(rows, base) == [
        {"ID": "1", "Valid": "1", "Scan": "1", "RxFre": "97.3"},
        {"ID": "2", "Valid": "1", "Scan": "0", "RxFre": "108"},
        {"ID": "101", "Valid": "1", "Scan": "0", "RxFre": "108"},
    ]


AM_ROWS = [
    {"Zone": "Emergency", "Name": "Guard VHF 121.5", "Frequency": "121.5", "Scan": "Yes"},
    {"Zone": "Emergency", "Name": "Guard UHF 243.0", "Frequency": "243", "Scan": "Yes"},
    {"Zone": "KSEA", "Name": "SEA Tower", "Frequency": "119.9", "Scan": "No"},
    {"Zone": "KSEA", "Name": "Guard VHF 121.5", "Frequency": "121.5", "Scan": "Yes"},
    {"Zone": "", "Name": "ARINC", "Frequency": "131.8", "Scan": "No"},
]


def test_am_airband_csv_and_json(complex_codeplug, tmp_path):
    dzcb.anytone.Codeplug_to_anytone_csv(
        complex_codeplug, tmp_path, models=["890_1_05", "578_1_22", "878_4_00"], am_airband=AM_ROWS
    )
    d890 = tmp_path / "890_1_05"
    air = list(csv.DictReader((d890 / "AMAir.CSV").open(encoding="utf-8")))
    assert [(r["No."], r["Frequency[MHz]"], r["Name"]) for r in air] == [
        ("1", "121.5000", "Guard VHF 121.5"),
        ("2", "243.0000", "Guard UHF 243.0"),
        ("3", "119.9000", "SEA Tower"),
        ("4", "131.8000", "ARINC"),
    ]
    zones = list(csv.DictReader((d890 / "AMZone.CSV").open(encoding="utf-8")))
    assert [(z["Zone Name"], z["Zone Channel Member"], z["A Channel"], z["Scan Channel "]) for z in zones] == [
        ("Emergency", "Guard VHF 121.5|Guard UHF 243.0", "Guard VHF 121.5", "Guard VHF 121.5|Guard UHF 243.0"),
        ("KSEA", "SEA Tower|Guard VHF 121.5", "SEA Tower", "Guard VHF 121.5"),
    ]
    air578 = list(csv.DictReader((tmp_path / "578_1_22" / "AMAir.CSV").open(encoding="utf-8")))
    assert [r["Scan"] for r in air578] == ["1", "1", "0", "0"]
    assert not (tmp_path / "578_1_22" / "AMZone.CSV").exists()
    assert not (tmp_path / "878_4_00" / "AMAir.CSV").exists()

    vfo = [{"ID": "257", "Valid": "1", "Scan": "0", "RxFre": "108", "Name": "VFO"}]
    channels, zone_json, members, scans = dzcb.anytone_json.am_to_json(air, zones, 256, vfo)
    assert [c["Name"] for c in channels] == ["Guard VHF 121.5", "Guard UHF 243.0", "SEA Tower", "ARINC", "VFO"]
    assert zone_json[1] == {"ID": "2", "Valid": "1", "CurWorkCH": "2", "ZoneName": "KSEA", "count": "2", "count1": "1"}
    assert [(m["AMZone_ID"], m["CH_Index"]) for m in members] == [("1", "0"), ("1", "1"), ("2", "2"), ("2", "0")]
    assert [(m["AMZone_ID"], m["CH_Scan"]) for m in scans] == [("1", "0"), ("1", "1"), ("2", "0")]


def test_am_airband_rules():
    with pytest.raises(ValueError):
        dzcb.anytone.am_airband_plan([{"Zone": "", "Name": "X", "Frequency": "121.5"}, {"Zone": "", "Name": "X", "Frequency": "122.5"}])
    with pytest.raises(ValueError):
        dzcb.anytone.am_airband_plan([{"Zone": "", "Name": "Too low", "Frequency": "88.5"}])
    channels, _ = dzcb.anytone.am_airband_plan(
        [{"Zone": "", "Name": str(n), "Frequency": "121.5"} for n in range(3)], slots=2
    )
    assert [c[0] for c in channels] == ["0", "1"]


def test_zone_defaults(complex_codeplug, tmp_path):
    zone = complex_codeplug.zones[0]
    names = [ch.short_name for ch in zone.unique_channels]
    target = names[-1]
    defaults = [{"zone": "nomatch", "channel": names[0]}, {"zone": zone.name[:2], "channel": target}]
    assert dzcb.anytone.zone_default_channel(zone, defaults).short_name == target
    assert dzcb.anytone.zone_default_channel(zone, [{"zone": ".*", "channel": "no such channel"}]) is zone.unique_channels[0]
    dzcb.anytone.Codeplug_to_anytone_csv(complex_codeplug, tmp_path, models=["890_1_05"], zone_defaults=defaults)
    row = next(csv.DictReader((tmp_path / "890_1_05" / "DMRZone.CSV").open(encoding="utf-8")))
    assert row["A Channel"] == row["B Channel"] == target


def test_nxdn_contact_to_json():
    row = {"RADIO_ID": "57", "CALLSIGN": "KA7AAA", "FIRST_NAME": "Alice           ", "LAST_NAME": "Anderson",
           "CITY": "Kent", "STATE": "Washington", "COUNTRY": "United States", "Attr": "0", "TxForbid": "0", "Ring": "0"}
    assert dzcb.anytone_json.nxdn_contact_to_json(0, row) == {
        "ID": "0", "Valid": "1", "Code": "57", "Attr": "0", "TxForbid": "0", "name": "Alice", "Ring": "0",
        "City": "Kent", "CallSign": "KA7AAA", "Prov": "Washington", "Country": "United States", "Remarks": "Anderson",
    }


def test_settings_must_be_read_from_radio(tmp_path, csv_dir):
    """A CPS export never read from a radio (all options zero, band plan 0) would reset the radio's options and band plan."""
    blank = export(tmp_path / "blank", "D878UV", "4_01-JSON.LSTJ", [{"Beep": "0", "Start_Char": ""}])
    write_json_records(blank / "machine.json", [{"id": "0", "type": "D878UV"}])
    with pytest.raises(ValueError, match="never read from a radio"):
        anytone_json.extract_settings(blank, tmp_path / "settings")
    with pytest.raises(ValueError, match="band plan 0"):
        anytone_json.csv_to_anytone_json(csv_dir, blank, tmp_path / "json")
    assert not (tmp_path / "settings").exists()


def test_options_override(csv_dir, base_dir, tmp_path, caplog):
    write_json_records(base_dir / "Cur_Opt_Ex.json", [{"SmsFormat": "0", "AnaMic": "3"}])
    out = tmp_path / "json"
    anytone_json.csv_to_anytone_json(
        csv_dir, base_dir, out, options={"Beep": "1", "Work_Zone1": 0, "SmsFormat": "2", "Nope": "1"}
    )
    assert read_json_records(out / "option.json") == [{"Beep": "1", "Work_Zone1": "0"}]
    assert read_json_records(out / "Cur_Opt_Ex.json") == [{"SmsFormat": "2", "AnaMic": "3"}]
    assert "no Optional Setting Nope" in caplog.text


ALERT_TONE_HEADER = "".join('"Freq{0}{1}","Time{0}{1}",'.format(g, s) for g in range(1, 6) for s in range(1, 6))


def add_alert_tones(folder, freq="700"):
    for letter in "SEOAB":
        steps = [{"Freq": freq, "Time": "150"}] + [{"Freq": "0", "Time": "0"}] * 4
        write_json_records(folder / "ToneTip_{}.json".format(letter), steps)


def test_import_csvs(csv_dir, base_dir, tmp_path):
    """Only the tables a CPS JSON import gets wrong come along as CSV; AlertTone.CSV has CPS's trailing commas."""
    add_alert_tones(base_dir)
    (tmp_path / "json" / "csv").mkdir(parents=True)
    (tmp_path / "json" / "csv" / "Channel.CSV").write_text("from an earlier build")
    out = anytone_json.csv_to_anytone_json(csv_dir, base_dir, tmp_path / "json") / "csv"
    assert sorted(p.name for p in out.iterdir()) == ["890_1_06.LST", "AlertTone.CSV", "DMRZone.CSV", "GPSRoaming.CSV"]
    # only the files that are there, under their table numbers in a full CPS export
    assert (out / "890_1_06.LST").read_bytes() == b'3\r\n2,"DMRZone.CSV"\r\n20,"GPSRoaming.CSV"\r\n22,"AlertTone.CSV"\r\n'
    tone = '"700","150",' + '"0","0",' * 4
    assert (out / "AlertTone.CSV").read_bytes() == (ALERT_TONE_HEADER + "\r\n" + tone * 5 + "\r\n").encode()
    assert (out / "DMRZone.CSV").read_bytes() == (csv_dir / "DMRZone.CSV").read_bytes()


def test_no_alert_tones_from_a_zeroed_export(base_dir, tmp_path):
    add_alert_tones(base_dir, freq="0")
    assert not anytone_json.write_alert_tones(tmp_path / "AlertTone.CSV", base_dir)
    assert not (tmp_path / "AlertTone.CSV").exists()


def test_factory_aprs_call_warns(base_dir, caplog):
    write_json_records(base_dir / "APRS_Information.json", [{"SourceAdd": "BG6LKK"}])
    assert anytone_json.warn_factory_aprs(base_dir)
    assert "factory APRS call sign" in caplog.text
    write_json_records(base_dir / "APRS_Information.json", [{"SourceAdd": "N0CALL"}])
    assert not anytone_json.warn_factory_aprs(base_dir)


def test_compare_export(json_dir, tmp_path, capsys):
    export_dir = tmp_path / "export"
    shutil.copytree(json_dir, export_dir)
    assert anytone_json.compare_export(json_dir, export_dir) == []
    # as CPS leaves it: a zone keeps old members past the new list, and a radius is lost
    zone = read_json_records(json_dir / "zones.json")[0]
    members = read_json_records(export_dir / "zoness.json")
    members.insert(int(zone["CH_Count"]), {"zoneId": zone["ID"], "CH_Index": "2"})
    write_json_records(export_dir / "zoness.json", members)
    gps = read_json_records(export_dir / "STR_ZONE_BARS.json")
    gps[0]["Radius"] = "0"
    write_json_records(export_dir / "STR_ZONE_BARS.json", gps[:1])
    anytone_json.main(["check", str(json_dir), str(export_dir)])
    assert capsys.readouterr().out.splitlines() == [
        "1 zones kept channels from the zones the radio had before:",
        "  {}: 1 extra".format(zone["ZoneName"]),
        "STR_ZONE_BARS.json Radius: record 1: 65535 -> 0",
    ]
