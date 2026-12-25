"""
dzcb.anytone_json - Anytone CPS JSON codeplugs (CPS "Export JSON")

CPS (890 1.06, 578 1.22, 878 4.01 beta) exports a codeplug as 75 to 91 JSON files plus an index (.LSTJ). The
files hold the radio's memory layout: enumerations are numbers, tones are
table indexes, and channels, zones, scan lists and talkgroups refer to each
other by 0-based position.

This module translates an Anytone 890, 578 or 878 CSV codeplug (as dzcb writes it,
or as CPS exports it) into that JSON layout. Everything that isn't codeplug data
(optional settings, keys, APRS, alert tones, ...) comes from a base JSON
export of your own radio, copied unchanged, so a JSON codeplug carries the
radio's settings along with dzcb's channels.

Layouts were taken from 890 CPS 1.06, 578 CPS 1.22 and 878 CPS 4.01 exports of the same
codeplug in CSV and JSON. The models share most tables; channel records differ
in their fields and field order, which come from the VFO channels of the base
export, and the rest is in MODELS. Values that export never showed (A+D channel types, inverted DCS,
priority scan channels, ...) raise UnsupportedValue rather than guessing.
"""
from collections import Counter
import csv
import json
import logging
from pathlib import Path
import shutil

logger = logging.getLogger(__name__)

ENCODING = "utf-8"
NEWLINE = "\r\n"

CHANNELS_JSON = "ChannelDadas.json"
ZONES_JSON = "zones.json"
ZONE_MEMBERS_JSON = "zoness.json"
SCANLISTS_JSON = "ScanList.json"
SCANLIST_SETTINGS_JSON = "ScanList_ScanSetting.json"
SCANLIST_COUNTS_JSON = "ScanList_ChannelList2.json"
SCANLIST_CHANNELS_JSON = "ScanList_ChannelList2_CH_Index.json"
SCANLIST_ZONES_JSON = "ScanList_ChannelList2_Zone_Index.json"
TALKGROUPS_JSON = "Contacts.json"
# DMR private call contacts (the digital contact list)
DIGITAL_CONTACTS_JSON = "RxContacts.json"
# NXDN private call contacts (890), filled once the NXDN contact CSV is imported
NXDN_CONTACTS_JSON = "PrivateRxContacts.json"
GPS_ROAMING_JSON = "STR_ZONE_BARS.json"
# FM broadcast memories; replaced only when the CSV codeplug has FM.CSV, so
# it stays a setting otherwise. No name field: names are CSV only.
FM_CSV = "FM.CSV"
FM_JSON = "Fmdata.json"
FM_VFO_FIRST_ID = 101
# AM airband memories, zones and their member lists; replaced only when the
# CSV codeplug has AMAir.CSV. The VFO follows the memories (578: 101, 890: 257).
AM_AIR_CSV = "AMAir.CSV"
AM_ZONE_CSV = "AMZone.CSV"
AM_JSON = "Amdata.json"
AM_ZONES_JSON = "AMZoneDatas.json"
AM_ZONE_MEMBERS_JSON = "AmChannelList_CH_Index.json"
AM_ZONE_SCAN_JSON = "AmChannelList_CH_Scan.json"

GENERATED = (
    CHANNELS_JSON,
    ZONES_JSON,
    ZONE_MEMBERS_JSON,
    SCANLISTS_JSON,
    SCANLIST_SETTINGS_JSON,
    SCANLIST_COUNTS_JSON,
    SCANLIST_CHANNELS_JSON,
    SCANLIST_ZONES_JSON,
    TALKGROUPS_JSON,
    GPS_ROAMING_JSON,
)

MACHINE_JSON = "machine.json"

# Alert tones, five steps of frequency and duration each: ToneTip_<letter>.json, in the column order of AlertTone.CSV (Freq11 ... Time55)
ALERT_TONE_CSV = "AlertTone.CSV"
ALERT_TONES = ("S", "E", "O", "A", "B")
ALERT_TONE_STEPS = 5
# Folder in a JSON codeplug with the CSVs to import after it
IMPORT_CSV_FOLDER = "csv"
# The call sign in CPS's factory APRS settings
FACTORY_APRS_CALL = "BG6LKK"

# What differs between the models, keyed by machine.json "type". import_csvs are the CSVs to import after the JSON, with their table numbers in the CPS's own .LST exports, because the CPS JSON import gets those tables wrong (zone members left over from the radio's old zones, GPS roaming radii and minutes, alert tone frequencies) or the JSON has no place for them.
MODELS = {
    "D890UV": dict(
        talkgroups_csv="DMRTalkGroups.CSV",
        zones_csv="DMRZone.CSV",
        digital_contacts_csv="DMRDigitalContactList.CSV",
        nxdn_contacts_csv="NXDigitalContactList.CSV",
        # members stored per scan list; unused slots are -1
        scanlist_slots=100,
        zone_keys=("ID", "Valid", "CurWorkCH", "CurWorkCH_Sub", "CH_Count", "ZoneName", "hide", "count"),
        # How CPS writes a codeplug depends on where it came from. Read from a
        # radio: offsets as the unrounded difference of the frequencies
        # (0.599999999999994) and unused GPS rows with radius 33488895
        # (0x01FEFFFF). After a CSV import: 0.6 and 65535. Both are the same
        # codeplug; dzcb writes the CSV import form for every model.
        gps_filler_radius="65535",
        gps_filler_rows=16,
        am_slots=256,
        raw_offsets=False,
        # dzcb CSV codeplugs to convert, first found wins, and the JSON output folder
        csv_models=("890_1_05", "890_1_03"),
        json_folder="890_1_06",
        # FM.CSV: the JSON has no FM station names
        import_csvs={"DMRZone.CSV": 2, "FM.CSV": 7, "GPSRoaming.CSV": 20, "AlertTone.CSV": 22},
    ),
    "D578UV": dict(
        talkgroups_csv="ContactTalkGroups.CSV",
        zones_csv="Zone.CSV",
        # 578 CPS 1.22 JSON has no contact table: import the contact CSV
        digital_contacts_csv=None,
        scanlist_slots=50,
        zone_keys=("ID", "Valid", "CurWorkCH", "CurWorkCH_Sub", "CH_Count", "ZoneName", "hide"),
        gps_filler_radius="65535",
        gps_filler_rows=16,
        am_slots=100,
        raw_offsets=False,
        csv_models=("578_1_22",),
        json_folder="578_1_22",
        # its CPS has no AlertTone.CSV
        import_csvs={"Zone.CSV": 2, "DigitalContactList.CSV": 15, "GPSRoaming.CSV": 21},
    ),
    # 878 CPS 4.01 (beta; 4.00 has no JSON)
    "D878UV": dict(
        talkgroups_csv="TalkGroups.CSV",
        zones_csv="Zone.CSV",
        digital_contacts_csv="DigitalContactList.CSV",
        scanlist_slots=50,
        zone_keys=("ID", "Valid", "CurWorkCH", "CurWorkCH_Sub", "CH_Count", "ZoneName", "hide"),
        # only the points: no unused rows after them
        gps_filler_radius="65535",
        gps_filler_rows=0,
        am_slots=None,
        raw_offsets=False,
        # no ScanDigiGroupHold, ScanDigiPriHold, ScanAnaHold in its scan list settings
        scan_holds=False,
        csv_models=("878_4_00",),
        json_folder="878_4_01",
        import_csvs={"Zone.CSV": 2, "GPSRoaming.CSV": 20, "AlertTone.CSV": 22},
    ),
}
DEFAULT_MODEL = "D890UV"

# Channel IDs from here up are the VFOs, kept from the base export
VFO_FIRST_ID = 4001
SCANLIST_SLOTS = MODELS[DEFAULT_MODEL]["scanlist_slots"]
# Scan list value of a channel without one
NO_SCANLIST = "255"
# The radius is 16 bits; CPS wraps larger values (80467 m -> 14931 m)
GPS_ROAMING_MAX_RADIUS = 65535
# Unused GPS roaming memory after the points, as CPS 1.06 exports it
GPS_ROAMING_FILLER_ROWS = 16
GPS_ROAMING_FILLER = {
    "OnOff": "255",
    "Zone": "255",
    "LatiDegree": "255",
    "LatiMinInt": "255",
    "LatiMinMark": "255",
    "LatiKind": "255",
    "LongtiDegree": "255",
    "LongtiMinInt": "255",
    "LongtiMinMark": "255",
    "LongtiKind": "255",
    "Radius": "65535",
}

# Anytone CTCSS table; the JSON stores the 0-based index
CTCSS_TONES = (
    "62.5", "67.0", "69.3", "71.9", "74.4", "77.0", "79.7", "82.5", "85.4",
    "88.5", "91.5", "94.8", "97.4", "100.0", "103.5", "107.2", "110.9", "114.8",
    "118.8", "123.0", "127.3", "131.8", "136.5", "141.3", "146.2", "151.4",
    "156.7", "159.8", "162.2", "165.5", "167.9", "171.3", "173.8", "177.3",
    "179.9", "183.5", "186.2", "189.9", "192.8", "196.6", "199.5", "203.5",
    "206.5", "210.7", "218.1", "225.7", "229.1", "233.6", "241.8", "250.3",
    "254.1",
)

CHANNEL_TYPE = {"A-Analog": "0", "D-Digital": "1"}
POWER = {"Low": "0", "Mid": "1", "High": "2", "Turbo": "3"}
BANDWIDTH = {"12.5K": "0", "25K": "1"}
ON_OFF = {"Off": "0", "On": "1"}
ADD_DEL = {"Del": "0", "Add": "1"}
SQUELCH = {"Carrier": "0", "CTCSS/DCS": "1"}
SLOT = {"1": "0", "2": "1"}
# Busy Lock/TX Permit; the export only showed these three
TX_PERMIT = {"Off": "0", "Always": "0", "Channel Free": "2", "Same Color Code": "3"}
# "Exclude channel from roaming" and "Ana APRS Mute" are 0/1 already
ZERO_ONE = {"0": "0", "1": "1"}
CALL_TYPE = {"Private Call": "0", "Group Call": "1", "All Call": "2"}
CALL_ALERT = {"None": "0"}
SCAN_MODE = {"Off": "0"}
REVERT_CHANNEL = {"Selected": "0"}
# Scan list priority channels, as the 578 1.22 export showed them
PRIORITY_SELECT = {"Off": "0", "": "0", "Priority Channel Select1": "1"}
PRIORITY_CHANNEL = {"Off": "0", "": "0", "Current Channel": "1"}

# Channel fields dzcb doesn't set, as CPS 1.06 exported them for a dzcb build.
# Used when the base export has no channels to take them from.
CHANNEL_DEFAULTS = {
    "Invert": "0", "OacsuSet": "0", "TalkAround": "0", "Define_CTCSS": "2511",
    "Own_ID": "0", "Ptt_ID": "0", "GroupID": "0", "RPGA": "0", "RPGRCODE_2T": "0",
    "RPGRCODE_5T": "0", "DTMFCode": "0", "TDMA": "0", "TRUNK": "0", "BS_Mode": "0",
    "EMG_Key": "0", "Alone": "0", "Reserved_EMG_Code": "0", "EMG_Kind": "0",
    "Call_ID_Index": "-1", "GroupID_Index": "-1", "R2ToneDecGroup": "1",
    "link_measure": "0", "AprsUpKind": "0", "AprsUpDate": "0",
    "DigiAprsUpDate": "0", "DigiAprsUpNum": "0", "Offset_Fre_Ex": "0",
    "CurRoamZone": "0", "Response": "0", "DisturEn": "0", "DisturFreq": "13",
    "dup_call": "0", "tx_int": "0", "roam_forbid": "0", "NormalEmgCode": "0",
    "mul_emg": "0", "random_emg": "0", "rec_only": "0", "R5toneBot": "0",
    "R5ToneEot": "0", "auto_scan": "0", "SctTxTalkAliasEn": "0", "dif_slot": "0",
    "ana_aprs_mute": "0", "AnaAprsTxPath": "0", "Arc4EmgCode": "0",
    "ex_emg_kind": "0", "sms_rec": "0", "Rpga_Mdc": "0", "dmr_crc_ignore": "0",
    "compand": "0", "tx_talkalaes": "0", "BtRxState": "0", "idle_tx": "0",
    "nxdn_wn": "1", "NxdnRpga": "0", "nxdnSqCon": "0", "NxdnTxBusy": "0",
    "NxDnPttId": "0", "EnRan": "0", "DeRan": "0", "NxdnEncry": "0",
    "NxdnGroupId": "255", "NxdnIdNum": "0", "NxdnStateNum": "0", "closure": "0",
}
# JSON key order of an 890 channel record, as CPS writes it; used when the
# base export has no channels to take the order from
CHANNEL_KEYS = (
    "ID", "Valid", "RX_Fre", "Dup", "Offset_Fre", "Type", "Power", "WN", "Invert",
    "OVIE", "OacsuSet", "TalkAround", "Dec_Type", "Dec_CTCSS", "Dec_DCS",
    "Enc_Type", "Enc_CTCSS", "Enc_DCS", "Define_CTCSS", "Call_ID", "Own_ID",
    "Ptt_ID", "RepLock", "SQLCON", "ScanList", "GroupID", "RPGA", "RPGRCODE_2T",
    "RPGRCODE_5T", "DTMFCode", "CC", "Slot", "TDMA", "TRUNK", "BS_Mode",
    "EMG_Key", "Alone", "Reserved_EMG_Code", "EMG_Kind", "Name", "Call_ID_Index",
    "GroupID_Index", "R2ToneDecGroup", "link_measure", "simplex", "AprsUpKind",
    "AprsUpDate", "DigiAprsUpDate", "DigiAprsUpNum", "Offset_Fre_Ex",
    "CurRoamZone", "Response", "DisturEn", "DisturFreq", "dup_call", "tx_int",
    "roam_forbid", "NormalEmgCode", "mul_emg", "random_emg", "set_tdma_item_en",
    "rec_only", "R5toneBot", "R5ToneEot", "auto_scan", "SctTxTalkAliasEn",
    "dif_slot", "ana_aprs_mute", "AnaAprsTxPath", "Arc4EmgCode", "ex_emg_kind",
    "sms_rec", "Rpga_Mdc", "dmr_crc_ignore", "compand", "tx_talkalaes",
    "BtRxState", "idle_tx", "nxdn_wn", "NxdnRpga", "nxdnSqCon", "NxdnTxBusy",
    "NxDnPttId", "EnRan", "DeRan", "NxdnEncry", "NxdnGroupId", "NxdnIdNum",
    "NxdnStateNum", "TXCC",
)
# Channel fields generated from the CSV; the rest come from the template
CHANNEL_GENERATED = {
    "ID", "Valid", "RX_Fre", "Dup", "Offset_Fre", "Type", "Power", "WN", "OVIE",
    "Dec_Type", "Dec_CTCSS", "Dec_DCS", "Enc_Type", "Enc_CTCSS", "Enc_DCS",
    "Define_CTCSS", "Call_ID", "RepLock", "SQLCON", "ScanList", "CC", "Slot",
    "Name", "simplex", "set_tdma_item_en", "TXCC", "txcc", "BS_Mode", "roam_forbid",
    "ana_aprs_mute",
}


class UnsupportedValue(ValueError):
    """A CSV value whose JSON encoding hasn't been seen in a CPS export."""


def _lookup(table, value, field):
    try:
        return table[value]
    except KeyError:
        raise UnsupportedValue(
            "{} {!r} has no known JSON encoding (known: {})".format(
                field, value, ", ".join(table)
            )
        ) from None


def read_json_records(path):
    """
    Read a CPS JSON file: one JSON object per line between "[" and "]".
    Empty files hold no records.
    """
    text = Path(path).read_text(encoding="utf-8-sig")
    return [json.loads(line) for line in text.splitlines() if line.strip().startswith("{")]


def _records_bytes(records):
    """Records as CPS writes them: one compact object per line; no records, no bytes."""
    if not records:
        return b""
    lines = [json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in records]
    return ("[" + NEWLINE + NEWLINE.join(lines) + NEWLINE + "]" + NEWLINE).encode(ENCODING)


def write_json_records(path, records):
    """Write records the way CPS does; an empty table is an empty file."""
    Path(path).write_bytes(_records_bytes(records))


def read_csv(path):
    with Path(path).open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def _mhz(value):
    """CPS writes frequencies without trailing zeros: 146.52, 5, 0.6."""
    return "{:.5f}".format(float(value)).rstrip("0").rstrip(".")


def _tenths(value):
    """Seconds (or Hz) with one decimal as an integer count of tenths."""
    return str(int(round(float(value) * 10)))


def encode_tone(value, field):
    """
    CSV tone -> (type, CTCSS index, DCS code): Off is type 0, a CTCSS tone is
    type 1 with its table index, D023N is type 2 with the octal code 023 as a
    number (19).
    """
    value = (value or "Off").strip()
    if value == "Off":
        return "0", "0", "0"
    if value.upper().startswith("D"):
        # dzcb writes D023, CPS exports D023N; inverted (D023I) isn't supported
        code = value[1:]
        if code.upper().endswith("I"):
            raise UnsupportedValue("{} {!r}: only normal DCS is supported".format(field, value))
        return "2", "0", str(int(code.rstrip("Nn"), 8))
    tone = "{:.1f}".format(float(value))
    if tone not in CTCSS_TONES:
        raise UnsupportedValue("{} {!r} is not an Anytone CTCSS tone".format(field, value))
    return "1", str(CTCSS_TONES.index(tone)), "0"


def channel_keys(base_channels):
    """The model's channel fields in CPS order, from any base channel (the VFOs are always there)."""
    return tuple(base_channels[0]) if base_channels else CHANNEL_KEYS


def channel_template(base_channels):
    """
    Values for the channel fields dzcb doesn't set: the most common value of
    each field in the base export's channels, else CHANNEL_DEFAULTS.
    """
    template = dict(CHANNEL_DEFAULTS)
    channels = [c for c in base_channels if int(c.get("ID", 0)) < VFO_FIRST_ID]
    for key in channel_keys(base_channels):
        if key in CHANNEL_GENERATED:
            continue
        values = Counter(c[key] for c in channels if key in c)
        if values:
            template[key] = values.most_common(1)[0][0]
    return template


def _column(row, *names, default=None):
    """The first of names that row has: the models spell some CSV columns differently."""
    for name in names:
        if name in row:
            return row[name]
    if default is None:
        raise KeyError(names[0])
    return default


def channel_to_json(row, template, talkgroup_index, scanlist_index, keys=CHANNEL_KEYS, raw_offsets=False):
    """One Channel.CSV row -> one ChannelDadas.json record with the given keys."""
    rx = float(row["Receive Frequency"])
    tx = float(row["Transmit Frequency"])
    offset = round(tx - rx, 5)
    offset_text = "%.15g" % abs(tx - rx) if raw_offsets else _mhz(abs(offset))
    dec_type, dec_ctcss, dec_dcs = encode_tone(row["CTCSS/DCS Decode"], "CTCSS/DCS Decode")
    enc_type, enc_ctcss, enc_dcs = encode_tone(row["CTCSS/DCS Encode"], "CTCSS/DCS Encode")
    repeater_slot = row.get("DMR MODE", "0") == "1"
    contact = _column(row, "Contact/Talk Group", "Contact/TG", default="")
    rx_cc = _column(row, "RX Color Code", "Rx Color Code")
    tx_cc = _column(row, "TXCC", "txcc", "TxCC", default="") or rx_cc
    scanlist = row.get("Scan List", "None")
    record = dict(template)
    record.update(
        {
            "ID": str(int(row["No."])),
            "Valid": "1",
            "RX_Fre": _mhz(rx),
            "Dup": "0" if offset == 0 else ("1" if offset > 0 else "2"),
            "Offset_Fre": _mhz(rx) if offset == 0 else offset_text,
            "Type": _lookup(CHANNEL_TYPE, row["Channel Type"], "Channel Type"),
            "Power": _lookup(POWER, row["Transmit Power"], "Transmit Power"),
            "WN": _lookup(BANDWIDTH, row["Band Width"], "Band Width"),
            "OVIE": _lookup(ON_OFF, row["PTT Prohibit"], "PTT Prohibit"),
            "Dec_Type": dec_type,
            "Dec_CTCSS": dec_ctcss,
            "Dec_DCS": dec_dcs,
            "Enc_Type": enc_type,
            "Enc_CTCSS": enc_ctcss,
            "Enc_DCS": enc_dcs,
            "Define_CTCSS": _tenths(row["Custom CTCSS"]),
            "Call_ID": str(talkgroup_index.get(contact, 0)),
            "RepLock": _lookup(TX_PERMIT, row["Busy Lock/TX Permit"], "Busy Lock/TX Permit"),
            "SQLCON": _lookup(SQUELCH, row["Squelch Mode"], "Squelch Mode"),
            "ScanList": (
                NO_SCANLIST
                if scanlist in ("", "None")
                else str(_lookup(scanlist_index, scanlist, "Scan List"))
            ),
            "CC": rx_cc,
            "Slot": _lookup(SLOT, row["Slot"], "Slot"),
            "Name": row["Channel Name"],
            "simplex": "0" if repeater_slot else "1",
            "set_tdma_item_en": "1" if repeater_slot else "0",
            "TXCC": tx_cc,
            "txcc": tx_cc,
            # APRS RX on the channel (890 CPS 1.06 export)
            "BS_Mode": _lookup(ON_OFF, _column(row, "APRS RX", default="Off"), "APRS RX"),
            "roam_forbid": _lookup(
                ZERO_ONE,
                _column(row, "Exclude channel from roaming", "Exclude Channel From Roaming", default="0"),
                "Exclude channel from roaming",
            ),
            "ana_aprs_mute": _lookup(ZERO_ONE, _column(row, "Ana APRS Mute", default="0"), "Ana APRS Mute"),
        }
    )
    missing = [key for key in keys if key not in record]
    if missing:
        raise UnsupportedValue("channel fields with no known value: {}".format(", ".join(missing)))
    return {key: record[key] for key in keys}


# CPS keeps 16 characters of each text field and drops trailing spaces
TEXT_LIMIT = 16


def _text(value):
    return (value or "")[:TEXT_LIMIT].rstrip()


def talkgroup_to_json(row):
    """One DMRTalkGroups.CSV row -> one Contacts.json record."""
    return {
        "ID": str(int(row["No."])),
        "Valid": "1",
        "Call_Type": _lookup(CALL_TYPE, row["Call Type"], "Call Type"),
        "Name": _text(row["Name"]),
        "Reserved_Name": "",
        "City": _text(row.get("City", "")),
        "Reserved_City": "",
        "Code": row["Radio ID"],
        "Ring": _lookup(CALL_ALERT, row.get("Call Alert") or "None", "Call Alert"),
        "CallSign": _text(row.get("Callsign", "")),
        "Reserved_CallSign": "",
        "Prov": _text(row.get("State", "")),
        "Reserved_Prov": "",
        "Country": _text(row.get("Country", "")),
        "Reserved_Country": "",
        "Remarks": _text(row.get("Remarks", "")),
        "Reserved_Remarks": "",
        "MyFriend": "0",
    }


# a contact's city holds one character less
CONTACT_CITY_LIMIT = 15


def digital_contact_to_json(row, friends=()):
    """
    One digital contact list CSV row -> one RxContacts.json record; callsigns
    in friends are marked as friends (MyFriend, which the CSV doesn't have).
    """
    record = talkgroup_to_json(row)
    record["City"] = (row.get("City") or "")[:CONTACT_CITY_LIMIT].rstrip()
    if record["CallSign"].upper() in friends:
        record["MyFriend"] = "1"
    return record


def nxdn_contact_to_json(ix, row):
    """One NXDigitalContactList.CSV row -> one PrivateRxContacts.json record (the last name goes in Remarks, as CPS stores it)."""
    return {
        "ID": str(ix),
        "Valid": "1",
        "Code": str(int(row["RADIO_ID"])),
        "Attr": row.get("Attr") or "0",
        "TxForbid": row.get("TxForbid") or "0",
        "name": (row.get("FIRST_NAME") or "").strip(),
        "Ring": row.get("Ring") or "0",
        "City": (row.get("CITY") or "").strip(),
        "CallSign": (row.get("CALLSIGN") or "").strip(),
        "Prov": (row.get("STATE") or "").strip(),
        "Country": (row.get("COUNTRY") or "").strip(),
        "Remarks": (row.get("LAST_NAME") or "").strip(),
    }


def _members(row, prefix):
    names = row[prefix].split("|") if row[prefix] else []
    rx = row[prefix + " RX Frequency"].split("|") if row[prefix] else []
    return list(zip(names, rx))


def _channel_key(name, rx):
    return name, _mhz(rx) if rx else ""


def zones_to_json(zone_rows, channel_index, keys=MODELS[DEFAULT_MODEL]["zone_keys"]):
    zones, members = [], []
    for ix, row in enumerate(zone_rows):
        zone_id = str(ix + 1)
        member_ix = [channel_index[_channel_key(n, rx)] for n, rx in _members(row, "Zone Channel Member")]
        a = channel_index.get(_channel_key(row["A Channel"], row.get("A Channel RX Frequency")), 0)
        b = channel_index.get(_channel_key(row["B Channel"], row.get("B Channel RX Frequency")), 0)
        zone = {
                "ID": zone_id,
                "Valid": "1",
                "CurWorkCH": str(a),
                "CurWorkCH_Sub": str(b),
                "CH_Count": str(len(member_ix)),
                "ZoneName": row["Zone Name"],
                "hide": (row.get("Zone Hide ") or row.get("Zone Hide") or "0").strip(),
                "count": "0",
            }
        zones.append({key: zone[key] for key in keys})
        members.extend({"zoneId": zone_id, "CH_Index": str(m)} for m in member_ix)
    return zones, members


SCAN_HOLD_KEYS = ("ScanDigiGroupHold", "ScanDigiPriHold", "ScanAnaHold")


def scanlists_to_json(scan_rows, channel_index, slots=SCANLIST_SLOTS, holds=True):
    names, settings, counts, channels, zones = [], [], [], [], []
    for ix, row in enumerate(scan_rows):
        list_id = str(ix + 1)
        member_ix = [channel_index[_channel_key(n, rx)] for n, rx in _members(row, "Scan Channel Member")]
        if len(member_ix) > slots:
            raise UnsupportedValue(
                "Scan list {!r} has {} channels; the radio holds {}".format(
                    row["Scan List Name"], len(member_ix), slots
                )
            )
        names.append({"ID": list_id, "Valid": "1", "Name": row["Scan List Name"], "Reserved_Name": ""})
        settings.append(
            {
                "ScanList_id": list_id,
                "Scn_Mode": _lookup(SCAN_MODE, row["Scan Mode"], "Scan Mode"),
                "Scn_PriorityCh": _lookup(
                    PRIORITY_SELECT, row.get("Priority Channel Select", "Off"), "Priority Channel Select"
                ),
                "Scn_PriorityCH1": _lookup(
                    PRIORITY_CHANNEL, row.get("Priority Channel 1", "Off"), "Priority Channel 1"
                ),
                "Scn_PriorityCH2": _lookup(
                    PRIORITY_CHANNEL, row.get("Priority Channel 2", "Off"), "Priority Channel 2"
                ),
                "Scn_RevertCh": _lookup(REVERT_CHANNEL, row["Revert Channel"], "Revert Channel"),
                "Scn_LookBackTimeA": _tenths(row["Look Back Time A[s]"]),
                "Scn_LookBackTimeB": _tenths(row["Look Back Time B[s]"]),
                "Scn_DropoutDelay": _tenths(row["Dropout Delay Time[s]"]),
                "Scn_DwellTime": _tenths(row["Dwell Time[s]"]),
                "ScanDigiGroupHold": "0",
                "ScanDigiPriHold": "0",
                "ScanAnaHold": "0",
            }
        )
        if not holds:
            for key in SCAN_HOLD_KEYS:
                del settings[-1][key]
        counts.append({"ScanList_id": list_id, "CH_Count": str(len(member_ix))})
        padded = member_ix + [-1] * (slots - len(member_ix))
        channels.extend({"ScanList_id": list_id, "CH_Index": str(m)} for m in padded)
        zones.extend({"ScanList_id": list_id, "Zone_Index": "0"} for _ in padded)
    return names, settings, counts, channels, zones


def gps_roaming_to_json(rows, filler_radius=GPS_ROAMING_FILLER["Radius"], filler_rows=GPS_ROAMING_FILLER_ROWS):
    """GPSRoaming.CSV rows that are on -> STR_ZONE_BARS.json records."""
    points = []
    for row in rows:
        if row["OnOff"] != "1":
            continue
        points.append(
            {
                "OnOff": "1",
                "Zone": row["Zone"],
                "LatiDegree": row["Latitude Degree"],
                "LatiMinInt": str(int(float(row["Latitude Minute"]))),
                "LatiMinMark": str(int(float(row["Latitude Minute1"]))),
                "LatiKind": row["North or South"],
                "LongtiDegree": row["Longtitude Degree"],
                "LongtiMinInt": str(int(float(row["Longtitude Minute"]))),
                "LongtiMinMark": str(int(float(row["Longtitude Minute1"]))),
                "LongtiKind": row["East or West"],
                "Radius": str(min(int(row["Radius(Meter)"]), GPS_ROAMING_MAX_RADIUS)),
            }
        )
    filler = dict(GPS_ROAMING_FILLER, Radius=filler_radius)
    return points + [dict(filler) for _ in range(filler_rows)]


def fm_to_json(rows, base_records=()):
    """FM.CSV rows -> Fmdata.json records, then the base's FM VFO (ID 101)."""
    records = [
        {
            "ID": str(int(row["No."])),
            "Valid": "1",
            "Scan": _lookup(ADD_DEL, row["Scan"], "Scan"),
            "RxFre": "{:g}".format(float(row["Frequency[MHz]"])),
        }
        for row in rows
        if int(row["No."]) < FM_VFO_FIRST_ID
    ]
    return records + [r for r in base_records if int(r.get("ID", 0)) >= FM_VFO_FIRST_ID]


def am_to_json(air_rows, zone_rows, slots, base_records=()):
    """
    AMAir.CSV and AMZone.CSV rows -> Amdata, AMZoneDatas, CH_Index and
    CH_Scan records. Zone members are channel names, so names must be unique.
    The base's VFO record (ID above slots) is kept.
    """
    channels = []
    index = {}
    for row in air_rows:
        if int(row["No."]) > slots:
            continue
        name = row["Name"].strip()
        index.setdefault(name, len(channels))
        channels.append(
            {
                "ID": str(int(row["No."])),
                "Valid": "1",
                "Scan": row["Scan"] if "Scan" in row else "0",
                "RxFre": "{:g}".format(float(row["Frequency[MHz]"])),
                "Name": name,
            }
        )
    channels += [r for r in base_records if int(r.get("ID", 0)) > slots]

    def ixs(value, field):
        out = []
        for name in filter(None, (n.strip() for n in (value or "").split("|"))):
            try:
                out.append(str(index[name]))
            except KeyError:
                raise UnsupportedValue("{} {!r} is not in {}".format(field, name, AM_AIR_CSV)) from None
        return out

    if zone_rows is None:
        return channels, None, None, None
    zones, members, scans = [], [], []
    for row in zone_rows:
        zone_id = str(int(row["No."]))
        member_ixs = ixs(row["Zone Channel Member"], "AM zone member")
        scan_ixs = ixs(_column(row, "Scan Channel ", "Scan Channel", default=""), "AM zone scan channel")
        a = ixs(row["A Channel"], "AM zone A channel")
        zones.append(
            {
                "ID": zone_id,
                "Valid": "1",
                "CurWorkCH": a[0] if a else (member_ixs[0] if member_ixs else "0"),
                "ZoneName": row["Zone Name"],
                "count": str(len(member_ixs)),
                "count1": str(len(scan_ixs)),
            }
        )
        members += [{"AMZone_ID": zone_id, "CH_Index": ix} for ix in member_ixs]
        scans += [{"AMZone_ID": zone_id, "CH_Scan": ix} for ix in scan_ixs]
    return channels, zones, members, scans


def _base_dirs(base_dir):
    """A base is one folder, or several (shared settings first, then the model's)."""
    if isinstance(base_dir, (str, Path)):
        return [Path(base_dir)]
    return [Path(d) for d in base_dir]


def _base_file(base_dirs, name):
    """The last base folder's copy of a file wins, as when they are copied in order."""
    for d in reversed(base_dirs):
        if (d / name).exists():
            return d / name
    return None


def read_model(base_dir):
    """The model type in a base export's machine.json, e.g. "D890UV"."""
    path = _base_file(_base_dirs(base_dir), MACHINE_JSON)
    if path is None:
        return DEFAULT_MODEL
    records = read_json_records(path)
    return records[0]["type"] if records else DEFAULT_MODEL


OPTIONS_JSON = "option.json"


def check_radio_read(base_dir):
    """
    Refuse settings that weren't read from a radio. CPS exports a codeplug it never read from a radio with every optional setting zero and band plan 0 (machine.json "id"); imported, that resets the radio's options, and a band plan that doesn't match the radio's stops CPS writing to it. A build must never change the band plan, so its settings have to come from the radio.
    """
    base_dirs = _base_dirs(base_dir)
    path = _base_file(base_dirs, OPTIONS_JSON)
    if path is None:
        return
    records = read_json_records(path)
    if records and records[0] and all(v in ("0", "") for v in records[0].values()):
        machine = _base_file(base_dirs, MACHINE_JSON)
        band = read_json_records(machine)[0].get("id") if machine else None
        raise ValueError(
            "{} has every optional setting zero (band plan {}): a CPS export never read from a radio. "
            "Read the radio in CPS and export that instead.".format(path, band)
        )


def warn_factory_aprs(base_dir):
    """Warn when the settings hold the factory APRS call sign: the radio would beacon as someone else."""
    path = _base_file(_base_dirs(base_dir), "APRS_Information.json")
    records = read_json_records(path) if path else []
    if records and (records[0].get("SourceAdd") or "").strip().upper() == FACTORY_APRS_CALL:
        logger.warning("%s has the factory APRS call sign %s: set your own before transmitting", path, FACTORY_APRS_CALL)
        return True
    return False


OPTIONS_EX_JSON = "Cur_Opt_Ex.json"


def set_options(output_dir, options, model_type="the radio"):
    """
    Override Optional Settings in a JSON codeplug: {key: value}, set in option.json or, for the settings CPS keeps there, Cur_Opt_Ex.json (SMS format, colours, ...). A key neither file has is logged and skipped: the 878's CPS 4.01 beta exports Cur_Opt_Ex.json empty, so those settings can't be set on it this way.
    """
    output_dir = Path(output_dir)
    left = {k: str(v) for k, v in options.items()}
    for name in (OPTIONS_JSON, OPTIONS_EX_JSON):
        path = output_dir / name
        records = read_json_records(path) if path.exists() and path.stat().st_size else []
        if not records:
            continue
        found = {k: v for k, v in left.items() if k in records[0]}
        if found:
            records[0].update(found)
            write_json_records(path, records)
            for k in found:
                del left[k]
    if left:
        logger.warning("%s has no Optional Setting %s; not set", model_type, ", ".join(sorted(left)))
    return left


def write_alert_tones(path, json_dir):
    """
    Write AlertTone.CSV from a JSON codeplug's ToneTip tables, byte for byte as CPS exports it (one row, a comma after the last column). Returns False, writing nothing, when a table is missing or every frequency is 0, which is what a CPS JSON import leaves behind.
    """
    header, values = [], []
    for group, letter in enumerate(ALERT_TONES, 1):
        table = Path(json_dir) / "ToneTip_{}.json".format(letter)
        steps = read_json_records(table) if table.exists() else []
        if len(steps) != ALERT_TONE_STEPS:
            logger.warning("%s doesn't hold %d alert tone steps; no %s", table, ALERT_TONE_STEPS, ALERT_TONE_CSV)
            return False
        for step, tone in enumerate(steps, 1):
            header += ["Freq{}{}".format(group, step), "Time{}{}".format(group, step)]
            values += [tone["Freq"], tone["Time"]]
    if not any(int(v) for v in values[::2]):
        logger.warning("Every alert tone frequency in '%s' is 0; no %s", json_dir, ALERT_TONE_CSV)
        return False
    Path(path).write_bytes(
        "".join("".join('"{}",'.format(v) for v in row) + NEWLINE for row in (header, values)).encode(ENCODING)
    )
    return True


def write_import_csvs(csv_dir, json_dir, model):
    """
    Put the CSVs to import after a JSON codeplug (the model's import_csvs) in its csv folder: AlertTone.CSV from the JSON, the others copied from the CSV codeplug when it has them. A .LST index named like the JSON folder lists them, so CPS imports them together: the number of files, then each one's table number and name. The table numbers are those of a full CPS export; whether CPS goes by number or by name isn't known, so they aren't renumbered. Files from an earlier build are removed.
    """
    csv_dir, json_dir = Path(csv_dir), Path(json_dir)
    folder = json_dir / IMPORT_CSV_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    for stale in [*folder.glob("*.CSV"), *folder.glob("*.LST")]:
        stale.unlink()
    written = []
    for name in model["import_csvs"]:
        if name == ALERT_TONE_CSV:
            if not write_alert_tones(folder / name, json_dir):
                continue
        elif (csv_dir / name).exists():
            shutil.copyfile(csv_dir / name, folder / name)
        else:
            continue
        written.append(name)
    if written:
        lines = [str(len(written))] + ['{},"{}"'.format(model["import_csvs"][name], name) for name in written]
        (folder / (model["json_folder"] + ".LST")).write_bytes("".join(line + NEWLINE for line in lines).encode(ENCODING))
    return written


def csv_to_anytone_json(csv_dir, base_dir, output_dir, friends=(), options=None):
    """
    Write a CPS JSON codeplug to output_dir from a CSV codeplug in csv_dir,
    for the model in the base's machine.json. base_dir is a JSON export or
    settings folder, or a list of them (shared settings first, then the
    model's); every file is copied first, later folders winning. The channel,
    zone, scan list, talkgroup and GPS roaming tables are then replaced with
    the CSV codeplug's.

    The DMR digital contact list goes in the JSON when the CSV codeplug has
    one and the model's JSON has a contact table (890, 878), and so does the
    890's NXDN list; the 578's stays CSV. Contacts whose callsign is in friends are
    marked as friends.

    options ({key: value}) overrides those Optional Settings (option.json or Cur_Opt_Ex.json), so every radio gets the same value; a key the model has in neither is logged and skipped.

    The CSVs to import after the JSON (see write_import_csvs) go in output_dir/csv.
    """
    base_dirs = _base_dirs(base_dir)
    csv_dir, output_dir = Path(csv_dir), Path(output_dir)
    if not any(list(d.glob("*.LSTJ")) for d in base_dirs):
        raise ValueError("{} is not a CPS JSON export (no .LSTJ index)".format(", ".join(map(str, base_dirs))))
    check_radio_read(base_dirs)
    warn_factory_aprs(base_dirs)
    model_type = read_model(base_dirs)
    try:
        model = MODELS[model_type]
    except KeyError:
        raise UnsupportedValue(
            "Model {!r} has no known JSON layout (known: {})".format(model_type, ", ".join(MODELS))
        ) from None

    channels_path = _base_file(base_dirs, CHANNELS_JSON)
    base_channels = read_json_records(channels_path) if channels_path else []
    vfos = [c for c in base_channels if int(c.get("ID", 0)) >= VFO_FIRST_ID]
    template = channel_template(base_channels)
    keys = channel_keys(base_channels)

    talkgroup_rows = read_csv(csv_dir / model["talkgroups_csv"])
    channel_rows = read_csv(csv_dir / "Channel.CSV")
    zone_rows = read_csv(csv_dir / model["zones_csv"])
    scan_rows = read_csv(csv_dir / "ScanList.CSV")

    talkgroup_index = {row["Name"]: ix for ix, row in enumerate(talkgroup_rows)}
    scanlist_index = {row["Scan List Name"]: ix for ix, row in enumerate(scan_rows)}
    channel_index = {}
    channels = []
    for ix, row in enumerate(channel_rows):
        if int(row["No."]) >= VFO_FIRST_ID:
            continue
        channel_index[_channel_key(row["Channel Name"], row["Receive Frequency"])] = ix
        channels.append(
            channel_to_json(row, template, talkgroup_index, scanlist_index, keys, model["raw_offsets"])
        )

    zones, zone_members = zones_to_json(zone_rows, channel_index, model["zone_keys"])
    names, settings, counts, scan_channels, scan_zones = scanlists_to_json(
        scan_rows, channel_index, model["scanlist_slots"], model.get("scan_holds", True)
    )

    contacts_csv = csv_dir / model["digital_contacts_csv"] if model["digital_contacts_csv"] else None
    contacts = None
    if contacts_csv is not None and contacts_csv.exists():
        friends = {f.upper() for f in friends}
        contacts = [digital_contact_to_json(r, friends) for r in read_csv(contacts_csv)]

    nxdn_csv = csv_dir / model["nxdn_contacts_csv"] if model.get("nxdn_contacts_csv") else None
    nxdn = None
    if nxdn_csv is not None and nxdn_csv.exists():
        nxdn = [nxdn_contact_to_json(ix, r) for ix, r in enumerate(read_csv(nxdn_csv))]

    gps_csv = csv_dir / "GPSRoaming.CSV"
    # without GPSRoaming.CSV (no roaming points) the table is all unused memory
    gps = gps_roaming_to_json(
        read_csv(gps_csv) if gps_csv.exists() else [], model["gps_filler_radius"], model["gps_filler_rows"]
    )

    fm_csv = csv_dir / FM_CSV
    fm = None
    if fm_csv.exists():
        fm_base = _base_file(base_dirs, FM_JSON)
        fm = fm_to_json(read_csv(fm_csv), read_json_records(fm_base) if fm_base else ())

    am_csv = csv_dir / AM_AIR_CSV
    am = None
    if am_csv.exists() and model.get("am_slots"):
        am_base = _base_file(base_dirs, AM_JSON)
        zone_csv = csv_dir / AM_ZONE_CSV
        am = am_to_json(
            read_csv(am_csv),
            read_csv(zone_csv) if zone_csv.exists() else None,
            model["am_slots"],
            read_json_records(am_base) if am_base else (),
        )

    # every table is built; now write: the base export, then dzcb's tables
    output_dir.mkdir(parents=True, exist_ok=True)
    for d in base_dirs:
        for path in d.iterdir():
            if path.is_file() and (path.suffix.lower() in (".json", ".lstj")):
                shutil.copyfile(path, output_dir / path.name)
    if options:
        set_options(output_dir, options, model_type)
    write_json_records(output_dir / CHANNELS_JSON, channels + vfos)
    write_json_records(output_dir / TALKGROUPS_JSON, [talkgroup_to_json(r) for r in talkgroup_rows])
    write_json_records(output_dir / ZONES_JSON, zones)
    write_json_records(output_dir / ZONE_MEMBERS_JSON, zone_members)
    write_json_records(output_dir / SCANLISTS_JSON, names)
    write_json_records(output_dir / SCANLIST_SETTINGS_JSON, settings)
    write_json_records(output_dir / SCANLIST_COUNTS_JSON, counts)
    write_json_records(output_dir / SCANLIST_CHANNELS_JSON, scan_channels)
    write_json_records(output_dir / SCANLIST_ZONES_JSON, scan_zones)
    write_json_records(output_dir / GPS_ROAMING_JSON, gps)
    if contacts is not None:
        write_json_records(output_dir / DIGITAL_CONTACTS_JSON, contacts)
    if nxdn is not None:
        write_json_records(output_dir / NXDN_CONTACTS_JSON, nxdn)
    if fm is not None:
        write_json_records(output_dir / FM_JSON, fm)
    if am is not None:
        channels_am, zones_am, members_am, scans_am = am
        write_json_records(output_dir / AM_JSON, channels_am)
        if zones_am is not None:
            write_json_records(output_dir / AM_ZONES_JSON, zones_am)
            write_json_records(output_dir / AM_ZONE_MEMBERS_JSON, members_am)
            write_json_records(output_dir / AM_ZONE_SCAN_JSON, scans_am)
    write_import_csvs(csv_dir, output_dir, model)
    logger.info(
        "Wrote Anytone %s JSON codeplug to '%s': %d channels, %d zones, %d scan lists, "
        "%d talkgroups, %d digital contacts; settings from '%s'",
        model_type,
        output_dir,
        len(channels),
        len(zones),
        len(names),
        len(talkgroup_rows),
        len(contacts or ()),
        "', '".join(map(str, base_dirs)),
    )
    return output_dir


# Contact lists come from the build (dzcb.contacts), and hold other people's
# names: never kept as settings
CONTACT_FILES = ("PrivateContacts.json", "PrivateRxContacts.json", DIGITAL_CONTACTS_JSON)
# Settings files are small; a bigger file is probably a contact list
SETTINGS_MAX_BYTES = 2 * 1024 * 1024


COMMON = "common"


def _is_export(path):
    return path.is_dir() and bool(list(path.glob("*.LSTJ")))


def _settings_files(export_dir):
    """
    The settings of a CPS JSON export as {name: bytes}. Left out: the tables
    the build generates (except the VFO channels), contact lists, and any file
    over SETTINGS_MAX_BYTES.
    """
    files = {}
    for path in sorted(export_dir.iterdir()):
        if not path.is_file() or path.suffix.lower() not in (".json", ".lstj"):
            continue
        if path.name == CHANNELS_JSON:
            vfos = [c for c in read_json_records(path) if int(c.get("ID", 0)) >= VFO_FIRST_ID]
            files[path.name] = _records_bytes(vfos)
        elif path.name in GENERATED:
            continue
        elif path.name in CONTACT_FILES:
            files[path.name] = b""
        elif path.stat().st_size > SETTINGS_MAX_BYTES:
            logger.warning(
                "%s is %d bytes, too big for a settings file (a contact list?); left out",
                path.name,
                path.stat().st_size,
            )
        else:
            files[path.name] = path.read_bytes()
    return files


def _settings_file_names(folder):
    return {
        p.name: p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in (".json", ".lstj")
    } if folder.is_dir() else {}


def settings_bases(settings_dir):
    """
    {model type: [folders]} for a settings folder: a single CPS JSON export
    or settings folder, or the shared layout extract_settings writes (common/
    plus one folder per model type), whose base is [common, model].
    """
    settings_dir = Path(settings_dir)
    if _is_export(settings_dir):
        return {read_model(settings_dir): [settings_dir]}
    common = settings_dir / COMMON
    bases = {}
    for sub in sorted(settings_dir.iterdir()) if settings_dir.is_dir() else ():
        if sub.name != COMMON and _is_export(sub):
            bases[read_model([common, sub])] = [common, sub] if common.is_dir() else [sub]
    return bases


def extract_settings(export_dir, settings_dir, keep_shared=False):
    """
    Keep the settings of a CPS JSON export in settings_dir, for use as the
    base of csv_to_anytone_json, shared across radio models: files identical
    in every model's settings go in settings_dir/common, the rest in a folder
    per model type (settings_dir/D890UV, ...). Settings of other models
    already there are kept, and the split is redone. Left out: the tables the
    build generates (except the VFO channels), contact lists, and any file
    over SETTINGS_MAX_BYTES.

    With keep_shared, files already in settings_dir/common keep their shared
    version rather than the export's: a radio joining the others (or with old
    defaults) takes their settings.

    :return: names of this model's settings files
    """
    export_dir, settings_dir = Path(export_dir), Path(settings_dir)
    if not _is_export(export_dir):
        raise ValueError("{} is not a CPS JSON export (no .LSTJ index)".format(export_dir))
    check_radio_read(export_dir)
    warn_factory_aprs(export_dir)
    model_type = read_model(export_dir)
    settings_dir.mkdir(parents=True, exist_ok=True)

    # every model's full settings: what's there now, then this export
    models = {}
    for other, folders in settings_bases(settings_dir).items():
        files = {}
        for folder in folders:
            files.update({n: p.read_bytes() for n, p in _settings_file_names(folder).items()})
        models[other] = files
    models[model_type] = _settings_files(export_dir)
    if keep_shared:
        shared = _settings_file_names(settings_dir / COMMON)
        kept = sorted(n for n in models[model_type] if n in shared and n not in CONTACT_FILES)
        for n in kept:
            models[model_type][n] = shared[n].read_bytes()
        logger.info("%s takes the shared version of %d files", model_type, len(kept))

    # shared: same bytes in every model (needs two models to compare)
    names = set.intersection(*(set(f) for f in models.values()))
    common = {
        n: models[model_type][n]
        for n in names
        if len(models) > 1 and len({f[n] for f in models.values()}) == 1
    }

    # rewrite: old layout files (top level, common, model folders) go first
    for folder in [settings_dir, settings_dir / COMMON] + [settings_dir / m for m in models]:
        for path in _settings_file_names(folder).values():
            path.unlink()
    if common:
        (settings_dir / COMMON).mkdir(exist_ok=True)
        for n, data in common.items():
            (settings_dir / COMMON / n).write_bytes(data)
    for other, files in models.items():
        (settings_dir / other).mkdir(exist_ok=True)
        for n, data in files.items():
            if n not in common:
                (settings_dir / other / n).write_bytes(data)
    for folder in [settings_dir / COMMON] + [settings_dir / m for m in models]:
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
    logger.info(
        "Kept %d %s settings files from '%s' in '%s' (%d shared by %s)",
        len(models[model_type]),
        model_type,
        export_dir,
        settings_dir,
        len(common),
        ", ".join(sorted(models)),
    )
    return sorted(models[model_type])


def _zone_members(folder):
    members = {}
    for r in read_json_records(folder / ZONE_MEMBERS_JSON):
        members.setdefault(r["zoneId"], []).append(r["CH_Index"])
    return members


def _comparable(name, records):
    """Records without differences that mean nothing: unused GPS rows, and offsets CPS writes unrounded."""
    if name == GPS_ROAMING_JSON:
        return [r for r in records if r.get("OnOff") == "1"]
    if name == CHANNELS_JSON:
        return [
            dict(r, Offset_Fre=_mhz(r["Offset_Fre"]) if r.get("Offset_Fre") else r.get("Offset_Fre"))
            for r in records
            if int(r["ID"]) < VFO_FIRST_ID
        ]
    return records


def compare_export(json_dir, export_dir, examples=5):
    """
    What CPS changed when it imported a JSON codeplug: compare the build's folder with a JSON export made after the import. Returns lines of text, none when everything arrived.

    Zones are reported by member list. CPS overwrites a zone only as far as the new list goes, so a zone that was longer before the import keeps its old last members, which now point at unrelated channels.
    """
    json_dir, export_dir = Path(json_dir), Path(export_dir)
    if read_model(json_dir) != read_model(export_dir):
        raise ValueError("{} is a {}, {} a {}".format(json_dir, read_model(json_dir), export_dir, read_model(export_dir)))
    report = []

    names = {z["ID"]: z["ZoneName"] for z in read_json_records(json_dir / ZONES_JSON)}
    built, got = _zone_members(json_dir), _zone_members(export_dir)
    leftover = {
        z: len(got[z]) - len(m) for z, m in built.items() if len(got.get(z, ())) > len(m) and got[z][: len(m)] == m
    }
    changed = [z for z, m in built.items() if z not in leftover and got.get(z) != m]
    extra = [z for z in got if z not in built]
    if leftover:
        report.append("{} zones kept channels from the zones the radio had before:".format(len(leftover)))
        report += ["  {}: {} extra".format(names[z], n) for z, n in leftover.items()]
    if changed:
        report.append("{} zones have other channels: {}".format(len(changed), ", ".join(names[z] for z in changed)))
    if extra:
        report.append("{} zones aren't in the build".format(len(extra)))

    for path in sorted(json_dir.glob("*.json")):
        name = path.name
        if name == ZONE_MEMBERS_JSON:
            continue
        other = export_dir / name
        if not other.exists():
            report.append("{}: not in the export".format(name))
            continue
        a, b = _comparable(name, read_json_records(path)), _comparable(name, read_json_records(other))
        if len(a) != len(b):
            report.append("{}: {} records, {} in the export".format(name, len(a), len(b)))
        fields = {}
        for ix, (x, y) in enumerate(zip(a, b), 1):
            for key in x:
                # a zone's count follows its members, reported above
                if name == ZONES_JSON and key == "CH_Count":
                    continue
                if x[key] != y.get(key):
                    fields.setdefault(key, []).append("{}: {} -> {}".format(ix, x[key] or "''", y.get(key) or "''"))
        for key, diffs in fields.items():
            more = " and {} more".format(len(diffs) - examples) if len(diffs) > examples else ""
            report.append("{} {}: record {}{}".format(name, key, ", ".join(diffs[:examples]), more))
    return report


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description="Anytone CPS JSON codeplugs")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="convert an 890 CSV codeplug to a JSON codeplug")
    build.add_argument("csv_dir", help="directory of 890 or 578 CSV files (Channel.CSV, ...)")
    build.add_argument(
        "base_dir", nargs="+", help="settings: a CPS JSON export, or common/ and a model folder of 'settings'"
    )
    build.add_argument("output_dir")
    settings = sub.add_parser(
        "settings", help="keep the settings of a CPS JSON export, shared with the other models'"
    )
    settings.add_argument("export_dir", help="a CPS JSON export (folder with a .LSTJ file)")
    settings.add_argument("settings_dir", help="settings folder: common/ plus a folder per model")
    settings.add_argument(
        "--keep-shared",
        action="store_true",
        help="files already shared in settings_dir/common keep their shared version, not the export's",
    )
    check = sub.add_parser("check", help="after importing a JSON codeplug, list what the CPS changed")
    check.add_argument("json_dir", help="the JSON codeplug that was imported")
    check.add_argument("export_dir", help="a CPS JSON export made after the import")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    if args.command == "build":
        csv_to_anytone_json(args.csv_dir, args.base_dir, args.output_dir)
    elif args.command == "check":
        report = compare_export(args.json_dir, args.export_dir)
        print("\n".join(report) or "The export matches the build")
    else:
        extract_settings(args.export_dir, args.settings_dir, keep_shared=args.keep_shared)


if __name__ == "__main__":
    main()
