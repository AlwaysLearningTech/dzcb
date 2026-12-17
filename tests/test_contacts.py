"""
Digital contact lists from RadioID with FCC names. All rows are made up.
"""
import csv
import zipfile

import pytest
import requests

import dzcb.anytone
from dzcb import contacts
from dzcb.contacts import Contact

RADIOID_CSV = """\
RADIO_ID,CALLSIGN,FIRST_NAME,LAST_NAME,CITY,STATE,COUNTRY
3100001,ka7aaa,ALICE,,SEATTLE,Washington,United States
3100002,KA7BBB,Bob,Builder,Portland,Oregon,United States
3100003,KA7CCC,Carol Q,,Boise,Idaho,United States
3100004,KA7DDD,Dunn,,Helena,Montana,United States
3100005,KA7EEE,Eve,,Fresno,California,United States
3100006,VA7FFF,Fran,,Victoria,British Columbia,Canada
bad,KA7GGG,Gus,,Juneau,Alaska,United States
3100008,KA7HHH,Hank Hill,,Billings,Montana,United States
3100009,KA7III,Ivy,,Missoula,Montana,United States
"""


def fcc_zip(path):
    hd = [
        "HD|1|||KA7AAA|A|HA|",
        "HD|2|||KA7BBB|A|HA|",
        "HD|3|||KA7CCC|A|HA|",
        "HD|4|||KA7DDD|A|HA|",
        "HD|5|||KA7EEE|E|HA|",  # expired
        "HD|8|||KA7HHH|A|HA|",
        "HD|9|||KA7III|E|HA|",  # an older license, expired
        "HD|11|||KA7III|C|HA|",  # the newest, cancelled
        "HD|10|||KA7III|A|HA|",  # active: wins over newer ones
    ]

    def en(usi, call, first, last, suffix="", entity="L", applicant="I"):
        fields = [""] * 30
        fields[0], fields[1], fields[4], fields[5] = "EN", usi, call, entity
        fields[8], fields[10], fields[11], fields[23] = first, last, suffix, applicant
        return "|".join(fields)

    en_rows = [
        en("1", "KA7AAA", "ALICE", "ANDERSON", suffix="JR"),
        en("2", "KA7BBB", "Robert", "Different"),
        en("3", "KA7CCC", "Carol", "Quinn"),
        en("4", "KA7DDD", "Dana", "Dunn"),
        en("5", "KA7EEE", "Eve", "Expired"),
        en("8", "KA7HHH", "Hank", "Hill"),
        en("9", "KA7III", "Ivy", "Older"),
        en("11", "KA7III", "Ivy", "Cancelled"),
        en("10", "KA7III", "Ivy", "Active"),
        en("1", "KA7AAA", "Contact", "Person", entity="CL"),  # not the licensee
    ]
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("HD.dat", "\r\n".join(hd) + "\r\n")
        zf.writestr("EN.dat", "\r\n".join(en_rows) + "\r\n")
    return path


@pytest.fixture
def radioid():
    return contacts.read_radioid(
        RADIOID_CSV.splitlines(), ("WA", "or", "Idaho", "MT", "AK", "CA", "BC")
    )


def test_read_radioid_filters_states_any_form():
    rows = contacts.read_radioid(RADIOID_CSV.splitlines(), ("wa", "Oregon"))
    assert [c.callsign for c in rows] == ["KA7AAA", "KA7BBB"]
    assert rows[0].first_name == "Alice" and rows[0].city == "Seattle"


def test_read_radioid_skips_bad_ids(radioid):
    assert "KA7GGG" not in {c.callsign for c in radioid}
    assert "VA7FFF" in {c.callsign for c in radioid}


def test_fcc_names_active_individual_licensees(tmp_path, radioid):
    names = contacts.read_fcc_names(fcc_zip(tmp_path / "l_amat.zip"), {c.callsign for c in radioid})
    assert names["KA7AAA"] == ("Alice", "Anderson Jr")
    # no active license: the newest expired one still names the holder
    assert names["KA7EEE"] == ("Eve", "Expired")
    # an active license wins over newer expired or cancelled ones
    assert names["KA7III"] == ("Ivy", "Active")


def test_merge_fcc_names(tmp_path, radioid):
    names = contacts.read_fcc_names(fcc_zip(tmp_path / "l_amat.zip"), {c.callsign for c in radioid})
    merged = {c.callsign: c for c in contacts.merge_fcc_names(radioid, names)}
    assert merged["KA7AAA"].name == "Alice Anderson Jr"
    # RadioID names are kept
    assert merged["KA7BBB"].name == "Bob Builder"
    # the initial the surname replaces is dropped
    assert merged["KA7CCC"].name == "Carol Quinn"
    # RadioID has only the surname: the FCC's first and last name
    assert merged["KA7DDD"].name == "Dana Dunn"
    # RadioID already holds the whole name: don't repeat the surname
    assert merged["KA7HHH"].name == "Hank Hill"
    assert merged["KA7EEE"].name == "Eve Expired"
    assert merged["VA7FFF"].name == "Fran"


@pytest.mark.parametrize(
    "first,last,expected",
    (
        ("Bob", "Builder", "Bob Builder"),
        ("Christopher", "Montgomery", "Christopher M"),
        ("Maximilianalexander", "Smith", "Maximilianalexan"),
        ("Bob", "", "Bob"),
    ),
)
def test_short_name(first, last, expected):
    assert Contact(1, "K7X", first, last).short_name(16) == expected


def test_fetch_contacts_offline_without_cache(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise requests.ConnectionError("offline")

    monkeypatch.setattr(contacts.requests, "get", fail)
    assert contacts.fetch_contacts("dmr", ("WA",), cache_dir=tmp_path) == []


def test_fetch_contacts_uses_cache(tmp_path, monkeypatch):
    (tmp_path / "radioid_dmr.csv").write_text(RADIOID_CSV)
    fcc_zip(tmp_path / "fcc_l_amat.zip")

    def fail(*args, **kwargs):
        raise AssertionError("fresh cache must not be downloaded again")

    monkeypatch.setattr(contacts.requests, "get", fail)
    rows = contacts.fetch_contacts("dmr", ("WA", "ID"), cache_dir=tmp_path)
    assert [c.name for c in rows] == ["Alice Anderson Jr", "Carol Quinn"]


@pytest.mark.parametrize(
    "model_id,dmr_file,nxdn_file",
    (
        ("578_1_22", "DigitalContactList.CSV", None),
        ("878_4_00", "DigitalContactList.CSV", None),
        ("890_1_05", "DMRDigitalContactList.CSV", "NXDigitalContactList.CSV"),
        ("878_1_21", None, None),
    ),
)
def test_anytone_contact_files(complex_codeplug, tmp_path, model_id, dmr_file, nxdn_file):
    people = [
        Contact(3100001, "KA7AAA", "Alice", "Anderson", "Seattle", "Washington", "United States"),
        Contact(3100002, "KA7BBB", "Christopher", "Montgomery", "Bainbridge Island", "Washington", "United States"),
    ]
    dzcb.anytone.Codeplug_to_anytone_csv(
        complex_codeplug,
        tmp_path,
        models=[model_id],
        digital_contacts=people,
        nxdn_contacts=people,
    )
    radio_dir = tmp_path / model_id
    written = {p.name for p in radio_dir.iterdir()}
    for name in ("DigitalContactList.CSV", "DMRDigitalContactList.CSV", "NXDigitalContactList.CSV"):
        assert (name in written) == (name in (dmr_file, nxdn_file))
    if dmr_file:
        text = (radio_dir / dmr_file).read_text()
        assert text.splitlines()[0] == (
            '"No.","Radio ID","Callsign","Name","City","State","Country",'
            '"Remarks","Call Type","Call Alert"'
        )
        rows = list(csv.DictReader(text.splitlines()))
        assert [r["Name"] for r in rows] == ["Alice Anderson", "Christopher M"]
        assert rows[0]["No."] == "1" and rows[0]["Radio ID"] == "3100001"
        assert {r["Call Type"] for r in rows} == {"Private Call"}
        # a contact's city holds 15 characters
        assert rows[1]["City"] == "Bainbridge Isla"
    if nxdn_file:
        text = (radio_dir / nxdn_file).read_text()
        assert text.splitlines()[0] == (
            '"RADIO_ID","CALLSIGN","FIRST_NAME","LAST_NAME","CITY","STATE",'
            '"COUNTRY","Attr","TxForbid","Ring"'
        )
        rows = list(csv.DictReader(text.splitlines()))
        assert rows[1]["FIRST_NAME"] == "Christopher"
        assert rows[1]["LAST_NAME"] == "Montgomery"
