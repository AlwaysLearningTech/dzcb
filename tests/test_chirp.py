import csv

import pytest

from dzcb import chirp, k7abd, repeaterbook
from dzcb.model import AnalogChannel, DigitalChannel

UV = ((136, 174), (400, 520))
RB_HEADER = "Location,Name,Frequency,Duplex,Offset,Tone,rToneFreq,cToneFreq,DtcsCode,DtcsPolarity,Mode,TStep,Comment\n"


def read(path):
    with path.open(newline="", encoding="utf-8") as f:
        return {int(r["Location"]): r for r in csv.DictReader(f)}


def radio(tmp_path, layout, **kwargs):
    path = tmp_path / "layout.csv"
    path.write_text("Location,Zone,Channels,Skip\n" + layout)
    return chirp.Radio(**dict(dict(name="Test", layout=path, locations=(1, 128), ranges=UV, name_max=7), **kwargs))


@pytest.mark.parametrize(
    "encode, decode, expected",
    [
        (None, None, ("", "88.5", "88.5", "023", "NN", "023", "Tone->Tone")),
        ("103.5", None, ("Tone", "103.5", "88.5", "023", "NN", "023", "Tone->Tone")),
        ("103.5", "103.5", ("TSQL", "103.5", "103.5", "023", "NN", "023", "Tone->Tone")),
        ("141.3", "100.0", ("Cross", "141.3", "100.0", "023", "NN", "023", "Tone->Tone")),
        (None, "156.7", ("Cross", "88.5", "156.7", "023", "NN", "023", "->Tone")),
        ("D172", None, ("Cross", "88.5", "88.5", "172", "NN", "023", "DTCS->")),
        ("D074", "D074", ("DTCS", "88.5", "88.5", "074", "NN", "074", "Tone->Tone")),
        ("123.0", "D274", ("Cross", "123.0", "88.5", "023", "NN", "274", "Tone->DTCS")),
    ],
)
def test_tones(encode, decode, expected):
    assert chirp.tone_columns(encode, decode) == expected


def test_layout_and_columns(tmp_path):
    """Numbered memories by code, others in sequence; shifts, splits, receive only and AM."""
    cp = k7abd.Codeplug_from_zone_dicts(
        {
            "Codes": [AnalogChannel(name="V24-Simplex", frequency=146.58), AnalogChannel(name="V03-Site", frequency=147.0, offset=-0.6)],
            "More": [
                AnalogChannel(name="Up", frequency=440.5, offset=5.0, power="Low", bandwidth="12.5"),
                DigitalChannel(name="Dmr", frequency=441.0),
                AnalogChannel(name="Six", frequency=52.6),
                AnalogChannel(name="Listen Channel", frequency=155.7525, rx_only=True),
                AnalogChannel(name="Cross band", frequency=146.5, offset=300.0),
            ],
            "Air": [AnalogChannel(name="Tower", frequency=120.6, rx_only=True)],
        }
    )
    spec = radio(tmp_path, "20,Codes,V(?P<n>\\d\\d),\n1,More,,Yes\n,Air,,\n", ranges=UV + ((108, 136),))
    (path,) = chirp.Codeplug_to_chirp_csv(cp, tmp_path, [spec])
    rows = read(path)
    assert {n: r["Name"] for n, r in rows.items()} == {1: "Up", 2: "Listen", 3: "Cross b", 4: "Tower", 23: "V03-Sit", 44: "V24-Sim"}
    assert (rows[23]["Duplex"], rows[23]["Offset"]) == ("-", "0.600000")
    assert (rows[1]["Duplex"], rows[1]["Offset"], rows[1]["Mode"], rows[1]["Power"], rows[1]["Skip"]) == ("+", "5.000000", "NFM", "0.5W", "S")
    assert (rows[2]["Duplex"], rows[2]["Comment"]) == ("off", "Listen Channel")
    assert (rows[3]["Duplex"], rows[3]["Offset"]) == ("split", "446.500000")
    assert (rows[4]["Mode"], rows[4]["Duplex"], rows[44]["Skip"]) == ("AM", "off", "")


def test_memory_conflicts(tmp_path, caplog):
    cp = k7abd.Codeplug_from_zone_dicts({"A": [AnalogChannel(name="A1", frequency=146.5), AnalogChannel(name="A2", frequency=146.6)]})
    assert [n for n, _, _ in chirp.plan(cp, radio(tmp_path, "5,A,A1,\n5,A,A2,\n"))] == [5]
    assert "A2 left out: A1 has memory 5" in caplog.text
    assert [n for n, _, _ in chirp.plan(cp, radio(tmp_path, "128,A,,\n"))] == [128]
    assert "A2 left out: no memory 129" in caplog.text


def test_transmit_outside_the_radio_is_off(tmp_path):
    """Heard on 70 cm, sent on 1.25 m, which this radio lacks: kept, but receive only."""
    cp = k7abd.Codeplug_from_zone_dicts({"A": [AnalogChannel(name="A1", frequency=440.5, offset=-216.5)]})
    (path,) = chirp.Codeplug_to_chirp_csv(cp, tmp_path, [radio(tmp_path, "1,A,,\n")])
    assert read(path)[1]["Duplex"] == "off"


def test_repeaterbook_gmrs(tmp_path):
    """Made-up rows in RepeaterBook's form: Duplex is blank, but the 5 MHz is a repeater's offset."""
    export = tmp_path / "rb_chirp_1.csv"
    export.write_text(
        RB_HEADER
        + '1,"WAAA000 Sometown",462.550,,5,TSQL,141.3,100.0,023,NN,FM,12.5,"Sometown, Big Hill"\n'
        + '2,"WAAA001 Elsewhere",462.575,,5,TSQL,88.5,167.9,023,NN,FM,12.5,Elsewhere\n'
        + '3,"WAAA002 Nowhere",462.600,,5,DTCS,88.5,88.5,074,NN,FM,12.5,Nowhere\n'
        + '4,"WAAA003 Open",462.725,,5,,88.5,88.5,023,NN,FM,12.5,Open\n'
    )
    found = chirp.repeaterbook_gmrs(export)
    assert [(c.transmit_frequency, c.tone_encode, c.tone_decode) for c, _, _ in found] == [
        (467.55, "141.3", "100.0"), (467.575, "167.9", "167.9"), (467.6, "D074", "D074"), (467.725, None, None),
    ]
    assert (found[0][0].name, found[0][1:]) == ("WAAA000 Sometown Big Hill", ("Sometown", "Big Hill"))
    # beside the Custom CSV exports, it isn't read as one
    assert repeaterbook.export_files(tmp_path) == []
