"""
dzcb.anytone_json - Anytone CPS JSON codeplugs (890 CPS 1.06 "Export JSON")

CPS 1.06 exports a codeplug as about 90 JSON files plus an index (.LSTJ). The
files hold the radio's memory layout: enumerations are numbers, tones are
table indexes, and channels, zones, scan lists and talkgroups refer to each
other by 0-based position.

This module translates an Anytone 890 CSV codeplug (as dzcb writes it, or as
CPS exports it) into that JSON layout. Everything that isn't codeplug data
(optional settings, keys, APRS, alert tones, ...) comes from a base JSON
export of your own radio, copied unchanged, so a JSON codeplug carries the
radio's settings along with dzcb's channels.

Layouts were taken from 890 CPS 1.06 exports of the same codeplug in CSV and
JSON. Values that export never showed (A+D channel types, inverted DCS,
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
GPS_ROAMING_JSON = "STR_ZONE_BARS.json"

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

# Channel IDs from here up are the VFOs, kept from the base export
VFO_FIRST_ID = 4001
# Members stored per scan list; unused slots are -1
SCANLIST_SLOTS = 100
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
SQUELCH = {"Carrier": "0", "CTCSS/DCS": "1"}
SLOT = {"1": "0", "2": "1"}
# Busy Lock/TX Permit; the export only showed these three
TX_PERMIT = {"Off": "0", "Always": "0", "Same Color Code": "3"}
CALL_TYPE = {"Private Call": "0", "Group Call": "1", "All Call": "2"}
CALL_ALERT = {"None": "0"}
SCAN_MODE = {"Off": "0"}
REVERT_CHANNEL = {"Selected": "0"}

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
    "NxdnGroupId": "255", "NxdnIdNum": "0", "NxdnStateNum": "0",
}
# JSON key order of a channel record, as CPS writes it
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
    "Name", "simplex", "set_tdma_item_en", "TXCC",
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


def write_json_records(path, records):
    """Write records the way CPS does; an empty table is an empty file."""
    with Path(path).open("w", encoding=ENCODING, newline="") as f:
        if not records:
            return
        f.write("[" + NEWLINE)
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + NEWLINE)
        f.write("]" + NEWLINE)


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


def channel_template(base_channels):
    """
    Values for the channel fields dzcb doesn't set: the most common value of
    each field in the base export's channels, else CHANNEL_DEFAULTS.
    """
    template = dict(CHANNEL_DEFAULTS)
    channels = [c for c in base_channels if int(c.get("ID", 0)) < VFO_FIRST_ID]
    for key in CHANNEL_KEYS:
        if key in CHANNEL_GENERATED:
            continue
        values = Counter(c[key] for c in channels if key in c)
        if values:
            template[key] = values.most_common(1)[0][0]
    return template


def channel_to_json(row, template, talkgroup_index, scanlist_index):
    """One Channel.CSV row -> one ChannelDadas.json record."""
    rx = float(row["Receive Frequency"])
    tx = float(row["Transmit Frequency"])
    offset = round(tx - rx, 5)
    dec_type, dec_ctcss, dec_dcs = encode_tone(row["CTCSS/DCS Decode"], "CTCSS/DCS Decode")
    enc_type, enc_ctcss, enc_dcs = encode_tone(row["CTCSS/DCS Encode"], "CTCSS/DCS Encode")
    repeater_slot = row.get("DMR MODE", "0") == "1"
    contact = row.get("Contact/Talk Group", "")
    scanlist = row.get("Scan List", "None")
    record = dict(template)
    record.update(
        {
            "ID": str(int(row["No."])),
            "Valid": "1",
            "RX_Fre": _mhz(rx),
            "Dup": "0" if offset == 0 else ("1" if offset > 0 else "2"),
            "Offset_Fre": _mhz(rx) if offset == 0 else _mhz(abs(offset)),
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
            "CC": row["RX Color Code"],
            "Slot": _lookup(SLOT, row["Slot"], "Slot"),
            "Name": row["Channel Name"],
            "simplex": "0" if repeater_slot else "1",
            "set_tdma_item_en": "1" if repeater_slot else "0",
            "TXCC": row.get("txcc", row["RX Color Code"]),
        }
    )
    return {key: record[key] for key in CHANNEL_KEYS}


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


def _members(row, prefix):
    names = row[prefix].split("|") if row[prefix] else []
    rx = row[prefix + " RX Frequency"].split("|") if row[prefix] else []
    return list(zip(names, rx))


def _channel_key(name, rx):
    return name, _mhz(rx) if rx else ""


def zones_to_json(zone_rows, channel_index):
    zones, members = [], []
    for ix, row in enumerate(zone_rows):
        zone_id = str(ix + 1)
        member_ix = [channel_index[_channel_key(n, rx)] for n, rx in _members(row, "Zone Channel Member")]
        a = channel_index.get(_channel_key(row["A Channel"], row.get("A Channel RX Frequency")), 0)
        b = channel_index.get(_channel_key(row["B Channel"], row.get("B Channel RX Frequency")), 0)
        zones.append(
            {
                "ID": zone_id,
                "Valid": "1",
                "CurWorkCH": str(a),
                "CurWorkCH_Sub": str(b),
                "CH_Count": str(len(member_ix)),
                "ZoneName": row["Zone Name"],
                "hide": (row.get("Zone Hide ") or row.get("Zone Hide") or "0").strip(),
                "count": "0",
            }
        )
        members.extend({"zoneId": zone_id, "CH_Index": str(m)} for m in member_ix)
    return zones, members


def scanlists_to_json(scan_rows, channel_index):
    names, settings, counts, channels, zones = [], [], [], [], []
    for ix, row in enumerate(scan_rows):
        list_id = str(ix + 1)
        member_ix = [channel_index[_channel_key(n, rx)] for n, rx in _members(row, "Scan Channel Member")]
        if len(member_ix) > SCANLIST_SLOTS:
            raise UnsupportedValue(
                "Scan list {!r} has {} channels; the radio holds {}".format(
                    row["Scan List Name"], len(member_ix), SCANLIST_SLOTS
                )
            )
        for field in ("Priority Channel Select", "Priority Channel 1", "Priority Channel 2"):
            if row.get(field, "Off") not in ("", "Off"):
                raise UnsupportedValue("{} {!r} has no known JSON encoding".format(field, row[field]))
        names.append({"ID": list_id, "Valid": "1", "Name": row["Scan List Name"], "Reserved_Name": ""})
        settings.append(
            {
                "ScanList_id": list_id,
                "Scn_Mode": _lookup(SCAN_MODE, row["Scan Mode"], "Scan Mode"),
                "Scn_PriorityCh": "0",
                "Scn_PriorityCH1": "0",
                "Scn_PriorityCH2": "0",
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
        counts.append({"ScanList_id": list_id, "CH_Count": str(len(member_ix))})
        slots = member_ix + [-1] * (SCANLIST_SLOTS - len(member_ix))
        channels.extend({"ScanList_id": list_id, "CH_Index": str(m)} for m in slots)
        zones.extend({"ScanList_id": list_id, "Zone_Index": "0"} for _ in slots)
    return names, settings, counts, channels, zones


def gps_roaming_to_json(rows):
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
    return points + [dict(GPS_ROAMING_FILLER) for _ in range(GPS_ROAMING_FILLER_ROWS)]


def csv_to_anytone_json(csv_dir, base_dir, output_dir):
    """
    Write a CPS 1.06 JSON codeplug to output_dir from an 890 CSV codeplug in
    csv_dir. Every file of the base JSON export in base_dir is copied first;
    the channel, zone, scan list, talkgroup and GPS roaming tables are then
    replaced with the CSV codeplug's.

    Contact lists stay CSV: import DMRDigitalContactList.CSV and
    NXDigitalContactList.CSV in CPS as before.
    """
    csv_dir, base_dir, output_dir = Path(csv_dir), Path(base_dir), Path(output_dir)
    if not list(base_dir.glob("*.LSTJ")):
        raise ValueError("{} is not a CPS JSON export (no .LSTJ index)".format(base_dir))

    base_channels = read_json_records(base_dir / CHANNELS_JSON) if (base_dir / CHANNELS_JSON).exists() else []
    vfos = [c for c in base_channels if int(c.get("ID", 0)) >= VFO_FIRST_ID]
    template = channel_template(base_channels)

    talkgroup_rows = read_csv(csv_dir / "DMRTalkGroups.CSV")
    channel_rows = read_csv(csv_dir / "Channel.CSV")
    zone_rows = read_csv(csv_dir / "DMRZone.CSV")
    scan_rows = read_csv(csv_dir / "ScanList.CSV")

    talkgroup_index = {row["Name"]: ix for ix, row in enumerate(talkgroup_rows)}
    scanlist_index = {row["Scan List Name"]: ix for ix, row in enumerate(scan_rows)}
    channel_index = {}
    channels = []
    for ix, row in enumerate(channel_rows):
        if int(row["No."]) >= VFO_FIRST_ID:
            continue
        channel_index[_channel_key(row["Channel Name"], row["Receive Frequency"])] = ix
        channels.append(channel_to_json(row, template, talkgroup_index, scanlist_index))

    zones, zone_members = zones_to_json(zone_rows, channel_index)
    names, settings, counts, scan_channels, scan_zones = scanlists_to_json(scan_rows, channel_index)

    gps_csv = csv_dir / "GPSRoaming.CSV"
    # without GPSRoaming.CSV (no roaming points) the table is all unused memory
    gps = gps_roaming_to_json(read_csv(gps_csv) if gps_csv.exists() else [])

    # every table is built; now write: the base export, then dzcb's tables
    output_dir.mkdir(parents=True, exist_ok=True)
    for path in base_dir.iterdir():
        if path.is_file() and (path.suffix.lower() in (".json", ".lstj")):
            shutil.copyfile(path, output_dir / path.name)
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
    logger.info(
        "Wrote Anytone JSON codeplug to '%s': %d channels, %d zones, %d scan lists, "
        "%d talkgroups; settings from '%s'",
        output_dir,
        len(channels),
        len(zones),
        len(names),
        len(talkgroup_rows),
        base_dir,
    )
    return output_dir


# Contact lists come from the build (dzcb.contacts), and hold other people's
# names: never kept as settings
CONTACT_FILES = ("PrivateContacts.json", "PrivateRxContacts.json")
# Settings files are small; a bigger file is probably a contact list
SETTINGS_MAX_BYTES = 2 * 1024 * 1024


def extract_settings(export_dir, settings_dir):
    """
    Copy the settings of a CPS JSON export into settings_dir, for use as the
    base of csv_to_anytone_json. Left out: the tables the build generates
    (except the VFO channels), contact lists, and any file over
    SETTINGS_MAX_BYTES. Earlier JSON files in settings_dir are removed first.

    :return: names of the files written
    """
    export_dir, settings_dir = Path(export_dir), Path(settings_dir)
    if not list(export_dir.glob("*.LSTJ")):
        raise ValueError("{} is not a CPS JSON export (no .LSTJ index)".format(export_dir))
    settings_dir.mkdir(parents=True, exist_ok=True)
    for old in settings_dir.iterdir():
        if old.is_file() and old.suffix.lower() in (".json", ".lstj"):
            old.unlink()
    written = []
    for path in sorted(export_dir.iterdir()):
        if not path.is_file() or path.suffix.lower() not in (".json", ".lstj"):
            continue
        dest = settings_dir / path.name
        if path.name == CHANNELS_JSON:
            vfos = [c for c in read_json_records(path) if int(c.get("ID", 0)) >= VFO_FIRST_ID]
            write_json_records(dest, vfos)
        elif path.name in GENERATED:
            continue
        elif path.name in CONTACT_FILES:
            write_json_records(dest, [])
        elif path.stat().st_size > SETTINGS_MAX_BYTES:
            logger.warning(
                "%s is %d bytes, too big for a settings file (a contact list?); left out",
                path.name,
                path.stat().st_size,
            )
            continue
        else:
            shutil.copyfile(path, dest)
        written.append(path.name)
    logger.info("Wrote %d settings files from '%s' to '%s'", len(written), export_dir, settings_dir)
    return written


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description="Anytone CPS 1.06 JSON codeplugs")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="convert an 890 CSV codeplug to a JSON codeplug")
    build.add_argument("csv_dir", help="directory of 890 CSV files (Channel.CSV, DMRZone.CSV, ...)")
    build.add_argument("base_dir", help="settings: a CPS JSON export, or the output of 'settings'")
    build.add_argument("output_dir")
    settings = sub.add_parser("settings", help="keep the settings of a CPS JSON export")
    settings.add_argument("export_dir", help="a CPS JSON export (folder with a .LSTJ file)")
    settings.add_argument("settings_dir")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    if args.command == "build":
        csv_to_anytone_json(args.csv_dir, args.base_dir, args.output_dir)
    else:
        extract_settings(args.export_dir, args.settings_dir)


if __name__ == "__main__":
    main()
