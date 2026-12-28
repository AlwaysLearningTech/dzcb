"""
BTECH UV-Pro channel groups, as the CSV files the BTECH UV Programmer app imports (HTCommander reads the same columns).

The radio is analog, with six groups of 30 channels. The app imports one file into one group, so each group is a file of 30 rows. The import tools skip blank rows and close the gap, so unused slots before a fixed last channel are filled with receive-only "Empty" channels.
"""
import csv
import logging
import re
from pathlib import Path

import attr

from dzcb.model import AnalogChannel, Bandwidth, Power

logger = logging.getLogger(__name__)

GROUPS = 6
GROUP_SIZE = 30
# the radio stores 10 characters
NAME_MAX = 10
# what the radio receives, MHz; 108-136 is AM and receive only
RANGES = ((136, 174), (400, 520))
AIRBAND = (108, 136)

FIELDS = (
    "title",
    "tx_freq",
    "rx_freq",
    "tx_sub_audio(CTCSS=freq/DCS=number)",
    "rx_sub_audio(CTCSS=freq/DCS=number)",
    "tx_power(H/M/L)",
    "bandwidth(12500/25000)",
    "scan(0=OFF/1=ON)",
    "talk around(0=OFF/1=ON)",
    "pre_de_emph_bypass(0=OFF/1=ON)",
    "sign(0=OFF/1=ON)",
    "tx_dis(0=OFF/1=ON)",
    "bclo(0=OFF/1=ON)",
    "mute(0=OFF/1=ON)",
    "rx_modulation(0=FM/1=AM)",
    "tx_modulation(0=FM/1=AM)",
)
# holds an unused slot: a row needs a real frequency to be imported; receive only, out of scans
FILLER = ("Empty", "146520000", "146520000", "0", "0", "L", "25000", "0", "0", "0", "0", "1", "0", "0", "0", "0")
POWER = {Power.LOW: "L", Power.MED: "M", Power.HIGH: "H", Power.TURBO: "H"}


@attr.s(frozen=True)
class Group:
    """
    One channel group.

    :param name: file name and suggested group name
    :param parts: sequence of (zone, channels) regular expressions; the group is the matching channels of each part in turn, in zone order. channels may be empty for the whole zone.
    :param slot: 1-6, the group on the radio; None for a file to swap in when it's wanted
    :param scan: False leaves the group's channels out of scans
    :param end: frequency in MHz of a channel to move to the end of each of the group's files, just before the last channel (slot 29)
    """

    name = attr.ib()
    parts = attr.ib(converter=tuple)
    slot = attr.ib(default=None)
    scan = attr.ib(default=True)
    end = attr.ib(default=None, converter=attr.converters.optional(float))


def groups_from_csv(path):
    """
    Groups from a CSV with the columns Slot, Group, Zone, Channels, Scan, End.

    Rows with the same Group are joined. Without a Group, every zone that matches is a group of its own name.
    """
    groups = {}
    with Path(path).open(newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            slot = (row.get("Slot") or "").strip()
            slot = int(slot) if slot else None
            if slot is not None and not 1 <= slot <= GROUPS:
                raise ValueError("{}: slot {} isn't 1-{}".format(path, slot, GROUPS))
            name = (row.get("Group") or "").strip()
            part = (row["Zone"].strip(), (row.get("Channels") or "").strip())
            scan = (row.get("Scan") or "Yes").strip().lower() != "no"
            end = (row.get("End") or "").strip() or None
            if not name and slot is not None:
                raise ValueError("{}: slot {} needs a Group name".format(path, slot))
            key = name or part
            if key in groups:
                groups[key] = attr.evolve(groups[key], parts=groups[key].parts + (part,))
            else:
                groups[key] = Group(name=name, parts=(part,), slot=slot, scan=scan, end=end)
    slots = [g.slot for g in groups.values() if g.slot is not None]
    if len(slots) != len(set(slots)):
        raise ValueError("{}: two groups have the same slot".format(path))
    return tuple(groups.values())


def tone(value):
    """CTCSS in hundredths of Hz (88.5 -> 8850), DCS as the app shows it (D023 -> 023N), 0 for none."""
    if not value:
        return "0"
    if value.startswith("D"):
        code, polarity = re.fullmatch(r"D(\d{3})([NI]?)", value).groups()
        return code + (polarity or "N")
    return str(round(float(value) * 100))


def hertz(mhz):
    return str(round(mhz * 1000000))


def short_names(names, name_max=NAME_MAX, upper=False):
    """Names cut to name_max, without commas, and with a number at the end of any that would repeat."""
    out, used = [], set()
    for name in names:
        name = name.encode("ascii", "ignore").decode().replace(",", "").strip()
        name = name.upper() if upper else name
        short, n = name[:name_max].strip(), 1
        while short in used:
            n += 1
            short = name[: name_max - len(str(n))].strip() + str(n)
        used.add(short)
        out.append(short)
    return out


def channel_row(ch, name, scan=True, busy_lockout=False):
    return (
        name,
        hertz(ch.transmit_frequency),
        hertz(ch.frequency),
        tone(ch.tone_encode),
        tone(ch.tone_decode),
        POWER[ch.power],
        "12500" if ch.bandwidth is Bandwidth._125 else "25000",
        str(int(scan)),
        "0",
        "0",
        "0",
        str(int(ch.rx_only or not _tunes(ch.transmit_frequency))),
        str(int(busy_lockout)),
        "0",
        "0",
        "0",
    )


def airband_row(mhz, name, scan=True):
    hz = hertz(mhz)
    return (name, hz, hz, "0", "0", "L", "25000", str(int(scan)), "0", "0", "0", "1", "0", "0", "1", "1")


def write_group(path, rows, end=()):
    """The channels, then `end` in the last slots, with fillers between so they land there."""
    room = GROUP_SIZE - len(end)
    if len(rows) > room:
        logger.warning(
            "%s: %s of %s channels fit; left out: %s", path.stem, room, len(rows), ", ".join(r[0] for r in rows[room:])
        )
    rows = list(rows[:room])
    if end:
        rows += [FILLER] * (room - len(rows)) + list(end)
    path.parent.mkdir(parents=True, exist_ok=True)
    # the byte order mark and line ends are those of the app's own files
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f, lineterminator="\r\n")
        writer.writerow(FIELDS)
        writer.writerows(rows)


def write_swap_group(swap_dir, name, rows, end=()):
    """A file to swap in, or as many as the channels need: name.csv, name-2.csv, ..."""
    room = GROUP_SIZE - len(end)
    stem = re.sub(r"[^\w.-]+", "-", name)
    written = []
    for n, start in enumerate(range(0, len(rows), room), 1):
        path = swap_dir / "{}{}.csv".format(stem, "-{}".format(n) if n > 1 else "")
        write_group(path, rows[start : start + room], end)
        written.append(path)
    return written


def _tunes(mhz):
    return any(low <= mhz <= high for low, high in RANGES)


def _usable(ch):
    return isinstance(ch, AnalogChannel) and _tunes(ch.frequency)


def Codeplug_to_uvpro_csv(cp, output_dir, groups, rename=None, last_channel=None, am_airband=()):
    """
    Write a CSV per group: <slot>-<name>.csv for the six on the radio, swap/<name>.csv for the others (more than one file if the zone needs it). Digital channels and bands the radio lacks are left out.

    :param groups: sequence of Group (see groups_from_csv)
    :param rename: function of a channel, giving the name to shorten (default: its own)
    :param last_channel: frequency in MHz of the channel to put in slot 30 of every group, out of scans and with busy channel lockout: the APRS channel, so the radio and HTCommander find it whichever group is in use
    :param am_airband: rows with Zone, Name, Frequency and Scan; each zone becomes a receive-only AM file under swap/
    :return: list of the files written
    """
    rename = rename or (lambda ch: ch.name)
    output_dir = Path(output_dir)
    last = ()
    if last_channel is not None:
        found = [ch for ch in cp.channels if _usable(ch) and ch.frequency == last_channel]
        if not found:
            raise ValueError("No {} MHz channel for the last slot".format(last_channel))
        last = (channel_row(found[0], short_names([rename(found[0])])[0], scan=False, busy_lockout=True),)

    plan = []
    for group in groups:
        if group.name:
            plan.append((group, group.name, group.parts))
        else:
            ((zone_re, channels_re),) = group.parts
            for zone in cp.zones:
                if re.fullmatch(zone_re, zone.name):
                    plan.append((group, zone.name, ((re.escape(zone.name), channels_re),)))

    written = []
    for group, name, parts in plan:
        channels = []
        for zone_re, channels_re in parts:
            for zone in cp.zones:
                if not re.fullmatch(zone_re, zone.name):
                    continue
                for ch in zone.unique_channels:
                    if _usable(ch) and re.match(channels_re, ch.name) and ch.frequency != last_channel and ch not in channels:
                        channels.append(ch)
        at_end = [ch for ch in channels if ch.frequency == group.end][:1]
        channels = [ch for ch in channels if ch not in at_end]
        if not channels:
            logger.info("%s: no channels for this radio; no file written", name)
            continue
        names = short_names(map(rename, channels + at_end))
        rows = [channel_row(ch, short, scan=group.scan) for ch, short in zip(channels + at_end, names)]
        rows, end = rows[: len(channels)], (*rows[len(channels) :], *last)
        if group.slot:
            path = output_dir / "{}-{}.csv".format(group.slot, re.sub(r"[^\w.-]+", "-", name))
            write_group(path, rows, end)
            written.append(path)
        else:
            written += write_swap_group(output_dir / "swap", name, rows, end)

    zones = {}
    for row in am_airband or ():
        if (row.get("Zone") or "").strip() and AIRBAND[0] <= float(row["Frequency"]) < AIRBAND[1]:
            zones.setdefault(row["Zone"].strip(), []).append(row)
    for zone, members in zones.items():
        rows = [
            airband_row(float(r["Frequency"]), short, (r.get("Scan") or "").strip().lower() == "yes")
            for r, short in zip(members, short_names(re.sub(r"\s+\d{3}(\.\d+)?$", "", r["Name"].strip()) for r in members))
        ]
        written += write_swap_group(output_dir / "swap", "Air " + zone, rows, last)
    logger.info("Wrote %s UV-Pro channel groups to '%s'", len(written), output_dir)
    return written
