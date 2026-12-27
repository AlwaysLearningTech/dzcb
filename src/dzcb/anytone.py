"""
Write series of CSV files acceptable for import into Anytone CPS tool

Supported CPS versions

    578: 1.11, 1.21, 1.22
    868: 1.39
    878: 1.21, 4.00
    890: 1.05, 1.06 (alias 890_1_03)

Field lists and default values for 578 1.21 and 1.22, 878 4.00 and 890 1.05 are taken
from files exported by those CPS versions. 890 CPS 1.06 exports the same columns as
1.05. Every field is quoted, as CPS quotes every field in its own exports.

"""
import csv
import enum
import logging
from pathlib import Path
import re

from dzcb import AMATEUR_220, COMMERCIAL_UHF, COMMERCIAL_VHF
from dzcb.model import AnalogChannel, Bandwidth, DigitalChannel, uniquify_contacts

logger = logging.getLogger(__name__)

NAME_MAX = 16
SCANLIST_MAX = 50
OFF = "Off"
ON = "On"
NONE = "None"

value_replacements = {
    None: NONE,
    False: OFF,
    True: ON,
}

format_frequency = "{:.5f}".format
format_channel_type = {
    AnalogChannel: "A-Analog",
    DigitalChannel: "D-Digital",
}.get


def format_member_list(members, list_name, expand_members=False):
    d = {list_name: "|".join(m.short_name for m in members)}
    if expand_members:
        d.update(
            {
                list_name
                + " RX Frequency": "|".join(
                    format_frequency(m.frequency) for m in members
                ),
                list_name
                + " TX Frequency": "|".join(
                    format_frequency(m.frequency + m.offset) for m in members
                ),
            }
        )
    return d


def replace_field_names(d, model):
    for orig, repl in model.get("replace_field_names", {}).items():
        if orig in d:
            d[repl] = d[orig]
            del d[orig]
    return d


def remove_fields(d, model):
    for f in model.get("remove_fields", []):
        if f in d:
            del d[f]
    return d


class DMR_MODE(enum.Enum):
    SIMPLEX = 0
    REPEATER = 1
    DUAL_SLOT = 2

    @classmethod
    def value_from(cls, channel):
        if abs(channel.offset) > 0:
            return cls.REPEATER.value
        return cls.SIMPLEX.value


class TXPermit(enum.Enum):
    ALWAYS = "Always"
    CHANNELFREE = "ChannelFree"
    SAMECOLOR = "Same Color Code"
    DIFFERENTCOLOR = "Different Color Code"

    @classmethod
    def value_from(cls, channel):
        if abs(channel.offset) > 0:
            return cls.SAMECOLOR.value
        return cls.ALWAYS.value


# 578/868/878 Common Talkgroups.CSV format
talkgroup_fields = ("No.", "Radio ID", "Name", "Call Type", "Call Alert")
talkgroup_filename = "TalkGroups.CSV"
talkgroup_filename_578_1_11 = "ContactTalkGroups.CSV"

# Newer CPS versions carry location / remarks columns for each talkgroup
talkgroup_fields_578_1_21 = (
    "No.",
    "Radio ID",
    "Name",
    "City",
    "State",
    "Remarks",
    "Call Type",
    "Call Alert",
)
talkgroup_fields_878_4_00 = (
    "No.",
    "Radio ID",
    "Callsign",
    "Name",
    "City",
    "State",
    "Country",
    "Remarks",
    "Call Type",
    "Call Alert",
)
talkgroup_filename_890 = "DMRTalkGroups.CSV"
# 578 CPS 1.22 uses the 878 4.00 talkgroup columns
talkgroup_fields_578_1_22 = talkgroup_fields_878_4_00

channel_fields_578_1_11 = {
    "No.": None,
    "Channel Name": None,
    "Receive Frequency": None,
    "Transmit Frequency": None,
    "Channel Type": None,
    "Transmit Power": "High",
    "Band Width": "25K",
    "CTCSS/DCS Decode": OFF,
    "CTCSS/DCS Encode": OFF,
    "Contact": "",
    "Contact Call Type": "Group Call",
    "Contact TG/DMR ID": "0",
    "Radio ID": "",
    "Busy Lock/TX Permit": "Always",
    "Squelch Mode": "Carrier",
    "Optional Signal": OFF,
    "DTMF ID": "1",
    "2Tone ID": "1",
    "5Tone ID": "1",
    "PTT ID": OFF,
    "Color Code": "1",
    "Slot": "1",
    "Scan List": NONE,
    "Receive Group List": NONE,
    "PTT Prohibit": OFF,
    "Reverse": OFF,
    "TDMA": OFF,
    "TDMA Adaptive": OFF,
    "AES Digital Encryption": "Normal Encryption",
    "Digital Encryption": OFF,
    "Call Confirmation": OFF,
    "Talk Around(Simplex)": OFF,
    "Work Alone": OFF,
    "Custom CTCSS": "251.1",
    "2TONE Decode": "0",
    "Ranging": OFF,
    "Simplex": OFF,
    "Digi APRS RX": OFF,
    "Analog APRS PTT Mode": OFF,
    "Digital APRS PTT Mode": OFF,
    "APRS Report Type": OFF,
    "Digital APRS Report Channel": "1",
    "Correct Frequency[Hz]": "0",
    "SMS Confirmation": OFF,
    "Exclude Channel From Roaming": "0",
    "DMR MODE": "0",
    "DataACK Disable": "0",
    "R5toneBot": "0",
    "R5ToneEot": "0",
}
channel_fields_868_1_39 = {
    "No.": None,
    "Channel Name": None,
    "Receive Frequency": None,
    "Transmit Frequency": None,
    "Channel Type": None,
    "Transmit Power": "High",
    "Band Width": "25K",
    "CTCSS/DCS Decode": OFF,
    "CTCSS/DCS Encode": OFF,
    "Contact": "",
    "Contact Call Type": "Group Call",
    "Radio ID": "",
    "Busy Lock/TX Permit": "Always",
    "Squelch Mode": "Carrier",
    "Optional Signal": OFF,
    "DTMF ID": "1",
    "2Tone ID": "1",
    "5Tone ID": "1",
    "PTT ID": OFF,
    "Color Code": "1",
    "Slot": "1",
    "CH Scan List": NONE,
    "Receive Group List": NONE,
    "TX Prohibit": OFF,
    "Reverse": OFF,
    "Simplex TDMA": OFF,
    "TDMA Adaptive": OFF,
    "Encryption Type": "Normal Encryption",
    "Digital Encryption": OFF,
    "Call Confirmation": OFF,
    "Talk Around": OFF,
    "Work Alone": OFF,
    "Custom CTCSS": "251.1",
    "2TONE Decode": "0",
    "Ranging": OFF,
    "Through Mode": OFF,
    "APRS Report": OFF,
    "APRS Report Channel": "1",
}
channel_fields_878_1_21 = {
    "No.": None,
    "Channel Name": None,
    "Receive Frequency": None,
    "Transmit Frequency": None,
    "Channel Type": None,
    "Transmit Power": "High",
    "Band Width": "25K",
    "CTCSS/DCS Decode": OFF,
    "CTCSS/DCS Encode": OFF,
    "Contact": "",
    "Contact Call Type": "Group Call",
    "Contact TG/DMR ID": "0",
    "Radio ID": "",
    "Busy Lock/TX Permit": "Always",
    "Squelch Mode": "Carrier",
    "Optional Signal": OFF,
    "DTMF ID": "1",
    "2Tone ID": "1",
    "5Tone ID": "1",
    "PTT ID": OFF,
    "Color Code": "1",
    "Slot": "1",
    "Scan List": NONE,
    "Receive Group List": NONE,
    "PTT Prohibit": OFF,
    "Reverse": OFF,
    "Simplex TDMA": OFF,
    "Slot Suit": OFF,
    "AES Digital Encryption": "Normal Encryption",
    "Digital Encryption": OFF,
    "Call Confirmation": OFF,
    "Talk Around(Simplex)": OFF,
    "Work Alone": OFF,
    "Custom CTCSS": "251.1",
    "2TONE Decode": "0",
    "Ranging": OFF,
    "Through Mode": OFF,
    "Digi APRS RX": OFF,
    "Analog APRS PTT Mode": OFF,
    "Digital APRS PTT Mode": OFF,
    "APRS Report Type": OFF,
    "Digital APRS Report Channel": "1",
    "Correct Frequency[Hz]": "0",
    "SMS Confirmation": OFF,
    "Exclude Channel From Roaming": "0",
    "DMR MODE": "0",
    "DataACK Disable": "0",
    "R5toneBot": "0",
    "R5ToneEot": "0",
}
channel_fields_578_1_21 = {
    "No.": None,
    "Channel Name": None,
    "Receive Frequency": None,
    "Transmit Frequency": None,
    "Channel Type": None,
    "Transmit Power": "High",
    "Band Width": "25K",
    "CTCSS/DCS Decode": OFF,
    "CTCSS/DCS Encode": OFF,
    "Contact": "",
    "Contact Call Type": "Group Call",
    "Contact TG/DMR ID": "0",
    "Radio ID": "",
    "Busy Lock/TX Permit": "Always",
    "Squelch Mode": "Carrier",
    "Optional Signal": OFF,
    "DTMF ID": "1",
    "2Tone ID": "1",
    "5Tone ID": "1",
    "PTT ID": OFF,
    "Color Code": "1",
    "Slot": "1",
    "Scan List": NONE,
    "Receive Group List": NONE,
    "PTT Prohibit": OFF,
    "Reverse": OFF,
    "TDMA": OFF,
    "TDMA Adaptive": OFF,
    "AES Digital Encryption": "Normal Encryption",
    "Digital Encryption": OFF,
    "Call Confirmation": OFF,
    "Talk Around(Simplex)": OFF,
    "Work Alone": OFF,
    "Custom CTCSS": "251.1",
    "2TONE Decode": "1",
    "Ranging": OFF,
    "Simplex": ON,
    "APRS RX": OFF,
    "Analog APRS PTT Mode": OFF,
    "Digital APRS PTT Mode": OFF,
    "APRS Report Type": OFF,
    "Digital APRS Report Channel": "1",
    "Correct Frequency[Hz]": "0",
    "SMS Confirmation": OFF,
    "Exclude Channel From Roaming": "0",
    "DMR MODE": "0",
    "DataACK Disable": "0",
    "R5toneBot": "0",
    "R5ToneEot": "0",
    "Auto Scan": "0",
    "Send Talker Alias": "0",
    "ARC4": "0",
    "ex_emg_kind": "0",
}
# 578 CPS 1.22 (firmware 2.09) renames the contact and color code columns and
# adds AnaAprsTxPath and TXCC; everything else matches 1.21
_CHANNEL_RENAMES_578_1_22 = {
    "Contact": "Contact/TG",
    "Contact Call Type": "Contact/TG Call Type",
    "Contact TG/DMR ID": "Contact/TG TG/DMR ID",
    "Color Code": "Rx Color Code",
}
channel_fields_578_1_22 = {
    _CHANNEL_RENAMES_578_1_22.get(name, name): default
    for name, default in channel_fields_578_1_21.items()
}
channel_fields_578_1_22.update({"AnaAprsTxPath": "0", "TXCC": "1"})

channel_fields_878_4_00 = {
    "No.": None,
    "Channel Name": None,
    "Receive Frequency": None,
    "Transmit Frequency": None,
    "Channel Type": None,
    "Transmit Power": "High",
    "Band Width": "25K",
    "CTCSS/DCS Decode": OFF,
    "CTCSS/DCS Encode": OFF,
    "Contact": "",
    "Contact Call Type": "Group Call",
    "Contact TG/DMR ID": "0",
    "Radio ID": "",
    "Busy Lock/TX Permit": "Always",
    "Squelch Mode": "Carrier",
    "Optional Signal": OFF,
    "DTMF ID": "1",
    "2Tone ID": "1",
    "5Tone ID": "1",
    "PTT ID": OFF,
    "RX Color Code": "1",
    "Slot": "1",
    "Scan List": NONE,
    "Receive Group List": NONE,
    "PTT Prohibit": OFF,
    "Reverse": OFF,
    "Simplex TDMA": OFF,
    "Slot Suit": OFF,
    "AES Digital Encryption": "Normal Encryption",
    "Digital Encryption": OFF,
    "Call Confirmation": OFF,
    "Talk Around(Simplex)": OFF,
    "Work Alone": OFF,
    "Custom CTCSS": "251.1",
    "2TONE Decode": "1",
    "Ranging": OFF,
    "Through Mode": ON,
    "APRS RX": OFF,
    "Analog APRS PTT Mode": OFF,
    "Digital APRS PTT Mode": OFF,
    "APRS Report Type": OFF,
    "Digital APRS Report Channel": "1",
    "Correct Frequency[Hz]": "0",
    "SMS Confirmation": OFF,
    "Exclude channel from roaming": "0",
    "DMR MODE": "0",
    "DataACK Disable": "0",
    "R5toneBot": "0",
    "R5ToneEot": "0",
    "Auto Scan": "0",
    "Ana Aprs Mute": "0",
    "Send Talker Alias": "0",
    "AnaAprsTxPath": "0",
    "ARC4": "0",
    "ex_emg_kind": "0",
    "TxCC": "1",
}
channel_fields_890_1_05 = {
    "No.": None,
    "Channel Name": None,
    "Receive Frequency": None,
    "Transmit Frequency": None,
    "Channel Type": None,
    "Transmit Power": "High",
    "Band Width": "25K",
    "CTCSS/DCS Decode": OFF,
    "CTCSS/DCS Encode": OFF,
    "Contact/Talk Group": "",
    "Contact/Talk Group Call Type": "Group Call",
    "Contact/Talk Group TG/DMR ID": "0",
    "Radio ID": "",
    "Busy Lock/TX Permit": "Always",
    "Squelch Mode": "Carrier",
    "Optional Signal": OFF,
    "DTMF ID": "1",
    "2Tone ID": "1",
    "5Tone ID": "1",
    "PTT ID": OFF,
    "RX Color Code": "1",
    "Slot": "1",
    "Scan List": NONE,
    "Receive Group List": NONE,
    "PTT Prohibit": OFF,
    "Reverse": OFF,
    "Digital Duplex": OFF,
    "Slot Suit": OFF,
    "AES Digital Encryption": "Normal Encryption",
    "Digital Encryption": OFF,
    "Call Confirmation": OFF,
    "Talk Around(Simplex)": OFF,
    "Work Alone": OFF,
    "Custom CTCSS": "251.1",
    "2TONE Decode": "1",
    "Ranging": OFF,
    "Idle TX": OFF,
    "APRS RX": OFF,
    "Analog APRS PTT Mode": OFF,
    "Digital APRS PTT Mode": OFF,
    "APRS Report Type": OFF,
    "Digital APRS Report Channel": "1",
    "Correct Frequency[Hz]": "0",
    "SMS Confirmation": OFF,
    "Exclude channel from roaming": "0",
    "DMR MODE": "0",
    "DataACK Disable": "0",
    "R5toneBot": "0",
    "R5ToneEot": "0",
    "Auto Scan": "0",
    "Ana APRS Mute": "0",
    "Send Talker Alias DMR/NX": "0",
    "AnaAprsTxPath": "0",
    "ARC4": "0",
    "ex_emg_kind": "0",
    "Rpga_Mdc": "0",
    "DisturEn": "0",
    "DisturFreq": "13",
    "dmr_crc_ignore": "0",
    "compand": "0",
    "tx_talkalaes": "0",
    "dup_call": "0",
    "tx_int": "0",
    "BtRxState": "0",
    "idle_tx": "0",
    "nxdn_wn": "1",
    "NxdnRpga": "0",
    "nxdnSqCon": "0",
    "NxdnTxBusy": "0",
    "NxDnPttId": "0",
    "EnRan": "0",
    "DeRan": "0",
    "NxdnEncry": "0",
    "NxdnGroupId": "255",
    "NxdnIdNum": "0",
    "NxdnStateNum": "0",
    "txcc": "1",
}
channel_filename = "Channel.CSV"

scanlist_fields_578_1_11 = {
    "No.": None,
    "Scan List Name": None,
    "Scan Channel Member": None,
    "Scan Channel Member RX Frequency": None,
    "Scan Channel Member TX Frequency": None,
    "Scan Mode": OFF,
    "Priority Channel Select": "Priority Channel Select1",
    "Priority Channel 1": "Current Channel",
    "Priority Channel 1 RX Frequency": "",
    "Priority Channel 1 TX Frequency": "",
    "Priority Channel 2": OFF,
    "Priority Channel 2 RX Frequency": "",
    "Priority Channel 2 TX Frequency": "",
    "Revert Channel": "Selected",
    "Look Back Time A[s]": "2.0",
    "Look Back Time B[s]": "3.0",
    "Dropout Delay Time[s]": "3.1",
    "Dwell Time[s]": "3.1",
}
scanlist_fields_868_1_39 = {
    "No.": None,
    "Scan List Name": None,
    "Scan Channel Member": None,
    "Scan Mode": OFF,
    "Priority Channel Select": "Priority Channel Select1",
    "Priority Channel 1": "Current Channel",
    "Priority Channel 2": OFF,
    "Revert Channel": "Selected",
    "Look Back Time A[s]": "2.0",
    "Look Back Time B[s]": "3.0",
    "Dropout Delay Time[s]": "3.1",
    "Dwell Time[s]": "3.1",
}
scanlist_fields_890_1_05 = dict(
    scanlist_fields_578_1_11,
    **{
        "Priority Channel Select": OFF,
        "Priority Channel 1": "",
        "Priority Channel 2": "",
        "Look Back Time A[s]": "1.5",
        "Look Back Time B[s]": "2.5",
        "Dropout Delay Time[s]": "2.9",
        "Dwell Time[s]": "2.9",
    },
)
scanlist_filename = "ScanList.CSV"

zone_fields_578_1_11 = {
    "No.": None,
    "Zone Name": None,
    "Zone Channel Member": None,
    "Zone Channel Member RX Frequency": None,
    "Zone Channel Member TX Frequency": None,
    "A Channel": None,
    "A Channel RX Frequency": None,
    "A Channel TX Frequency": None,
    "B Channel": None,
    "B Channel RX Frequency": None,
    "B Channel TX Frequency": None,
}
zone_fields_868_1_39 = {
    "No.": None,
    "Zone Name": None,
    "Zone Channel Member": None,
    "A Channel": None,
    "B Channel": None,
}
# CPS 578 1.21 / 878 4.00 / 890 1.05 export this column with a trailing space
zone_fields_578_1_21 = dict(zone_fields_578_1_11, **{"Zone Hide ": "0"})
zone_filename = "Zone.CSV"
zone_filename_890 = "DMRZone.CSV"

gps_roaming_fields = (
    "OnOff",
    "Zone",
    "Latitude Degree",
    "North or South",
    "Longtitude Degree",
    "East or West",
    "Latitude Minute",
    "Latitude Minute1",
    "Longtitude Minute",
    "Longtitude Minute1",
    "Radius(Meter)",
)
gps_roaming_filename = "GPSRoaming.CSV"
# Digital (private call) contact lists, as exported by 578 CPS 1.21/1.22,
# 878 CPS 4.00 and 890 CPS 1.05/1.06
digital_contact_fields = (
    "No.",
    "Radio ID",
    "Callsign",
    "Name",
    "City",
    "State",
    "Country",
    "Remarks",
    "Call Type",
    "Call Alert",
)
nxdn_contact_fields = (
    "RADIO_ID",
    "CALLSIGN",
    "FIRST_NAME",
    "LAST_NAME",
    "CITY",
    "STATE",
    "COUNTRY",
    "Attr",
    "TxForbid",
    "Ring",
)
# CPS text fields hold 16 characters
CONTACT_TEXT_LIMIT = 16
# except a DMR contact's city: 15 (890 CPS 1.06 and 878 CPS 4.01 JSON exports)
CONTACT_CITY_LIMIT = 15


# CPS always exports 32 rows. The 578 and 890 only use the first 16 and fill the
# rest with 0xFF; the 878 uses all 32 and marks empty rows with zone 255.
GPS_ROAMING_ROWS = 32

FM_FILENAME = "FM.CSV"
FM_FIELDS = ("No.", "Frequency[MHz]", "Scan")
# FM broadcast memories 1-100; the CPS export adds the FM VFO as No. 101
FM_SLOTS = 100
FM_NAME_LIMIT = 16


AM_AIR_FILENAME = "AMAir.CSV"
AM_ZONE_FILENAME = "AMZone.CSV"
AM_NAME_LIMIT = 16
# AM airband memories: the 578 has 100 and no zones, the 890 256 and zones
AM_578 = dict(fields=("No.", "Frequency[MHz]", "Scan", "Name"), slots=100, zones=False)
AM_890 = dict(fields=("No.", "Frequency[MHz]", "Name"), slots=256, zones=True)
AM_ZONE_FIELDS = ("No.", "Zone Name", "Zone Channel Member", "A Channel", "Scan Channel ")


SUPPORTED_RADIOS = {
    "578_1_11": dict(
        version="1.11",
        expand_members=True,
        frequency_range=(COMMERCIAL_VHF, AMATEUR_220, COMMERCIAL_UHF),
        channel=channel_fields_578_1_11,
        channel_filename=channel_filename,
        scanlist=scanlist_fields_578_1_11,
        scanlist_filename=scanlist_filename,
        zone=zone_fields_578_1_11,
        zone_filename=zone_filename,
        talkgroup=talkgroup_fields,
        talkgroup_filename=talkgroup_filename_578_1_11,
        replace_field_names={
            "Through Mode": "Simplex",
        },
        remove_fields=[],
    ),
    "868_1_39": dict(
        version="1.39",
        expand_members=False,
        frequency_range=(COMMERCIAL_VHF, COMMERCIAL_UHF),
        channel=channel_fields_868_1_39,
        channel_filename=channel_filename,
        scanlist=scanlist_fields_868_1_39,
        scanlist_filename=scanlist_filename,
        zone=zone_fields_868_1_39,
        zone_filename=zone_filename,
        talkgroup=talkgroup_fields,
        talkgroup_filename=talkgroup_filename,
        replace_field_names={
            "PTT Prohibit": "TX Prohibit",
            "Scan List": "CH Scan List",
        },
        remove_fields=["Contact TG/DMR ID", "DMR MODE"],
    ),
    "878_1_21": dict(
        version="1.21",
        expand_members=True,
        frequency_range=(COMMERCIAL_VHF, COMMERCIAL_UHF),
        channel=channel_fields_878_1_21,
        channel_filename=channel_filename,
        scanlist=scanlist_fields_578_1_11,
        scanlist_filename=scanlist_filename,
        zone=zone_fields_578_1_11,
        zone_filename=zone_filename,
        talkgroup=talkgroup_fields,
        talkgroup_filename=talkgroup_filename,
        replace_field_names={},
        remove_fields=[],
    ),
    "578_1_21": dict(
        version="1.21",
        expand_members=True,
        frequency_range=(COMMERCIAL_VHF, AMATEUR_220, COMMERCIAL_UHF),
        channel=channel_fields_578_1_21,
        channel_filename=channel_filename,
        scanlist=scanlist_fields_578_1_11,
        scanlist_filename=scanlist_filename,
        zone=zone_fields_578_1_21,
        zone_filename=zone_filename,
        talkgroup=talkgroup_fields_578_1_21,
        talkgroup_filename=talkgroup_filename_578_1_11,
        digital_contacts_filename="DigitalContactList.CSV",
        gps_roaming=True,
        replace_field_names={
            "Through Mode": "Simplex",
        },
        remove_fields=[],
    ),
    "578_1_22": dict(
        version="1.22",
        expand_members=True,
        frequency_range=(COMMERCIAL_VHF, AMATEUR_220, COMMERCIAL_UHF),
        channel=channel_fields_578_1_22,
        channel_filename=channel_filename,
        scanlist=scanlist_fields_578_1_11,
        scanlist_filename=scanlist_filename,
        zone=zone_fields_578_1_21,
        zone_filename=zone_filename,
        talkgroup=talkgroup_fields_578_1_22,
        talkgroup_filename=talkgroup_filename_578_1_11,
        digital_contacts_filename="DigitalContactList.CSV",
        gps_roaming=True,
        gps_roaming_slots=16,
        fm_fields=FM_FIELDS,
        am_airband=AM_578,
        tx_color_code_field="TXCC",
        replace_field_names={
            "Through Mode": "Simplex",
            **_CHANNEL_RENAMES_578_1_22,
        },
        remove_fields=[],
    ),
    "878_4_00": dict(
        version="4.00",
        expand_members=True,
        frequency_range=(COMMERCIAL_VHF, COMMERCIAL_UHF),
        channel=channel_fields_878_4_00,
        channel_filename=channel_filename,
        scanlist=scanlist_fields_578_1_11,
        scanlist_filename=scanlist_filename,
        zone=zone_fields_578_1_21,
        zone_filename=zone_filename,
        talkgroup=talkgroup_fields_878_4_00,
        talkgroup_filename=talkgroup_filename,
        digital_contacts_filename="DigitalContactList.CSV",
        gps_roaming=True,
        gps_roaming_empty_zone="255",
        fm_fields=FM_FIELDS,
        tx_color_code_field="TxCC",
        replace_field_names={
            "Color Code": "RX Color Code",
        },
        remove_fields=[],
    ),
    "890_1_05": dict(
        version="1.05",
        expand_members=True,
        frequency_range=(COMMERCIAL_VHF, COMMERCIAL_UHF),
        channel=channel_fields_890_1_05,
        channel_filename=channel_filename,
        scanlist=scanlist_fields_890_1_05,
        scanlist_filename=scanlist_filename,
        zone=zone_fields_578_1_21,
        zone_filename=zone_filename_890,
        talkgroup=talkgroup_fields_878_4_00,
        talkgroup_filename=talkgroup_filename_890,
        digital_contacts_filename="DMRDigitalContactList.CSV",
        nxdn_contacts_filename="NXDigitalContactList.CSV",
        gps_roaming=True,
        gps_roaming_slots=16,
        fm_fields=FM_FIELDS + ("Name",),
        am_airband=AM_890,
        tx_color_code_field="txcc",
        # CPS 1.06 writes normal DCS codes as D023N
        dcs_suffix="N",
        replace_field_names={
            "Color Code": "RX Color Code",
            "Contact": "Contact/Talk Group",
            "Contact Call Type": "Contact/Talk Group Call Type",
            "Contact TG/DMR ID": "Contact/Talk Group TG/DMR ID",
        },
        remove_fields=["Through Mode"],
    ),
}
# The 890 CPS 1.03 and 1.05 channel exports are identical
SUPPORTED_RADIOS["890_1_03"] = SUPPORTED_RADIOS["890_1_05"]

DEFAULT_SUPPORTED_RADIOS = ("578_1_11", "868_1_39", "878_1_21")


def Talkgroup_to_dict(index, talkgroup, metadata=None, fields=None):
    """
    :param metadata: callable(Talkgroup) -> dict of optional extra columns
    :param fields: the model's talkgroup columns; metadata columns the model
        doesn't have (e.g. Country on the 578) are left out
    """
    d = {
        "No.": str(index + 1),
        "Radio ID": str(talkgroup.dmrid),
        "Name": talkgroup.name,
        "Call Type": str(talkgroup.kind) + " Call",
        "Call Alert": NONE,
    }
    if metadata is not None:
        # CPS keeps 16 characters of each text field
        d.update(
            (k, _limit(v))
            for k, v in metadata(talkgroup).items()
            if fields is None or k in fields
        )
    return d


def Talkgroup_to_channel_detail(talkgroup):
    return {
        "Contact": talkgroup.name,
        "Contact Call Type": str(talkgroup.kind) + " Call",
        "Contact TG/DMR ID": talkgroup.dmrid,
        "Slot": str(talkgroup.timeslot),
    }


def AnalogChannel_to_dict(channel):
    return {
        "CTCSS/DCS Decode": channel.tone_decode or OFF,
        "CTCSS/DCS Encode": channel.tone_encode or OFF,
        "Squelch Mode": "CTCSS/DCS" if channel.tone_decode else "Carrier",
        "Busy Lock/TX Permit": OFF,
    }


def DigitalChannel_to_dict(channel):
    d = {
        "Color Code": str(channel.color_code),
        "Busy Lock/TX Permit": TXPermit.value_from(channel),
        "DMR MODE": DMR_MODE.value_from(channel),
        # On the 578 and 878, DMR MODE = "Simplex" (0) channels
        # also have "Simplex=On" and "Through Mode=On" in the
        # exported file. Neither targeted CPS version exposes
        # this setting in the UI. But the 578 1.11 CPS will show
        # DMR MODE "Repeater" unless "Simplex=On"
        # Set it ON for simplex channels, and it will have zero
        # effect because it only makes a difference on split channels
        "Through Mode": OFF if abs(channel.offset) > 0 else ON,
        # TODO: Support group list
    }
    if channel.talkgroup:
        d.update(Talkgroup_to_channel_detail(channel.talkgroup))
    return d


def Channel_to_dict(index, channel, codeplug):
    d = {
        "No.": str(index + 1),
        "Channel Name": channel.short_name,
        "Receive Frequency": format_frequency(channel.frequency),
        "Transmit Frequency": format_frequency(channel.frequency + channel.offset),
        "Channel Type": format_channel_type(type(channel)),
        "Transmit Power": str(channel.power),
        "Band Width": channel.bandwidth.flattened([Bandwidth._25, Bandwidth._125]).value + "K",
        "PTT Prohibit": value_replacements[channel.rx_only],
        "Scan List": channel.scanlist_name(codeplug) or NONE,
    }
    if isinstance(channel, AnalogChannel):
        d.update(AnalogChannel_to_dict(channel))
    else:
        d.update(DigitalChannel_to_dict(channel))
    return d


def zone_default_channel(zone, defaults=()):
    """
    The channel a zone starts on, as both its A (main) and B (sub) channel:
    the first member matching the "channel" pattern of the first default whose
    "zone" pattern matches the zone name (regular expressions matched from
    the start, case ignored), else the zone's first channel.
    """
    members = zone.unique_channels
    for default in defaults:
        if not re.match(default["zone"], zone.name, flags=re.IGNORECASE):
            continue
        for ch in members:
            if any(re.match(default["channel"], n, flags=re.IGNORECASE) for n in (ch.short_name, ch.name)):
                return ch
    return members[0]


def Zone_to_dict(index, zone, expand_members, defaults=()):
    d = {
        "No.": str(index + 1),
        "Zone Name": zone.name,
    }
    d.update(
        format_member_list(
            members=zone.unique_channels,
            list_name="Zone Channel Member",
            expand_members=expand_members,
        )
    )
    start = zone_default_channel(zone, defaults)
    for list_name in ("A Channel", "B Channel"):
        d.update(
            format_member_list(
                members=(start,),
                list_name=list_name,
                expand_members=expand_members,
            )
        )
    return d


def scanlist_members(scanlist, keep=(), limit=SCANLIST_MAX):
    """
    The first `limit` channels of a scan list. Channels named in keep that
    fall past the limit replace the last kept channels, in list order.
    """
    members = list(scanlist.unique_channels)
    if len(members) <= limit:
        return members
    kept = members[:limit]
    extra = [ch for ch in members[limit:] if ch.name in keep or ch.short_name in keep]
    extra = extra[:limit]
    if extra:
        kept = kept[: limit - len(extra)] + extra
    return kept


def ScanList_to_dict(index, scanlist, expand_members, keep=()):
    """
    :param keep: channel names kept in the scan list even past the radio's
        limit of SCANLIST_MAX channels (see scanlist_members)
    """
    d = {
        "No.": str(index + 1),
        "Scan List Name": scanlist.name,
    }
    d.update(
        format_member_list(
            members=scanlist_members(scanlist, keep),
            list_name="Scan Channel Member",
            expand_members=expand_members,
        )
    )
    return d


def _degrees_minutes(value):
    """
    Split decimal degrees into (whole degrees, whole minutes, hundredths of a
    minute) for the CPS GPS Roaming table.

    The whole coordinate is rounded to 1/100 minute before the degrees are
    split off, so a value just under a whole degree (47.9999999) becomes 48
    degrees 0 minutes, never 47 degrees 60 minutes.
    """
    total = int(round(abs(float(value)) * 60 * 100))
    degrees, hundredths = divmod(total, 60 * 100)
    minutes, fraction = divmod(hundredths, 100)
    return degrees, minutes, fraction


def GPSRoaming_to_dict(zone_index, latitude, longitude, radius_m):
    """
    Build one GPSRoaming.CSV row.

    The CPS splits each coordinate into degrees, a direction flag, and two
    minute columns: "Minute" holds the whole minutes and "Minute1" the
    hundredths of a minute, each written as "NN.00". A point entered in CPS
    1.06 as 47 36.50 N, 122 19.75 W exports as "36.00", "50.00", "19.00",
    "75.00".
    """
    lat_deg, lat_m, lat_m1 = _degrees_minutes(latitude)
    lon_deg, lon_m, lon_m1 = _degrees_minutes(longitude)
    return {
        "OnOff": "1",
        "Zone": str(zone_index),
        "Latitude Degree": str(lat_deg),
        "North or South": "0" if float(latitude) >= 0 else "1",
        "Longtitude Degree": str(lon_deg),
        "East or West": "0" if float(longitude) >= 0 else "1",
        "Latitude Minute": "{:02d}.00".format(lat_m),
        "Latitude Minute1": "{:02d}.00".format(lat_m1),
        "Longtitude Minute": "{:02d}.00".format(lon_m),
        "Longtitude Minute1": "{:02d}.00".format(lon_m1),
        "Radius(Meter)": str(int(radius_m)),
    }


GPS_ROAMING_EMPTY = {
    "OnOff": "0",
    "Zone": "0",
    "Latitude Degree": "0",
    "North or South": "0",
    "Longtitude Degree": "0",
    "East or West": "0",
    "Latitude Minute": "00.00",
    "Latitude Minute1": "00.00",
    "Longtitude Minute": "00.00",
    "Longtitude Minute1": "00.00",
    "Radius(Meter)": "0",
}
# The radius is stored in 16 bits: CPS 1.06 imports 80467 m as 14931 m
GPS_ROAMING_MAX_RADIUS = 65535

# unused memory past the radio's last slot, as CPS exports it
GPS_ROAMING_FILLER = {
    field: "255.00" if "Minute" in field else "255" for field in gps_roaming_fields
}
GPS_ROAMING_FILLER["Radius(Meter)"] = "33488895"


def write_gps_roaming(path, zones, gps_roaming, slots=GPS_ROAMING_ROWS, empty_zone="0"):
    """
    Write GPSRoaming.CSV.

    :param zones: the ordered zones written to the radio's zone file
    :param gps_roaming: sequence of (zone_name, latitude, longitude, radius_m)
    :param slots: roaming points the radio supports; later rows are 0xFF filler
    :param empty_zone: zone value CPS writes in unused slots
    """
    # CPS numbers zones from 0: a point set to zone 1 in CPS 1.06 exports Zone "0"
    zone_index = {zone.name: ix for ix, zone in enumerate(zones)}
    rows = []
    for zone_name, latitude, longitude, radius_m in gps_roaming:
        if zone_name not in zone_index:
            logger.warning("GPS roaming: zone %r is not in the codeplug, skipping", zone_name)
            continue
        if radius_m > GPS_ROAMING_MAX_RADIUS:
            logger.warning(
                "GPS roaming: zone %r radius %d m exceeds the radio limit of %d m, capping",
                zone_name,
                radius_m,
                GPS_ROAMING_MAX_RADIUS,
            )
            radius_m = GPS_ROAMING_MAX_RADIUS
        rows.append(
            GPSRoaming_to_dict(zone_index[zone_name], latitude, longitude, radius_m)
        )
    if len(rows) > slots:
        logger.warning(
            "GPS roaming: %d points exceed the radio limit of %d, truncating",
            len(rows),
            slots,
        )
        rows = rows[:slots]
    rows.extend([dict(GPS_ROAMING_EMPTY, Zone=empty_zone)] * (slots - len(rows)))
    rows.extend([GPS_ROAMING_FILLER] * (GPS_ROAMING_ROWS - slots))
    with Path(path).open("w", newline="") as f:
        csvw = csv.DictWriter(f, gps_roaming_fields, quoting=csv.QUOTE_ALL)
        csvw.writeheader()
        csvw.writerows(rows)


def _limit(value, limit=CONTACT_TEXT_LIMIT):
    return (value or "")[:limit].rstrip()


def write_digital_contacts(path, contacts):
    """
    Write a DMR private call contact list from dzcb.contacts.Contact.
    """
    with Path(path).open("w", newline="") as f:
        csvw = csv.DictWriter(f, digital_contact_fields, quoting=csv.QUOTE_ALL)
        csvw.writeheader()
        for ix, contact in enumerate(contacts):
            csvw.writerow(
                {
                    "No.": str(ix + 1),
                    "Radio ID": str(contact.radio_id),
                    "Callsign": _limit(contact.callsign),
                    "Name": contact.short_name(CONTACT_TEXT_LIMIT),
                    "City": _limit(contact.city, CONTACT_CITY_LIMIT),
                    "State": _limit(contact.state),
                    "Country": _limit(contact.country),
                    "Remarks": "",
                    "Call Type": "Private Call",
                    "Call Alert": "None",
                }
            )


def write_nxdn_contacts(path, contacts):
    """
    Write an NXDN contact list from dzcb.contacts.Contact.
    """
    with Path(path).open("w", newline="") as f:
        csvw = csv.DictWriter(f, nxdn_contact_fields, quoting=csv.QUOTE_ALL)
        csvw.writeheader()
        for contact in contacts:
            csvw.writerow(
                {
                    "RADIO_ID": str(contact.radio_id),
                    "CALLSIGN": _limit(contact.callsign),
                    "FIRST_NAME": _limit(contact.first_name),
                    "LAST_NAME": _limit(contact.last_name),
                    "CITY": _limit(contact.city),
                    "STATE": _limit(contact.state),
                    "COUNTRY": _limit(contact.country),
                    "Attr": "0",
                    "TxForbid": "0",
                    "Ring": "0",
                }
            )


DCS_CODE = re.compile(r"^D[0-7]{3}$")
TONE_FIELDS = ("CTCSS/DCS Decode", "CTCSS/DCS Encode")


def write_fm_broadcast(path, stations, fields=FM_FIELDS):
    """
    Write the FM broadcast receiver's memories (FM.CSV) from stations: dicts
    with "Frequency" (MHz), "Name" (written where the model has a Name
    column, cut to 16 characters) and "Scan" ("Add"/"Del", default "Add").
    """
    stations = list(stations)
    if len(stations) > FM_SLOTS:
        logger.warning("%d FM stations; only the first %d fit", len(stations), FM_SLOTS)
        stations = stations[:FM_SLOTS]
    with Path(path).open("w", newline="") as f:
        csvw = csv.DictWriter(f, fields, quoting=csv.QUOTE_ALL, extrasaction="ignore")
        csvw.writeheader()
        for ix, station in enumerate(stations, start=1):
            mhz = float(station["Frequency"])
            if not 87.5 <= mhz <= 108.0:
                raise ValueError("FM station {!r} is outside 87.5-108 MHz".format(station))
            name = (station.get("Name") or "").strip()
            if len(name) > FM_NAME_LIMIT:
                logger.warning("FM station name %r cut to %d characters", name, FM_NAME_LIMIT)
                name = name[:FM_NAME_LIMIT].rstrip()
            csvw.writerow(
                {
                    "No.": str(ix),
                    "Frequency[MHz]": "{:.3f}".format(mhz),
                    "Scan": (station.get("Scan") or "Add").strip(),
                    "Name": name,
                }
            )


def am_airband_plan(rows, slots=AM_890["slots"]):
    """
    Channels and zones of the AM airband receiver from rows of zone
    memberships: dicts with "Zone", "Name", "Frequency" (MHz) and "Scan"
    ("Yes"/"No", default "No": in the zone's scan list). A channel in several
    zones is one memory; names identify channels, so a name may not be used
    for two frequencies. Channels past the radio's slots are left out with a
    warning, so list the least needed last. Returns (channels, zones): channels as
    [(name, mhz, scan_anywhere)], zones as [(zone, [member ixs], [scan ixs])].
    """
    channels, index, zones, dropped = [], {}, {}, []
    for row in rows:
        name = (row.get("Name") or "").strip()
        zone = (row.get("Zone") or "").strip()
        mhz = float(row["Frequency"])
        if not name or len(name) > AM_NAME_LIMIT:
            raise ValueError("AM channel name {!r} must be 1-{} characters".format(name, AM_NAME_LIMIT))
        if not (108.0 <= mhz <= 137.0 or 225.0 <= mhz <= 400.0):
            raise ValueError("AM channel {!r} {} MHz is outside the airband".format(name, mhz))
        scan = (row.get("Scan") or "No").strip().lower() in ("yes", "y", "1", "on", "add")
        if name not in index and len(channels) >= slots:
            dropped.append(name)
            continue
        if name in index:
            ix = index[name]
            if abs(channels[ix][1] - mhz) > 1e-6:
                raise ValueError("AM channel name {!r} is used for {} and {} MHz".format(name, channels[ix][1], mhz))
            channels[ix] = (name, mhz, channels[ix][2] or scan)
        else:
            index[name] = ix = len(channels)
            channels.append((name, mhz, scan))
        if zone:
            members, scans = zones.setdefault(zone, ([], []))
            if ix not in members:
                members.append(ix)
            if scan and ix not in scans:
                scans.append(ix)
    if dropped:
        logger.warning(
            "The radio holds %d AM channels; left out %d: %s", slots, len(dropped), ", ".join(dict.fromkeys(dropped))
        )
    return channels, [(z, m, sc) for z, (m, sc) in zones.items()]


def write_am_airband(radio_dir, rows, am):
    """AMAir.CSV (and AMZone.CSV where the model has AM zones) from am_airband_plan rows."""
    channels, zones = am_airband_plan(rows, am["slots"])
    with (Path(radio_dir) / AM_AIR_FILENAME).open("w", newline="") as f:
        csvw = csv.DictWriter(f, am["fields"], quoting=csv.QUOTE_ALL, extrasaction="ignore")
        csvw.writeheader()
        for ix, (name, mhz, scan) in enumerate(channels, start=1):
            csvw.writerow({"No.": str(ix), "Frequency[MHz]": "{:.4f}".format(mhz), "Scan": "1" if scan else "0", "Name": name})
    if not am["zones"]:
        return
    with (Path(radio_dir) / AM_ZONE_FILENAME).open("w", newline="") as f:
        csvw = csv.DictWriter(f, AM_ZONE_FIELDS, quoting=csv.QUOTE_ALL)
        csvw.writeheader()
        for ix, (zone, members, scans) in enumerate(zones, start=1):
            csvw.writerow(
                {
                    "No.": str(ix),
                    "Zone Name": zone,
                    "Zone Channel Member": "|".join(channels[m][0] for m in members),
                    "A Channel": channels[members[0]][0],
                    "Scan Channel ": "|".join(channels[m][0] for m in scans),
                }
            )


def channel_override_matches(override, row, model_id=None):
    """
    Whether a channel override applies to a channel CSV row: its "name"
    (a regular expression matched from the start of the channel name, case
    ignored) and "frequency" (receive frequency in MHz), each when given, and
    "models" (model id prefixes such as "890"; all models when absent).
    """
    models = override.get("models")
    if models and not (model_id and any(model_id.startswith(m) for m in models)):
        return False
    name = override.get("name")
    if name and not re.match(name, row.get("Channel Name", ""), flags=re.IGNORECASE):
        return False
    frequency = override.get("frequency")
    if frequency is not None and abs(float(row["Receive Frequency"]) - float(frequency)) > 1e-6:
        return False
    return bool(name or frequency is not None)


def apply_channel_overrides(row, overrides, model_id=None):
    """
    Set CSV columns of a channel row from the overrides that match it. A
    column is found with case ignored, since the models spell some
    differently ("Exclude channel from roaming"); columns the model doesn't
    have are left out.
    """
    columns = {k.lower(): k for k in row}
    for override in overrides:
        if not channel_override_matches(override, row, model_id):
            continue
        for column, value in override["set"].items():
            key = columns.get(column.lower())
            if key is not None:
                row[key] = value
    return row


def Codeplug_to_anytone_csv(
    cp,
    output_dir,
    models=None,
    talkgroup_metadata=None,
    gps_roaming=None,
    digital_contacts=None,
    nxdn_contacts=None,
    scanlist_keep=(),
    channel_overrides=(),
    fm_broadcast=None,
    am_airband=None,
    zone_defaults=(),
):
    """
    :param channel_overrides: sequence of dicts with "set", a dict of channel
        CSV columns and values (e.g. {"APRS RX": "On"}), applied to channels
        matching "name" (a regular expression) and/or "frequency" (RX MHz),
        on the models whose ids start with one of "models" (all when absent)
    :param fm_broadcast: sequence of dicts ("Frequency", "Name", "Scan")
        written as the FM broadcast memories (FM.CSV) for models that have them
    :param am_airband: sequence of dicts ("Zone", "Name", "Frequency",
        "Scan"), the AM airband channels by zone (see am_airband_plan),
        written for models with an airband receiver (578 without zones, 890)
    :param zone_defaults: sequence of dicts with "zone" and "channel" regular
        expressions picking the channel each zone starts on (see
        zone_default_channel), as both its A and B channel
    :param scanlist_keep: channel names kept in scan lists cut to the radio's
        50 channel limit, in the last slots
    :param digital_contacts: sequence of dzcb.contacts.Contact written as the
        DMR private call contact list for models that have one
    :param nxdn_contacts: sequence of dzcb.contacts.Contact written as the
        NXDN contact list for models that have one
    :param talkgroup_metadata: callable(Talkgroup) -> dict of extra talkgroup
        columns (City, State, Country, Remarks...) for models that have them
    :param gps_roaming: sequence of (zone_name, latitude, longitude, radius_m)
        written to GPSRoaming.CSV for models that support it
    """
    if models is None:
        models = tuple(DEFAULT_SUPPORTED_RADIOS)
    cp = cp.with_channel_types(AnalogChannel, DigitalChannel)
    for model_id in models:
        radio_dir = Path(output_dir) / model_id
        radio_dir.mkdir(parents=True, exist_ok=True)
        model = SUPPORTED_RADIOS[model_id]
        # filter down to supported frequency ranges
        mcp = cp.filter(ranges=model["frequency_range"]).limit_transmit(model["frequency_range"])
        tg_fields = model["talkgroup"]
        with (radio_dir / model["talkgroup_filename"]).open("w", newline="") as f:
            csvw = csv.DictWriter(f, tg_fields, quoting=csv.QUOTE_ALL)
            csvw.writeheader()
            for ix, tg in enumerate(
                uniquify_contacts(mcp.contacts, ignore_timeslot=True)
            ):
                d = dict.fromkeys(tg_fields, "")
                d.update(
                    Talkgroup_to_dict(
                        ix,
                        tg,
                        metadata=talkgroup_metadata if len(tg_fields) > 5 else None,
                        fields=tg_fields,
                    )
                )
                csvw.writerow(d)
        with (radio_dir / model["channel_filename"]).open("w", newline="") as f:
            csvw = csv.DictWriter(f, tuple(model["channel"].keys()), quoting=csv.QUOTE_ALL)
            csvw.writeheader()
            for ix, channel in enumerate(mcp.channels):
                d = model["channel"].copy()
                d.update(Channel_to_dict(ix, channel, mcp))
                d = replace_field_names(remove_fields(d, model), model)
                tx_cc_field = model.get("tx_color_code_field")
                if tx_cc_field and isinstance(channel, DigitalChannel):
                    d[tx_cc_field] = str(channel.color_code)
                if model.get("dcs_suffix"):
                    for field in TONE_FIELDS:
                        if DCS_CODE.match(d.get(field) or ""):
                            d[field] += model["dcs_suffix"]
                apply_channel_overrides(d, channel_overrides, model_id)
                csvw.writerow(d)
        with (radio_dir / model["zone_filename"]).open("w", newline="") as f:
            csvw = csv.DictWriter(f, tuple(model["zone"].keys()), quoting=csv.QUOTE_ALL)
            csvw.writeheader()
            for ix, zone in enumerate(mcp.zones):
                d = model["zone"].copy()
                d.update(Zone_to_dict(ix, zone, model["expand_members"], zone_defaults))
                csvw.writerow(d)
        with (radio_dir / model["scanlist_filename"]).open("w", newline="") as f:
            csvw = csv.DictWriter(f, tuple(model["scanlist"].keys()), quoting=csv.QUOTE_ALL)
            csvw.writeheader()
            for ix, sl in enumerate(mcp.scanlists):
                d = model["scanlist"].copy()
                d.update(
                    ScanList_to_dict(ix, sl, model["expand_members"], keep=scanlist_keep)
                )
                csvw.writerow(d)
        if gps_roaming and model.get("gps_roaming"):
            write_gps_roaming(
                radio_dir / gps_roaming_filename,
                mcp.zones,
                gps_roaming,
                slots=model.get("gps_roaming_slots", GPS_ROAMING_ROWS),
                empty_zone=model.get("gps_roaming_empty_zone", "0"),
            )
        if am_airband and model.get("am_airband"):
            write_am_airband(radio_dir, am_airband, model["am_airband"])
        if fm_broadcast and model.get("fm_fields"):
            write_fm_broadcast(radio_dir / FM_FILENAME, fm_broadcast, model["fm_fields"])
        if digital_contacts and model.get("digital_contacts_filename"):
            write_digital_contacts(
                radio_dir / model["digital_contacts_filename"], digital_contacts
            )
        if nxdn_contacts and model.get("nxdn_contacts_filename"):
            write_nxdn_contacts(radio_dir / model["nxdn_contacts_filename"], nxdn_contacts)
        logger.info("Wrote Anytone %s CSV files to '%s'", model_id, radio_dir)
