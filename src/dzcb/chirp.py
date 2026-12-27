"""
CHIRP CSV files for the radios CHIRP programs, and RepeaterBook's CHIRP export (its only one for GMRS) as input.
"""
import csv
import logging
import re
from pathlib import Path

import attr

from dzcb.model import AnalogChannel, Bandwidth, Power
from dzcb.uvpro import short_names

logger = logging.getLogger(__name__)

FIELDS = (
    "Location", "Name", "Frequency", "Duplex", "Offset", "Tone", "rToneFreq", "cToneFreq", "DtcsCode", "DtcsPolarity", "RxDtcsCode", "CrossMode",
    "Mode", "TStep", "Skip", "Power", "Comment", "URCALL", "RPT1CALL", "RPT2CALL", "DVCODE",
)
# CHIRP picks the radio's nearest level
POWER = {Power.LOW: "0.5W", Power.MED: "2.0W", Power.HIGH: "5.0W", Power.TURBO: "5.0W"}
# below this the radios receive AM
AM_BELOW = 136
# CHIRP's value for a tone that isn't set
NO_TONE = "88.5"


@attr.s(frozen=True)
class Radio:
    """
    One CHIRP CSV.

    :param name: file name, without .csv
    :param layout: CSV with the columns Location, Zone, Channels, Skip (see read_layout)
    :param locations: (first, last) memory of the radio
    :param ranges: (low, high) MHz the radio tunes
    :param name_max: characters in a name
    :param upper: the radio has only capital letters
    :param rename: function of a channel, giving the name to shorten
    :param may_transmit: function of a channel; without it a channel transmits unless it's receive only. A transmit frequency outside ranges is never allowed.
    """

    name = attr.ib()
    layout = attr.ib()
    locations = attr.ib()
    ranges = attr.ib()
    name_max = attr.ib()
    upper = attr.ib(default=False)
    rename = attr.ib(default=lambda ch: ch.name)
    may_transmit = attr.ib(default=lambda ch: not ch.rx_only)

    def tunes(self, mhz):
        return any(low <= mhz <= high for low, high in self.ranges)


def read_layout(path):
    """
    Rows of a layout CSV: Location, Zone and Channels (regular expressions; Channels may be blank for the whole zone), Skip (Yes leaves them out of scans).

    Channels follow each other from Location, or from the last one placed when it's blank. If Channels has a group named n, the channel goes to Location + n instead: 100 and V(?P<n>\\d\\d) put V24 in 124.
    """
    with Path(path).open(newline="", encoding="utf-8-sig") as f:
        return [
            (
                int(row["Location"]) if (row["Location"] or "").strip() else None,
                row["Zone"].strip(),
                (row.get("Channels") or "").strip(),
                (row.get("Skip") or "").strip().lower() == "yes",
            )
            for row in csv.DictReader(f)
        ]


def tone_columns(encode, decode):
    """Tone, rToneFreq, cToneFreq, DtcsCode, DtcsPolarity, RxDtcsCode, CrossMode as CHIRP reads them."""

    def kind(tone):
        return "" if not tone else "DTCS" if tone.startswith("D") else "Tone"

    def dtcs(tone):
        return tone[1:4] if kind(tone) == "DTCS" else "023"

    def ctcss(tone):
        return tone if kind(tone) == "Tone" else NO_TONE

    tx, rx = kind(encode), kind(decode)
    cross = "Tone->Tone"
    if not tx and not rx:
        mode = ""
    elif tx == "Tone" and not rx:
        mode = "Tone"
    elif encode == decode:
        mode = "TSQL" if tx == "Tone" else "DTCS"
    else:
        mode, cross = "Cross", "{}->{}".format(tx, rx)
    polarity = "".join("R" if t and t.endswith("I") else "N" for t in (encode, decode))
    return (mode, ctcss(encode), ctcss(decode), dtcs(encode), polarity, dtcs(decode), cross)


def channel_row(location, ch, name, transmit, skip):
    offset = round(ch.transmit_frequency - ch.frequency, 6)
    if not transmit:
        duplex, offset = "off", 0
    elif abs(offset) > 10:
        # wider than any repeater offset: give the transmit frequency
        duplex, offset = "split", ch.transmit_frequency
    else:
        duplex = "+" if offset > 0 else "-" if offset < 0 else ""
    if ch.frequency < AM_BELOW:
        mode = "AM"
    else:
        mode = "NFM" if ch.bandwidth is Bandwidth._125 else "FM"
    return (
        location, name, "{:.6f}".format(ch.frequency), duplex, "{:.6f}".format(abs(offset)),
        *tone_columns(ch.tone_encode, ch.tone_decode),
        mode, "5.00", "S" if skip else "", POWER[ch.power], ch.name, "", "", "", "",
    )


def plan(cp, radio):
    """[(location, channel, skip)] for a radio. A channel whose memory is taken, or that the radio doesn't have, is left out with a warning."""
    first, last = radio.locations
    placed, following = {}, first
    for start, zone_re, channels_re, skip in read_layout(radio.layout):
        location = following if start is None else start
        for zone in cp.zones:
            if not re.fullmatch(zone_re, zone.name):
                continue
            for ch in zone.unique_channels:
                match = re.match(channels_re, ch.name)
                if not (match and isinstance(ch, AnalogChannel) and radio.tunes(ch.frequency)):
                    continue
                numbered = "n" in match.groupdict()
                here = start + int(match["n"]) if numbered else location
                if not first <= here <= last:
                    logger.warning("%s: %s left out: no memory %s, the radio has %s-%s", radio.name, ch.name, here, first, last)
                elif here in placed:
                    logger.warning("%s: %s left out: %s has memory %s", radio.name, ch.name, placed[here][0].name, here)
                else:
                    placed[here] = (ch, skip)
                    location = following = here + 1
    return [(location, *placed[location]) for location in sorted(placed)]


def Codeplug_to_chirp_csv(cp, output_dir, radios):
    """Write <radio name>.csv per radio. Digital channels and bands a radio lacks are left out. The channel's full name goes in Comment."""
    written = []
    for radio in radios:
        rows = plan(cp, radio)
        names = short_names([radio.rename(ch) for _, ch, _ in rows], radio.name_max, radio.upper)
        path = Path(output_dir) / "{}.csv".format(radio.name)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f, lineterminator="\r\n")
            writer.writerow(FIELDS)
            for (location, ch, skip), name in zip(rows, names):
                writer.writerow(channel_row(location, ch, name, radio.may_transmit(ch) and radio.tunes(ch.transmit_frequency), skip))
        logger.info("Wrote %s memories to '%s'", len(rows), path)
        written.append(path)
    return written


def is_gmrs_export(path):
    """True for a CHIRP CSV with only GMRS repeaters in it."""
    with Path(path).open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if (reader.fieldnames or [])[:3] != ["Location", "Name", "Frequency"]:
            return False
        frequencies = [float(row["Frequency"] or 0) for row in reader]
    return bool(frequencies) and all(462.5 < mhz < 462.75 for mhz in frequencies)


def repeaterbook_gmrs(path):
    """
    [(channel, city, landmark)] from a RepeaterBook GMRS export in CHIRP format.

    RepeaterBook leaves Duplex blank there, which CHIRP takes as simplex on the repeater's output; the 5 MHz in Offset is up. Where a TSQL row's two tones differ, rToneFreq is the one to send and cToneFreq the one received, except that 88.5 is CHIRP's value for one that wasn't given.
    """
    found = []
    with Path(path).open(newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            offset = float(row["Offset"] or 0) * (-1 if row["Duplex"] == "-" else 1)
            mode, encode, decode = row["Tone"], None, None
            if mode == "Tone":
                encode = row["rToneFreq"]
            elif mode == "TSQL":
                decode = row["cToneFreq"]
                encode = decode if row["rToneFreq"] == NO_TONE else row["rToneFreq"]
            elif mode == "DTCS":
                encode = decode = "D" + row["DtcsCode"].zfill(3)
            elif mode:
                logger.warning("%s: %s: tone mode %s isn't handled; left out", Path(path).name, row["Name"], mode)
                continue
            city, _, landmark = (row["Comment"] or "").partition(",")
            channel = AnalogChannel(
                name=" ".join("{} {}".format(row["Name"], landmark).split()),
                frequency=row["Frequency"],
                offset=offset or None,
                tone_encode=encode,
                tone_decode=decode,
                bandwidth="12.5" if row["Mode"] == "NFM" else "25",
            )
            found.append((channel, city.strip(), landmark.strip()))
    return found
