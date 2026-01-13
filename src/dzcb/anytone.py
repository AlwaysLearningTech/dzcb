"""
Write series of CSV files acceptable for import into Anytone CPS tool

Supported CPS versions

    578: 1.11, 1.21
    868: 1.39
    878: 1.21, 4.00
    890: 1.03

"""
import csv
import enum
import logging
from pathlib import Path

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


# 578/868/878/890 Common Talkgroups.CSV format
talkgroup_fields = ("No.", "Radio ID", "Name", "Call Type", "Call Alert")
# Extended fields available on 578_1_11, 578_1_21, 878_1_21, 878_4_00, 890_1_03 (not 868_1_39)
talkgroup_fields_extended = (
    "No.", "Radio ID", "Callsign", "Name", "City", "State", "Country", "Remarks",
    "Call Type", "Call Alert"
)
# Digital contact list fields (same as extended talkgroup fields)
digital_contact_fields = talkgroup_fields_extended

talkgroup_filename = "TalkGroups.CSV"
talkgroup_filename_578_1_11 = "ContactTalkGroups.CSV"
talkgroup_filename_578_1_21 = "ContactTalkGroups.CSV"
talkgroup_filename_890_1_03 = "DMRTalkGroups.CSV"

digital_contact_filename = "DigitalContactList.CSV"
digital_contact_filename_890_1_03 = "DMRDigitalContactList.CSV"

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
    "2TONE Decode": "0",
    "Ranging": OFF,
    "Simplex": OFF,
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
    "TxCC": "1",
}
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
    "2TONE Decode": "0",
    "Ranging": OFF,
    "Through Mode": OFF,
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
    "Auto Scan": OFF,
    "Ana Aprs Mute": OFF,
    "Send Talker Alias": OFF,
    "AnaAprsTxPath": "0",
    "ARC4": OFF,
    "ex_emg_kind": "0",
    "TxCC": "1",
    "TxCC": "1",
}

channel_fields_890_1_03 = {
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
    "2TONE Decode": "0",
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
    "Auto Scan": OFF,
    "Ana APRS Mute": OFF,
    "Send Talker Alias DMR/NX": OFF,
    "AnaAprsTxPath": "0",
    "ARC4": OFF,
    "ex_emg_kind": "0",
    "Rpga_Mdc": "0",
    "DisturEn": OFF,
    "DisturFreq": "0",
    "dmr_crc_ignore": OFF,
    "compand": OFF,
    "tx_talkalaes": OFF,
    "dup_call": OFF,
    "tx_int": "0",
    "BtRxState": "0",
    "idle_tx": OFF,
    "nxdn_wn": "0",
    "NxdnRpga": "0",
    "nxdnSqCon": "0",
    "NxdnTxBusy": OFF,
    "NxDnPttId": OFF,
    "EnRan": OFF,
    "DeRan": OFF,
    "NxdnEncry": "0",
    "NxdnGroupId": "0",
    "NxdnIdNum": "0",
    "NxdnStateNum": "0",
    "txcc": "1",
}
channel_filename = "Channel.CSV"

scanlist_fields_578_1_21 = {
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
scanlist_filename = "ScanList.CSV"

zone_fields_578_1_21 = {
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
    "Zone Hide": 0,
}
zone_fields_868_1_39 = {
    "No.": None,
    "Zone Name": None,
    "Zone Channel Member": None,
    "A Channel": None,
    "B Channel": None,
}
zone_filename = "Zone.CSV"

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
    "578_1_21": dict(
        version="1.21",
        expand_members=True,
        frequency_range=(COMMERCIAL_VHF, AMATEUR_220, COMMERCIAL_UHF),
        channel=channel_fields_578_1_21,
        channel_filename=channel_filename,
        scanlist=scanlist_fields_578_1_21,
        scanlist_filename=scanlist_filename,
        zone=zone_fields_578_1_21,
        zone_filename=zone_filename,
        talkgroup=talkgroup_fields,
        talkgroup_filename=talkgroup_filename_578_1_21,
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
    "878_4_00": dict(
        version="4.00",
        expand_members=True,
        frequency_range=(COMMERCIAL_VHF, COMMERCIAL_UHF),
        channel=channel_fields_878_4_00,
        channel_filename=channel_filename,
        scanlist=scanlist_fields_578_1_21,
        scanlist_filename=scanlist_filename,
        zone=zone_fields_578_1_21,
        zone_filename=zone_filename,
        talkgroup=talkgroup_fields,
        talkgroup_filename=talkgroup_filename,
        replace_field_names={},
        remove_fields=[],
    ),
    # 878v2_4_00 produces identical output to 878_4_00, so omitted to avoid duplication
    "890_1_03": dict(
        version="1.03",
        expand_members=True,
        frequency_range=(COMMERCIAL_VHF, AMATEUR_220, COMMERCIAL_UHF),
        channel=channel_fields_890_1_03,
        channel_filename="Channel.CSV",
        scanlist=scanlist_fields_578_1_21,
        scanlist_filename=scanlist_filename,
        zone=zone_fields_578_1_21,
        zone_filename="DMRZone.CSV",
        talkgroup=talkgroup_fields,
        talkgroup_filename=talkgroup_filename,
        replace_field_names={},
        remove_fields=[],
    ),
}

DEFAULT_SUPPORTED_RADIOS = ("578_1_21", "868_1_39", "878_4_00", "890_1_03")


def Talkgroup_to_dict_basic(index, talkgroup):
    """Basic talkgroup dict for 868 (which doesn't support extended fields)."""
    return {
        "No.": str(index + 1),
        "Radio ID": str(talkgroup.dmrid),
        "Name": talkgroup.name,
        "Call Type": str(talkgroup.kind) + " Call",
        "Call Alert": NONE,
    }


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
        "RX Color Code": str(channel.color_code),
        "txcc": str(channel.color_code),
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
        "Scan List": channel.scanlist_name(codeplug),
    }
    if isinstance(channel, AnalogChannel):
        d.update(AnalogChannel_to_dict(channel))
    else:
        d.update(DigitalChannel_to_dict(channel))
    return d


def Zone_to_dict(index, zone, expand_members):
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
    for list_name in ("A Channel", "B Channel"):
        d.update(
            format_member_list(
                members=(zone.unique_channels[0],),
                list_name=list_name,
                expand_members=expand_members,
            )
        )
    return d


def ScanList_to_dict(index, scanlist, expand_members):
    d = {
        "No.": str(index + 1),
        "Scan List Name": scanlist.name,
    }
    d.update(
        format_member_list(
            members=scanlist.unique_channels[:SCANLIST_MAX],
            list_name="Scan Channel Member",
            expand_members=expand_members,
        )
    )
    return d


def get_radioid_user_lookup(user_type="dmr"):
    """
    Fetch user data from radioid.net and create lookup dictionary.
    
    Args:
        user_type: "dmr" (users.csv) or "nxdn" (nxdn.csv)
    
    Returns:
        dict: {radio_id: {callsign, city, state, country}}
    """
    import csv
    import io
    try:
        import requests
    except ImportError:
        logger.warning("requests module not available, skipping radioid.net lookup")
        return {}
    
    try:
        if user_type.lower() == "nxdn":
            url = "https://www.radioid.net/static/nxdn.csv"
        else:
            url = "https://www.radioid.net/static/user.csv"
        
        response = requests.get(url, timeout=30)
        response.raise_for_status()
        
        reader = csv.DictReader(io.StringIO(response.text))
        lookup = {}
        
        for row in reader:
            rid = row.get("RADIO_ID", "").strip()
            if not rid:
                continue
            
            lookup[int(rid)] = {
                "callsign": row.get("CALLSIGN", "").strip(),
                "city": row.get("CITY", "").strip(),
                "state": row.get("STATE", "").strip(),
                "country": row.get("COUNTRY", "").strip(),
            }
        
        logger.info("Loaded %d %s users from radioid.net", len(lookup), user_type.upper())
        return lookup
        
    except Exception as e:
        logger.warning("Failed to fetch radioid.net %s data: %s", user_type, e)
        return {}


def get_brandmeister_talkgroup_lookup():
    """
    Fetch talkgroup data from Brandmeister and create lookup dictionary.
    
    Returns:
        dict: {talkgroup_id: {name, country, city, state, remarks}}
    """
    import csv
    import io
    try:
        import requests
    except ImportError:
        logger.warning("requests module not available, skipping Brandmeister lookup")
        return {}
    
    try:
        # Try multiple possible endpoints for BM talkgroup export
        urls = [
            "https://brandmeister.network/api/v1.0/talkgroup/",
            "https://brandmeister.network/static/talkgroups.csv",
            "https://www.brandmeister.network/static/talkgroups.csv",
        ]
        
        response = None
        for url in urls:
            try:
                response = requests.get(url, timeout=30)
                if response.status_code == 200:
                    break
            except:
                continue
        
        if not response or response.status_code != 200:
            logger.warning("Brandmeister talkgroup endpoint not available")
            return {}
        
        lookup = {}
        
        # Try parsing as CSV first
        try:
            reader = csv.DictReader(io.StringIO(response.text))
            for row in reader:
                tgid = row.get("ID", row.get("TALKGROUP_ID", "")).strip()
                if not tgid or not tgid.isdigit():
                    continue
                
                lookup[int(tgid)] = {
                    "name": row.get("NAME", row.get("Talkgroup", "")).strip(),
                    "country": row.get("COUNTRY", row.get("Country", "")).strip(),
                    "city": row.get("CITY", row.get("City", "")).strip(),
                    "state": row.get("STATE", row.get("State", "")).strip(),
                    "remarks": row.get("REMARKS", row.get("Remarks", "")).strip(),
                }
        except:
            logger.warning("Failed to parse Brandmeister CSV response")
            return {}
        
        logger.info("Loaded %d talkgroups from Brandmeister", len(lookup))
        return lookup
        
    except Exception as e:
        logger.warning("Failed to fetch Brandmeister talkgroup data: %s", e)
        return {}


def Talkgroup_to_dict(index, talkgroup, user_lookup=None, talkgroup_lookup=None):
    """
    Convert a talkgroup to CSV dict row with optional extended fields.
    
    Args:
        index: Row number (for "No." field)
        talkgroup: Talkgroup object with dmrid, name, kind, timeslot
        user_lookup: Optional dict {radio_id: {callsign, city, state, country}}
        talkgroup_lookup: Optional dict {talkgroup_id: {city, state, country, remarks}}
    
    Returns:
        dict: CSV row data
    """
    d = {
        "No.": str(index + 1),
        "Radio ID": str(talkgroup.dmrid),
        "Name": talkgroup.name,
        "Call Type": str(talkgroup.kind) + " Call",
        "Call Alert": NONE,
    }
    
    # Add extended fields if lookup available
    if user_lookup or talkgroup_lookup:
        d.update({
            "Callsign": "",
            "City": "",
            "State": "",
            "Country": "",
            "Remarks": "",
        })
        
        # Try talkgroup lookup first (authoritative source for TG location)
        if talkgroup_lookup:
            tgid = int(talkgroup.dmrid)
            tg_info = talkgroup_lookup.get(tgid, {})
            d.update({
                "City": tg_info.get("city", ""),
                "State": tg_info.get("state", ""),
                "Country": tg_info.get("country", ""),
                "Remarks": tg_info.get("remarks", ""),
            })
        
        # Use user lookup as fallback (for user callsigns if available)
        if user_lookup:
            rid = int(talkgroup.dmrid)
            user_info = user_lookup.get(rid, {})
            d["Callsign"] = user_info.get("callsign", "")
    
    return d


def Codeplug_to_anytone_csv(cp, output_dir, models=None):
    if models is None:
        models = tuple(DEFAULT_SUPPORTED_RADIOS)
    
    # Fetch radioid.net user data (for extended talkgroup fields)
    user_lookup_dmr = get_radioid_user_lookup("dmr")
    
    # Fetch Brandmeister talkgroup data (for talkgroup location/remarks)
    talkgroup_lookup = get_brandmeister_talkgroup_lookup()
    
    for model_id in models:
        radio_dir = Path(output_dir) / model_id
        radio_dir.mkdir(parents=True, exist_ok=True)
        model = SUPPORTED_RADIOS[model_id]
        # filter down to supported frequency ranges
        mcp = cp.filter(ranges=model["frequency_range"])
        
        # Use extended talkgroup fields for models that support them (not 868_1_39)
        use_extended = model_id != "868_1_39"
        tg_fields = talkgroup_fields_extended if use_extended else talkgroup_fields
        
        with (radio_dir / model["talkgroup_filename"]).open("w", newline="") as f:
            csvw = csv.DictWriter(f, tg_fields)
            csvw.writeheader()
            for ix, tg in enumerate(
                uniquify_contacts(mcp.contacts, ignore_timeslot=True)
            ):
                tg_dict = Talkgroup_to_dict(
                    ix, tg,
                    user_lookup=user_lookup_dmr if use_extended else None,
                    talkgroup_lookup=talkgroup_lookup if use_extended else None
                )
                # Only write fields that are in the CSV writer's fieldnames
                csvw.writerow({k: tg_dict.get(k, "") for k in tg_fields})
        
        with (radio_dir / model["channel_filename"]).open("w", newline="") as f:
            csvw = csv.DictWriter(f, tuple(model["channel"].keys()))
            csvw.writeheader()
            for ix, channel in enumerate(mcp.channels):
                d = model["channel"].copy()
                d.update(Channel_to_dict(ix, channel, mcp))
                # Only write fields that are in the CSV writer's fieldnames
                d_filtered = {k: d[k] for k in tuple(model["channel"].keys()) if k in d}
                csvw.writerow(replace_field_names(remove_fields(d_filtered, model), model))
        
        with (radio_dir / model["zone_filename"]).open("w", newline="") as f:
            csvw = csv.DictWriter(f, tuple(model["zone"].keys()))
            csvw.writeheader()
            for ix, zone in enumerate(mcp.zones):
                csvw.writerow(Zone_to_dict(ix, zone, model["expand_members"]))
        
        with (radio_dir / model["scanlist_filename"]).open("w", newline="") as f:
            csvw = csv.DictWriter(f, tuple(model["scanlist"].keys()))
            csvw.writeheader()
            for ix, sl in enumerate(mcp.scanlists):
                d = model["scanlist"].copy()
                d.update(ScanList_to_dict(ix, sl, model["expand_members"]))
                csvw.writerow(d)
        
        # Write digital contact list (same format as extended talkgroup fields)
        # Only for radios that support it (not 868_1_39)
        if use_extended and hasattr(model, "get") and model.get("digital_contact_filename"):
            dc_filename = model.get("digital_contact_filename", digital_contact_filename)
            with (radio_dir / dc_filename).open("w", newline="") as f:
                csvw = csv.DictWriter(f, digital_contact_fields)
                csvw.writeheader()
                for ix, user in enumerate(user_lookup_dmr.values()):
                    csvw.writerow({
                        "No.": str(ix + 1),
                        "Radio ID": str(next((rid for rid, u in user_lookup_dmr.items() if u == user), "")),
                        "Callsign": user.get("callsign", ""),
                        "Name": user.get("callsign", ""),
                        "City": user.get("city", ""),
                        "State": user.get("state", ""),
                        "Country": user.get("country", ""),
                        "Remarks": "",
                        "Call Type": "Private Call",
                        "Call Alert": "None",
                    })
        logger.info("Wrote Anytone %s CSV files to '%s'", model_id, radio_dir)
