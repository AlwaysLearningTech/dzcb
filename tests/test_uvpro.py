import csv

import pytest

from dzcb import k7abd, uvpro
from dzcb.model import AnalogChannel, DigitalChannel

APRS = AnalogChannel(name="D02-APRS", frequency=144.39)


def codeplug(zones):
    return k7abd.Codeplug_from_zone_dicts(zones)


def read(path):
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and b"\r\n" in raw
    with path.open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def test_channel_columns(tmp_path):
    """Frequencies in Hz, tones in hundredths of Hz (also below 100 Hz), DCS with polarity, receive only as tx_dis."""
    cp = codeplug(
        {
            "Local": [
                AnalogChannel(name="Low", frequency=145.43, offset=-0.6, tone_encode="88.5", tone_decode="88.5"),
                AnalogChannel(name="Dcs", frequency=146.78, offset=-0.6, tone_encode="D172", power="Medium"),
                AnalogChannel(name="Fire", frequency=155.7525, bandwidth="12.5", rx_only=True, power="Low"),
                AnalogChannel(name="220", frequency=223.5),
                DigitalChannel(name="Dmr", frequency=440.0),
                APRS,
            ]
        }
    )
    (path,) = uvpro.Codeplug_to_uvpro_csv(cp, tmp_path, [uvpro.Group("LOCAL", [("Local", "")], slot=1)], last_channel=144.39)
    assert path.name == "1-LOCAL.csv"
    rows = read(path)
    assert tuple(rows[0]) == uvpro.FIELDS
    assert len(rows) == 30
    low, dcs, fire = rows[:3]
    assert (low["tx_freq"], low["rx_freq"]) == ("144830000", "145430000")
    assert low[uvpro.FIELDS[3]] == low[uvpro.FIELDS[4]] == "8850"
    assert (dcs[uvpro.FIELDS[3]], dcs[uvpro.FIELDS[4]], dcs["tx_power(H/M/L)"]) == ("172N", "0", "M")
    assert (fire["rx_freq"], fire["bandwidth(12500/25000)"], fire["tx_dis(0=OFF/1=ON)"]) == ("155752500", "12500", "1")
    # 220 MHz and DMR don't fit this radio
    # unused slots hold a receive-only channel: importers skip blank rows, which would move APRS up
    assert {tuple(r.values()) for r in rows[3:29]} == {uvpro.FILLER}
    assert (rows[3]["tx_dis(0=OFF/1=ON)"], rows[3]["scan(0=OFF/1=ON)"]) == ("1", "0")
    # APRS only in slot 30: out of scans, busy channel lockout
    assert (rows[29]["title"], rows[29]["scan(0=OFF/1=ON)"], rows[29]["bclo(0=OFF/1=ON)"]) == ("D02-APRS", "0", "1")


def test_groups(tmp_path, caplog):
    """Rows with the same Group join in order; a blank Group writes each matching zone, split when it's too long."""
    layout = tmp_path / "groups.csv"
    layout.write_text(
        "Slot,Group,Zone,Channels,Scan\n2,MIX,B,,\n2,MIX,A,A0[12],\n3,DATA,A,A0,No\n,,A|B,,\n"
    )
    cp = codeplug(
        {
            "A": [AnalogChannel(name="A{:02}-site".format(n), frequency=440 + n / 40) for n in range(35)],
            "B": [AnalogChannel(name="B01", frequency=146.52)],
            "C": [AnalogChannel(name="C01", frequency=146.54)],
        }
    )
    files = uvpro.Codeplug_to_uvpro_csv(
        cp, tmp_path / "out", uvpro.groups_from_csv(layout), rename=lambda ch: ch.name.split("-")[0]
    )
    assert [str(f.relative_to(tmp_path / "out")) for f in files] == [
        "2-MIX.csv", "3-DATA.csv", "swap/A.csv", "swap/A-2.csv", "swap/B.csv",
    ]
    assert [r["title"] for r in read(files[0]) if r["title"]] == ["B01", "A01", "A02"]
    assert {r["scan(0=OFF/1=ON)"] for r in read(files[1]) if r["title"]} == {"0"}
    assert [len([r for r in read(f) if r["title"]]) for f in files[2:4]] == [30, 5]
    uvpro.Codeplug_to_uvpro_csv(cp, tmp_path / "out", [uvpro.Group("ALL", [("A", "")], slot=1)])
    assert "30 of 35 channels fit; left out: A30-site" in caplog.text


def test_end_channel(tmp_path):
    """End moves a channel to slot 29 of every file of the zone, wherever the zone has it; zones without it are unaffected."""
    call = AnalogChannel(name="2m-Call", frequency=146.52)
    many = [AnalogChannel(name="A{:02}".format(n), frequency=440 + n / 40) for n in range(30)]
    layout = tmp_path / "groups.csv"
    layout.write_text("Slot,Group,Zone,Channels,Scan,End\n,,.*,,,146.52\n")
    cp = codeplug({"Long": [call, *many, APRS], "None": many[:2]})
    first, second, other = uvpro.Codeplug_to_uvpro_csv(cp, tmp_path / "out", uvpro.groups_from_csv(layout), last_channel=144.39)
    for path, title in ((first, "A00"), (second, "A28")):
        rows = read(path)
        assert len(rows) == 30
        assert (rows[0]["title"], rows[28]["title"], rows[29]["title"]) == (title, "2m-Call", "D02-APRS")
        assert rows[28]["tx_dis(0=OFF/1=ON)"] == "0"
    assert [r["title"] for r in read(other)] == ["A00", "A01"] + ["Empty"] * 27 + ["D02-APRS"]


@pytest.mark.parametrize("rows", ["7,X,A,,", "1,,A,,", "1,X,A,,\n1,Y,A,,"])
def test_bad_layout(tmp_path, rows):
    layout = tmp_path / "groups.csv"
    layout.write_text("Slot,Group,Zone,Channels,Scan\n" + rows + "\n")
    with pytest.raises(ValueError):
        uvpro.groups_from_csv(layout)


def test_airband_is_receive_only_am(tmp_path):
    rows = [
        {"Zone": "KSEA", "Name": "KSEA Twr 119.9", "Frequency": "119.9", "Scan": "Yes"},
        {"Zone": "KSEA", "Name": "Guard UHF", "Frequency": "243", "Scan": "No"},
        {"Zone": "", "Name": "Memory", "Frequency": "120.0", "Scan": "No"},
    ]
    (path,) = uvpro.Codeplug_to_uvpro_csv(codeplug({}), tmp_path, [], am_airband=rows)
    assert path.name == "Air-KSEA.csv"
    (row,) = [r for r in read(path) if r["title"]]
    assert (row["title"], row["rx_freq"], row["tx_dis(0=OFF/1=ON)"]) == ("KSEA Twr", "119900000", "1")
    assert row["rx_modulation(0=FM/1=AM)"] == row["tx_modulation(0=FM/1=AM)"] == "1"


def test_short_names():
    assert uvpro.short_names(["W7PSE North Bend", "W7PSE Northgate", "W7PSE Nor"]) == ["W7PSE Nort", "W7PSE Nor2", "W7PSE Nor"]
    assert uvpro.short_names(["Pocatello, ID"]) == ["Pocatello"]
