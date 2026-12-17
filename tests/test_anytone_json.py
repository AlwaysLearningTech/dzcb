"""
Anytone CPS 1.06 JSON codeplugs. Encodings were taken from 890 CPS 1.06
exports of one codeplug in both CSV and JSON; the rows here are made up.
"""
import json

import pytest

import dzcb.anytone
from dzcb import anytone_json
from dzcb.anytone_json import read_json_records, write_json_records

SETTINGS = [{"Beep": "0", "Work_Zone1": "3"}]
VFOS = [
    {"ID": "4001", "Name": "Channel VFO A", "RX_Fre": "430.125"},
    {"ID": "4002", "Name": "Channel VFO B", "RX_Fre": "145.125"},
]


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
    assert sorted(p.name for p in dest.iterdir()) == sorted(written)
    assert set(written) == {"1_06-JSON.LSTJ", "option.json", "ChannelDadas.json", "PrivateContacts.json"}
    assert read_json_records(dest / "ChannelDadas.json") == VFOS
    assert read_json_records(dest / "PrivateContacts.json") == []
    assert (dest / "option.json").read_bytes() == (base_dir / "option.json").read_bytes()


def test_build_from_extracted_settings(csv_dir, base_dir, tmp_path):
    settings = tmp_path / "settings"
    anytone_json.extract_settings(base_dir, settings)
    out = anytone_json.csv_to_anytone_json(csv_dir, settings, tmp_path / "out")
    channels = read_json_records(out / "ChannelDadas.json")
    assert channels[-2:] == VFOS
    # template fields fall back to the defaults CPS wrote for a dzcb build
    assert channels[0]["DisturFreq"] == anytone_json.CHANNEL_DEFAULTS["DisturFreq"]


def test_no_gps_roaming_is_all_filler(csv_dir, base_dir, tmp_path):
    (csv_dir / "GPSRoaming.CSV").unlink()
    out = anytone_json.csv_to_anytone_json(csv_dir, base_dir, tmp_path / "out")
    rows = read_json_records(out / "STR_ZONE_BARS.json")
    assert rows == [anytone_json.GPS_ROAMING_FILLER] * anytone_json.GPS_ROAMING_FILLER_ROWS
