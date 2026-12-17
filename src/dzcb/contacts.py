"""
dzcb.contacts - digital contact lists from RadioID, with names from the FCC

RadioID publishes every registered DMR and NXDN ID as CSV
(RADIO_ID,CALLSIGN,FIRST_NAME,LAST_NAME,CITY,STATE,COUNTRY). Most rows have
no last name, so US rows are completed from the FCC ULS amateur license
database: the weekly l_amat.zip holds the licensee's name (EN.dat) and the
license status (HD.dat). Only active licenses held by individuals are used.

The RadioID name is kept where it has one (it is the name the operator
registered, often a preferred first name); the FCC fills in what is missing.
"""
import csv
import io
import logging
from pathlib import Path
import time
import zipfile

import attr
import requests

from . import appdir, __version__
from .repeaterbook import CANADIAN_PROVINCES, STATE_POSTAL

logger = logging.getLogger(__name__)

RADIOID_URLS = {
    "dmr": "https://radioid.net/static/user.csv",
    "nxdn": "https://radioid.net/static/nxdn.csv",
}
RADIOID_MAX_AGE = 3600 * 24
FCC_AMATEUR_URL = "https://data.fcc.gov/download/pub/uls/complete/l_amat.zip"
FCC_MAX_AGE = 3600 * 24 * 7
DOWNLOAD_TIMEOUT = 120
USER_AGENT = "dzcb/{}".format(__version__)

# ULS public access record layouts (pipe delimited, 0-based fields)
EN_USI, EN_CALLSIGN, EN_ENTITY_TYPE = 1, 4, 5
EN_FIRST, EN_MIDDLE, EN_LAST, EN_SUFFIX = 8, 9, 10, 11
EN_APPLICANT_TYPE = 23
HD_USI, HD_CALLSIGN, HD_STATUS = 1, 4, 5
FCC_LICENSEE = "L"
FCC_INDIVIDUAL = "I"
FCC_ACTIVE = "A"


@attr.s(frozen=True)
class Contact:
    radio_id = attr.ib(converter=int)
    callsign = attr.ib()
    first_name = attr.ib(default="")
    last_name = attr.ib(default="")
    city = attr.ib(default="")
    state = attr.ib(default="")
    country = attr.ib(default="")

    @property
    def name(self):
        return " ".join(part for part in (self.first_name, self.last_name) if part)

    def short_name(self, limit=16):
        """
        Full name if it fits, else first name and last initial, else the
        first name cut to the limit.
        """
        if len(self.name) <= limit:
            return self.name
        if self.last_name:
            short = "{} {}".format(self.first_name, self.last_name[0])
            if len(short) <= limit:
                return short
        return self.first_name[:limit].rstrip()


def _download(url, path, max_age, what):
    """
    Download url to path unless a copy younger than max_age exists.

    Falls back to a stale copy when the download fails. Returns the path, or
    None when there is no copy at all.
    """
    path = Path(path)
    if path.exists() and path.stat().st_mtime > time.time() - max_age:
        return path
    tmp = path.with_suffix(path.suffix + ".part")
    try:
        logger.info("Downloading %s from %s", what, url)
        with requests.get(
            url,
            stream=True,
            timeout=DOWNLOAD_TIMEOUT,
            headers={"User-Agent": USER_AGENT},
        ) as resp:
            resp.raise_for_status()
            path.parent.mkdir(parents=True, exist_ok=True)
            with tmp.open("wb") as f:
                for chunk in resp.iter_content(chunk_size=1 << 20):
                    f.write(chunk)
        tmp.replace(path)
    except requests.RequestException as exc:
        if tmp.exists():
            tmp.unlink()
        if path.exists():
            logger.warning("%s download failed (%s); using the cached copy", what, exc)
        else:
            logger.warning("%s download failed (%s); skipping", what, exc)
            return None
    return path


def _cache_dir(cache_dir):
    return Path(cache_dir or appdir.user_cache_dir)


def _state_names(states):
    """
    Lowercase full state/province names for postal codes or names.
    """
    names = set()
    for state in states:
        key = state.strip()
        names.add(
            STATE_POSTAL.get(key.upper())
            or CANADIAN_PROVINCES.get(key.upper())
            or key.lower()
        )
    return names


def read_radioid(lines, states=None):
    """
    Parse a RadioID CSV dump, keeping rows whose STATE is in states (postal
    codes or names, any case). Rows with a bad RADIO_ID are skipped.
    """
    wanted = _state_names(states) if states else None
    contacts = []
    for row in csv.DictReader(lines):
        if wanted is not None and (row.get("STATE") or "").strip().lower() not in wanted:
            continue
        try:
            contacts.append(
                Contact(
                    radio_id=row["RADIO_ID"],
                    callsign=(row.get("CALLSIGN") or "").strip().upper(),
                    first_name=_clean(row.get("FIRST_NAME")),
                    last_name=_clean(row.get("LAST_NAME")),
                    city=_clean(row.get("CITY")),
                    state=(row.get("STATE") or "").strip(),
                    country=(row.get("COUNTRY") or "").strip(),
                )
            )
        except (KeyError, ValueError):
            continue
    return contacts


def _clean(value):
    """
    Collapse whitespace and title-case values that are all upper or all lower
    case ("JOHN" -> "John"); mixed case ("McDonald") is kept as entered.
    """
    value = " ".join((value or "").split())
    if value and (value.isupper() or value.islower()):
        value = value.title()
    return value


def read_fcc_names(fcc_zip, callsigns):
    """
    Return {callsign: (first, last)} from an FCC l_amat.zip for the given
    callsigns, from licenses held by individuals: the active license, else
    the newest expired or cancelled one (the name is still the holder's, and
    RadioID keeps users whose licenses lapsed).
    """
    callsigns = set(callsigns)
    with zipfile.ZipFile(fcc_zip) as zf:
        status = {}
        with zf.open("HD.dat") as f:
            for line in io.TextIOWrapper(f, encoding="latin-1", newline=""):
                fields = line.split("|")
                if len(fields) <= HD_STATUS:
                    continue
                if fields[HD_CALLSIGN] in callsigns:
                    status[fields[HD_USI]] = fields[HD_STATUS]
        # callsign -> (active, usi, name): the best record wins
        best = {}
        with zf.open("EN.dat") as f:
            for line in io.TextIOWrapper(f, encoding="latin-1", newline=""):
                fields = line.split("|")
                if len(fields) <= EN_APPLICANT_TYPE:
                    continue
                usi = fields[EN_USI]
                if (
                    usi in status
                    and fields[EN_CALLSIGN] in callsigns
                    and fields[EN_ENTITY_TYPE] == FCC_LICENSEE
                    and fields[EN_APPLICANT_TYPE] == FCC_INDIVIDUAL
                ):
                    last = _clean(fields[EN_LAST])
                    if fields[EN_SUFFIX].strip():
                        last = "{} {}".format(last, _clean(fields[EN_SUFFIX]))
                    rank = (status[usi] == FCC_ACTIVE, int(usi) if usi.isdigit() else 0)
                    callsign = fields[EN_CALLSIGN]
                    if callsign not in best or rank > best[callsign][0]:
                        best[callsign] = (rank, (_clean(fields[EN_FIRST]), last))
    return {callsign: name for callsign, (_, name) in best.items()}


def merge_fcc_names(contacts, fcc_names):
    """
    Fill a contact's missing first or last name from the FCC record for its
    callsign. Names RadioID already has are kept.
    """
    merged = []
    filled = 0
    for contact in contacts:
        first, last = fcc_names.get(contact.callsign, ("", ""))
        given = contact.first_name
        if last and not contact.last_name:
            words = given.lower().split()
            if words == [last.lower()] and first:
                # RadioID has only the surname, in FIRST_NAME: use the FCC's name
                given = first
            elif last.lower() in words:
                # RadioID put the whole name in FIRST_NAME
                last = ""
            elif len(words) > 1 and words[-1].rstrip(".") == last[0].lower():
                # "Richard S" + "Smith": drop the initial the surname replaces
                given = given.rsplit(None, 1)[0]
        new = attr.evolve(
            contact,
            first_name=given or first,
            last_name=contact.last_name or last,
        )
        if new != contact:
            filled += 1
        merged.append(new)
    logger.info("FCC names completed %d of %d contacts", filled, len(contacts))
    return merged


def fetch_contacts(kind, states, fcc_names=True, cache_dir=None):
    """
    Download (or reuse the cached) RadioID dump for kind ("dmr" or "nxdn"),
    keep the given states, and complete names from the FCC database.

    Returns a list of Contact sorted by radio ID; empty if RadioID is
    unreachable and nothing is cached.
    """
    cachedir = _cache_dir(cache_dir)
    path = _download(
        RADIOID_URLS[kind],
        cachedir / "radioid_{}.csv".format(kind),
        RADIOID_MAX_AGE,
        "RadioID {} database".format(kind.upper()),
    )
    if path is None:
        return []
    with path.open(newline="", encoding="utf-8", errors="replace") as f:
        contacts = read_radioid(f, states)
    if fcc_names and any(c.country == "United States" for c in contacts):
        fcc_zip = _download(
            FCC_AMATEUR_URL,
            cachedir / "fcc_l_amat.zip",
            FCC_MAX_AGE,
            "FCC amateur license database",
        )
        if fcc_zip is not None:
            contacts = merge_fcc_names(
                contacts, read_fcc_names(fcc_zip, (c.callsign for c in contacts))
            )
    contacts.sort(key=lambda c: c.radio_id)
    logger.info("Loaded %d %s contacts for %s", len(contacts), kind.upper(), ", ".join(states))
    return contacts
