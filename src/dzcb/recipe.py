"""
A recipe describes how to generate a codeplug
"""
from importlib_resources import files
import csv
import json
import logging
from pathlib import Path
import shutil
from typing import Any, Union

import attr

from dzcb import __version__
import dzcb.anytone
import dzcb.anytone_json
import dzcb.brandmeister
import dzcb.chirp
import dzcb.contacts
import dzcb.data
import dzcb.farnsworth
import dzcb.gb3gf
import dzcb.log
import dzcb.model
import dzcb.output.dmrconfig
import dzcb.output.radiofoundry
import dzcb.repeaterbook
import dzcb.pnwdigital
import dzcb.seattledmr
import dzcb.uvpro


logger = logging.getLogger("dzcb.recipe")


# attr validator aliases
required_bool = attr.validators.instance_of(bool)
optional_bool = attr.validators.optional(required_bool)
str_or_Path = attr.validators.instance_of((str, Path))
optional_str_or_Path = attr.validators.optional(str_or_Path)
sequence_of_Path = attr.validators.optional(
    attr.validators.deep_iterable(member_validator=attr.validators.instance_of(Path))
)
sequence_of_str_or_path = attr.validators.optional(
    attr.validators.deep_iterable(
        member_validator=attr.validators.instance_of((str, Path))
    )
)


def maybe_path(obj: Any) -> Union[Any, Path]:
    """
    If the obj is a valid path that exists, return a Path
    """
    try:
        p = Path(obj)
    except Exception:
        pass
    else:
        if p.exists():
            return p
        else:
            # attempt to open the file to raise error
            p.open("r")
    return obj


def foreach_factory(func, optional=False, return_type=tuple):
    def _func_caller(objs):
        if optional and objs is None:
            return
        return return_type(func(obj) for obj in objs)

    return _func_caller


def Path_or_sequence_of_maybe_path(obj):
    obj = maybe_path(obj)
    if isinstance(obj, Path):
        return (obj,)
    return foreach_factory(maybe_path, optional=True)(obj)


def from_csv_or_Path(obj, from_csv_cls):
    # set the error before we overwrite obj
    error = "Cannot make an {} object from {!r}".format(from_csv_cls.__name__, obj)

    obj = maybe_path(obj)
    if isinstance(obj, (from_csv_cls, Path)):
        return obj

    try:
        if isinstance(obj, str):
            maybe_lines = obj.splitlines()
        else:
            maybe_lines = tuple(obj)  # cast tuple in case obj is a file-like
        return from_csv_cls.from_csv(maybe_lines)
    except Exception as e:  # TypeError not iterable or parse error
        raise ValueError(error) from e


def Ordering_or_Path(obj):
    return from_csv_or_Path(obj, from_csv_cls=dzcb.model.Ordering)


def to_sequence_of_Ordering_or_Path(obj):
    obj = maybe_path(obj)
    if isinstance(obj, (dzcb.model.Ordering, Path)):
        return (obj,)
    return foreach_factory(Ordering_or_Path, optional=True)(obj)


sequence_of_Ordering_or_Path = attr.validators.optional(
    attr.validators.deep_iterable(
        member_validator=attr.validators.instance_of((dzcb.model.Ordering, Path))
    )
)


def Replacements_or_Path(obj):
    return from_csv_or_Path(obj, from_csv_cls=dzcb.model.Replacements)


def to_sequence_of_Replacements_or_Path(obj):
    obj = maybe_path(obj)
    if isinstance(obj, (dzcb.model.Replacements, Path)):
        return (obj,)
    return foreach_factory(Replacements_or_Path, optional=True)(obj)


sequence_of_Replacements_or_Path = attr.validators.optional(
    attr.validators.deep_iterable(
        member_validator=attr.validators.instance_of((dzcb.model.Replacements, Path))
    )
)


def bool_or_sequence_of_maybe_path(obj):
    if isinstance(obj, bool):
        return obj
    obj = maybe_path(obj)
    if isinstance(obj, Path):
        return (obj,)
    return foreach_factory(maybe_path, optional=True)(obj)


def bool_or_sequence_of_Path(instance, attribute, value):
    if value in (None, True, False):
        return
    attr.validators.deep_iterable(member_validator=attr.validators.instance_of(Path))(
        instance, attribute, value
    )


def append_dir_and_create(path, *components):
    new_path = Path(path)
    if components:
        new_path = new_path / Path(*components)
    new_path.mkdir(parents=True, exist_ok=True)
    return new_path


def cache_user_or_default_text(object_name, user_path, default_path, cache_dir):
    """
    Read text from a user-specified or default path for object_name.

    Side-effects:
      * Logging at info level, mentioning object_name and the path used
      * Copying either the user_path or default_path to cache_dir

    Return:
        Text of file content or empty string if neither path or default are specified
    """
    if user_path is None:
        if not default_path:
            return ""
        path = Path(default_path)
        logger.info("Cache default %s: '%s'", object_name, path.absolute())
    else:
        path = Path(user_path)
        logger.info(
            "Cache %s%s: '%s'",
            "user-specified " if default_path else "",
            object_name,
            path.absolute(),
        )
    dest = cache_dir / path.name
    shutil.copy(path, dest)
    return dest.read_text()


def cache_user_or_default_json(object_name, user_path, default_path, cache_dir):
    """
    Read JSON from a user-specified or default path for object_name.

    Side-effects:
      * Logging at info level, mentioning object_name and the path used
      * Copying either the user_path or default_path to cache_dir

    Return:
        Python objects
    """
    text = cache_user_or_default_text(
        object_name=object_name,
        user_path=user_path,
        default_path=default_path,
        cache_dir=cache_dir,
    )
    if text:
        return json.loads(text)


@attr.s
class CodeplugRecipe:
    """
    The input/manipulation/output of a codeplug.

    The CodeplugRecipe is instantiated by dzcb.__main__ (command line interface)
    or directly in any python script to fetch, update, and generate codeplugs for
    multiple output formats.

    First, all of the sources are processed, downloading and copying CSV files in the
    output "cache" directory.

    :param source_pnwdigital: True to download pnwdigital.net ACB files to cache dir
    :param source_seattledm: True to download seattledmr.org ACB files to cache dir
    :param source_default_k7abd: True to copy bundled k7abd simplex and hotspot pair files to cache dir
    :param source_k7abd: sequence of Path to directories containing k7abd CSV files to copy to cache dir
    :param source_repeaterbook_proximity: sequence of Path to repeaterbook proximity CSV files.
        Proximity CSV is used to create Analog k7abd zone files in the cache dir.
    :param repeaterbook_states: sequence of US State or Canadian Province to include in
        proximity search. Minimize this set to reduce generation time.
    :param repeaterbook_name_format: optional. format string for converting repeaterbook API dict to
        name in the k7abd output file.
    :param source_repeaterbook_routes: optional. Path to a route zones CSV (Zone Name, Export,
        band and criteria columns); each Export file in repeaterbook_exports becomes one zone in
        the export's order (e.g. a highway export, in direction of travel).
    :param repeaterbook_leads: optional. Path to a pinned leads CSV (Zone Name, Callsign,
        Frequency, optional Input Frequency, PL Tone, TSQ Tone, City, Landmark): those repeaters
        go first in the named proximity or route zones, even if they weren't in the zone.
    :param repeaterbook_exports: optional. Path to a RepeaterBook website "Custom CSV" export, or a
        folder of them, used for proximity zones when the RepeaterBook API can't be used.
    :param merge_zones: optional. Combine same-named zones from different K7ABD files into one
        zone (analog channels first, then digital), instead of numbering the later ones.

    Note: source_k7abd and source_repeaterbook_proximity also accept a sequence of string
    (CSV with newlines)

    Next, the k7abd format CSV files are assembled into a dzcb.model.Codeplug
    and manipulations are applied as specified.

    :param scanlists_json: JSON string or Path to JSON file containing additional scanlists
        {"scanlist1": ["ch1", "ch2", ..., "chN"], "scanlist2": ["ch1", "ch2"], ..., "scanlistN": [...]}
    :param include: sequence of Ordering object or Path to ordering CSV file to be included
    :param exclude: sequence of Ordering object or Path to ordering CSV file to be excluded
    :param order: sequence of Ordering object or Path to ordering CSV file for ordering objects
    :param reverse_order: sequence of Ordering object or Path to ordering CSV file for reverse ordering objects
    :param replacements: sequence of Replacements object or Path to replacements CSV file

    Finally, the resulting codeplug is prepared for output to multiple formats. Additional
    filtering or expansion may occur at this point as well.

    :param output_anytone: if True, target the latest CPS version for each support radio.
        Otherwise a sequence of supported radio/CPS strings is expected:

            * "578_1_11", "578_1_21", "578_1_22"
            * "868_1_39"
            * "878_1_21", "878_4_00"
            * "890_1_05" (alias "890_1_03")

    :param anytone_talkgroup_metadata: if True, fill the State, Country and Remarks
        talkgroup columns (newer CPS formats) using the Brandmeister talkgroup list.
    :param anytone_gps_roaming: if True, write GPSRoaming.CSV from proximity zones
        marked Roam=Yes (newer CPS formats).
    :param anytone_scanlist_keep: channel names that stay in an Anytone scan
        list cut to the radio's 50 channels, in its last slots (e.g. a calling
        channel at the end of a long zone).
    :param anytone_json_base: path to a CPS JSON export (the directory with
        the .LSTJ file), or a settings folder kept from exports with
        ``python -m dzcb.anytone_json settings`` (common/ plus a folder per
        model). For each model it has settings for (890 CPS 1.06, 578 CPS
        1.22) whose CSV codeplug is an Anytone output, a JSON codeplug is
        written to anytone_json/<model>: dzcb's channels, zones, scan lists,
        talkgroups and GPS roaming, with every other setting copied from the
        settings.
    :param anytone_json_only: if True, a model with a JSON codeplug gets no CSV
        codeplug in anytone/<model>. The few CSVs to import after the JSON are
        in anytone_json/<model>/csv either way.
    :param anytone_channel_overrides: Anytone channel settings dzcb has no
        field for, as dicts: "set" holds channel CSV columns and values (e.g.
        {"APRS RX": "On", "Busy Lock/TX Permit": "Channel Free"}) for the
        channels matching "name" (a regular expression) and/or "frequency"
        (RX MHz), on the models whose ids start with one of "models" (e.g.
        ["890"]; all when absent). Columns a model doesn't have are skipped; the JSON codeplugs
        carry them too.
    :param anytone_fm_broadcast: CSV file of FM broadcast stations (columns
        Frequency in MHz, Name, optional Scan "Add"/"Del"; other columns are
        ignored), written in order as the Anytone FM radio memories (FM.CSV, and
        Fmdata.json in the JSON codeplugs). Names appear on models with a name
        column (890). When unset the radios' FM memories are left alone.
    :param anytone_am_airband: CSV file of AM airband channels by zone
        (columns Zone, Name, Frequency in MHz, Scan "Yes"/"No"; a blank Zone
        keeps a channel as a memory only; other columns are ignored), written
        as the Anytone airband memories and zones (AMAir.CSV, AMZone.CSV, and
        their JSON tables): 890 with zones, 578 memories only. Names must be
        unique. When unset the radios' AM tables are left alone.
    :param anytone_zone_defaults: the channel Anytone zones start on, set as
        both the A (main) and B (sub) channel: dicts with "zone" and "channel"
        regular expressions (matched from the start, case ignored); the first
        default whose zone pattern matches and that has a matching channel
        wins. Zones without one start on their first channel.
    :param anytone_options: {option.json key: value} Optional Settings set the same on every Anytone JSON codeplug (e.g. {"Beep": "0"}), overriding the settings base (option.json or Cur_Opt_Ex.json); a key a model has in neither is logged and skipped.
    :param digital_contacts_friends: callsigns marked as friends in the JSON
        codeplugs' digital contact lists.
    :param digital_contacts_states: sequence of US states / Canadian provinces
        (postal codes or names). When set, DMR and NXDN contact lists of the
        RadioID users in those states are written for models that have them
        (newer CPS formats; NXDN on the 890 only).
    :param digital_contacts_fcc_names: if True (default), complete missing first
        and last names of US contacts from the FCC amateur license database.

    :param output_dmrconfig: if True, target all default dmrconfig templates.
        Otherwise a sequence of Path to dmrconfig template conf files is expected.
    :param output_farnsworth: if True, target all default editcp templates.
        Otherwise a sequence of Path to farnsworth template conf files is expected.
    :param output_gb3gf: if True, target OpenGD77 via GB3BF CSV import tool
        No other models are supported at this time.
    :param output_chirp: sequence of dzcb.chirp.Radio; writes a CHIRP CSV for each.
    :param output_uvpro: CSV file of BTECH UV-Pro channel groups (columns Slot, Group, Zone, Channels, Scan, End; see dzcb.uvpro.groups_from_csv). Writes a CSV per group for the BTECH UV Programmer app or HTCommander, with the zones of anytone_am_airband as AM groups.
    :param uvpro_rename: function of a channel, giving the name to shorten to the UV-Pro's 10 characters.
    :param uvpro_last_channel: frequency in MHz of the channel in slot 30 of every UV-Pro group (APRS).
    :param output_radiofoundry: if True, write a YAML codeplug for the RadioFoundry Codeplug Editor.
        Otherwise a sequence of Path to YAML templates with the radio's own settings is expected.
    """

    # input control
    source_pnwdigital = attr.ib(default=False, validator=required_bool, converter=bool)
    source_seattledmr = attr.ib(default=False, validator=required_bool, converter=bool)
    source_default_k7abd = attr.ib(
        default=False, validator=required_bool, converter=bool
    )
    source_k7abd = attr.ib(
        default=None,
        validator=sequence_of_Path,
        converter=Path_or_sequence_of_maybe_path,
    )
    source_repeaterbook_proximity = attr.ib(
        default=None,
        validator=sequence_of_Path,
        converter=Path_or_sequence_of_maybe_path,
    )
    source_repeaterbook_routes = attr.ib(
        default=None, validator=optional_str_or_Path, converter=maybe_path
    )

    # manipulation
    scanlists_json = attr.ib(
        default=None, validator=optional_str_or_Path, converter=maybe_path
    )
    ordering_field = dict(
        validator=sequence_of_Ordering_or_Path,
        converter=to_sequence_of_Ordering_or_Path,
    )
    include = attr.ib(default=None, **ordering_field)
    exclude = attr.ib(default=None, **ordering_field)
    order = attr.ib(default=None, **ordering_field)
    reverse_order = attr.ib(default=None, **ordering_field)
    replacements = attr.ib(
        default=None,
        validator=sequence_of_Replacements_or_Path,
        converter=to_sequence_of_Replacements_or_Path,
    )

    # output control
    output_anytone = attr.ib(default=None)
    output_dmrconfig = attr.ib(
        default=None,
        validator=bool_or_sequence_of_Path,
        converter=bool_or_sequence_of_maybe_path,
    )
    output_farnsworth = attr.ib(
        default=None,
        validator=bool_or_sequence_of_Path,
        converter=bool_or_sequence_of_maybe_path,
    )
    output_gb3gf = attr.ib(default=None)
    output_radiofoundry = attr.ib(
        default=None,
        validator=bool_or_sequence_of_Path,
        converter=bool_or_sequence_of_maybe_path,
    )

    output_chirp = attr.ib(factory=tuple, converter=tuple)
    output_uvpro = attr.ib(default=None, validator=optional_str_or_Path, converter=maybe_path)
    uvpro_rename = attr.ib(default=None, validator=attr.validators.optional(attr.validators.is_callable()))
    uvpro_last_channel = attr.ib(default=None, converter=attr.converters.optional(float))

    merge_zones = attr.ib(default=False, validator=required_bool, converter=bool)

    anytone_talkgroup_metadata = attr.ib(
        default=False, validator=required_bool, converter=bool
    )
    anytone_gps_roaming = attr.ib(default=False, validator=required_bool, converter=bool)
    anytone_scanlist_keep = attr.ib(factory=tuple, converter=tuple)
    anytone_json_base = attr.ib(
        default=None, validator=optional_str_or_Path, converter=maybe_path
    )
    anytone_json_only = attr.ib(default=False, validator=required_bool, converter=bool)
    anytone_channel_overrides = attr.ib(factory=tuple, converter=tuple)
    anytone_zone_defaults = attr.ib(factory=tuple, converter=tuple)
    anytone_am_airband = attr.ib(default=None, validator=optional_str_or_Path, converter=maybe_path)
    anytone_fm_broadcast = attr.ib(default=None, validator=optional_str_or_Path, converter=maybe_path)
    anytone_options = attr.ib(factory=dict, converter=dict)
    digital_contacts_friends = attr.ib(factory=tuple, converter=tuple)
    digital_contacts_states = attr.ib(default=None)
    digital_contacts_fcc_names = attr.ib(
        default=True, validator=required_bool, converter=bool
    )

    # additional options
    repeaterbook_states = attr.ib(default=dzcb.repeaterbook.REPEATERBOOK_DEFAULT_STATES)
    repeaterbook_name_format = attr.ib(
        default=dzcb.repeaterbook.REPEATERBOOK_DEFAULT_NAME_FORMAT
    )
    repeaterbook_exports = attr.ib(
        default=None, validator=optional_str_or_Path, converter=maybe_path
    )
    repeaterbook_leads = attr.ib(
        default=None, validator=optional_str_or_Path, converter=maybe_path
    )

    # these are used during generation and cannot be initialized
    _output_dir = attr.ib(default=None, init=False)
    _cache_dir = attr.ib(default=None, init=False)
    _input_dir = attr.ib(default=None, init=False)
    _ordering = attr.ib(default=None, init=False)
    _replacements = attr.ib(default=None, init=False)
    _scanlists = attr.ib(default=None, init=False)
    _gps_roaming = attr.ib(factory=list, init=False)
    _digital_contacts = attr.ib(factory=dict, init=False)
    _codeplug = attr.ib(default=None, init=False)
    _codeplug_expanded = attr.ib(default=None, init=False)

    @output_anytone.validator
    def _output_anytone_validator(self, attribute, value):
        if value in (None, True, False):
            return
        for rcps in value:
            if rcps not in dzcb.anytone.SUPPORTED_RADIOS:
                raise ValueError(
                    "{!r} is not a supported Radio/CPS version ({})".format(
                        rcps, ", ".join(dzcb.anytone.SUPPORTED_RADIOS.keys())
                    )
                )

    @output_gb3gf.validator
    def _output_gb3gf_validator(self, attribute, value):
        if value in (None, True, False):
            return
        for radio in value:
            if radio not in dzcb.gb3gf.SUPPORTED_RADIOS:
                raise ValueError(
                    "{!r} is not a supported Radio ({})".format(
                        radio, ", ".join(dzcb.gb3gf.SUPPORTED_RADIOS)
                    )
                )

    def initialize(self, output_dir):
        self._output_dir = append_dir_and_create(output_dir).resolve()
        dzcb.log.init_logging(log_path=self.output_dir)
        logger.info("dzcb %s output_dir='%s'", __version__, self.output_dir)
        self.init_ordering()
        self.init_replacements()
        self.init_scanlists()

    @property
    def output_dir(self):
        if self._output_dir is None:
            raise RuntimeError("output_dir is not set. call initialize()")
        return self._output_dir

    @property
    def cache_dir(self):
        if self._cache_dir is None:
            self._cache_dir = append_dir_and_create(self._output_dir, "cache")
            logger.debug(
                "Cache downloaded and generated files to: '%s'", self._cache_dir
            )
        return self._cache_dir

    @property
    def input_dir(self):
        if self._input_dir is None:
            self._input_dir = append_dir_and_create(self._output_dir, "input")
            logger.debug("Cache input files to: '%s'", self._input_dir)
        return self._input_dir

    def init_ordering(self):
        # get overall ordering objects first and raise any validation errors
        ordering = {}
        for oarg_name in ["include", "exclude", "order", "reverse_order"]:
            ordering[oarg_name] = dzcb.model.Ordering()
            for order_obj in getattr(self, oarg_name) or tuple():
                if not isinstance(order_obj, dzcb.model.Ordering):
                    order_obj = dzcb.model.Ordering.from_csv(
                        cache_user_or_default_text(
                            object_name=oarg_name,
                            user_path=order_obj,
                            default_path=None,
                            cache_dir=self.input_dir,
                        ).splitlines()
                    )
                ordering[oarg_name] += order_obj
        self._ordering = ordering

    def init_replacements(self):
        replacements = dzcb.model.Replacements()
        for rep_obj in self.replacements or tuple():
            if not isinstance(rep_obj, dzcb.model.Replacements):
                rep_obj = dzcb.model.Replacements.from_csv(
                    cache_user_or_default_text(
                        object_name="replacements",
                        user_path=rep_obj,
                        default_path=None,
                        cache_dir=self.input_dir,
                    ).splitlines()
                )
            replacements += rep_obj
        self._replacements = replacements

    def init_scanlists(self):
        try:
            # handle the case where it's a json string
            self._scanlists = json.loads(self.scanlists_json)
            return
        except TypeError:
            pass

        default_scanlists = None
        if self.source_default_k7abd:
            # the default scanlists go with the default analog zones
            default_scanlists = files(dzcb.data).joinpath("scanlists.json")
        self._scanlists = cache_user_or_default_json(
            object_name="scanlists",
            user_path=self.scanlists_json,
            default_path=default_scanlists,
            cache_dir=self.input_dir,
        )

    def _repeaterbook_leads(self):
        if not self.repeaterbook_leads:
            return {}
        leads_csv = cache_user_or_default_text(
            "repeaterbook leads csv",
            self.repeaterbook_leads,
            default_path=None,
            cache_dir=self.input_dir,
        )
        return dzcb.repeaterbook.load_leads(leads_csv.splitlines())

    def repeaterbook_proximity(self):
        if not self.source_repeaterbook_proximity:
            return
        for src in self.source_repeaterbook_proximity:
            zone_csv = cache_user_or_default_text(
                "repeaterbook proximity csv",
                src,
                default_path=None,
                cache_dir=self.input_dir,
            )
            dzcb.repeaterbook.zones_to_k7abd(
                input_csv=zone_csv.splitlines(),
                output_dir=self.cache_dir,
                states=self.repeaterbook_states,
                name_format=self.repeaterbook_name_format,
                exports=self.repeaterbook_exports,
                leads=self._repeaterbook_leads(),
                gps_roaming=self._gps_roaming,
            )

    def repeaterbook_routes(self):
        if not self.source_repeaterbook_routes:
            return
        exports = dzcb.repeaterbook.exports_path(self.repeaterbook_exports)
        if not exports:
            logger.warning(
                "Skipping RepeaterBook route zones: they need website export CSV files "
                "(repeaterbook_exports or %s)",
                dzcb.repeaterbook.REPEATERBOOK_EXPORTS_ENV,
            )
            return
        routes_csv = cache_user_or_default_text(
            "repeaterbook routes csv",
            self.source_repeaterbook_routes,
            default_path=None,
            cache_dir=self.input_dir,
        )
        leads = self._repeaterbook_leads()
        pool = []
        if leads:
            # pins may name repeaters from the proximity data
            try:
                pool = list(
                    dzcb.repeaterbook.iter_repeaters(
                        states=self.repeaterbook_states, exports=exports
                    )
                )
            except dzcb.repeaterbook.RepeaterbookAuthMissing:
                pass
        dzcb.repeaterbook.route_zones_to_k7abd(
            input_csv=routes_csv.splitlines(),
            output_dir=self.cache_dir,
            exports_dir=exports,
            states=self.repeaterbook_states,
            name_format=self.repeaterbook_name_format,
            leads=leads,
            pool=pool,
        )

    def pnwdigital(self):
        if not self.source_pnwdigital:
            return
        dzcb.pnwdigital.cache_repeaters(self.cache_dir)

    def seattledmr(self):
        if not self.source_seattledmr:
            return
        dzcb.seattledmr.cache_repeaters(self.cache_dir)

    def default_k7abd(self):
        if not self.source_default_k7abd:
            return
        default_k7abd_path = files(dzcb.data) / "k7abd"
        logger.info("Cache default k7abd zones from: '%s'", default_k7abd_path)
        shutil.copytree(default_k7abd_path, self.cache_dir, dirs_exist_ok=True)

    def k7abd(self):
        if not self.source_k7abd:
            return
        for abd_dir in self.source_k7abd:
            logger.info("Cache k7abd zones from: '%s'", abd_dir)
            shutil.copytree(abd_dir, self.cache_dir, dirs_exist_ok=True)

    def source(self):
        self.repeaterbook_proximity()
        self.repeaterbook_routes()
        self.pnwdigital()
        self.seattledmr()
        self.default_k7abd()
        self.k7abd()

    def build_codeplug(self):
        self._codeplug = (
            dzcb.k7abd.Codeplug_from_k7abd(self.cache_dir, merge_zones=self.merge_zones)
            .filter(replacements=self._replacements, **self._ordering)
            .replace_scanlists(self._scanlists)
        )
        logger.info("Generated %s", self._codeplug)

    def expand_codeplug(self):
        self._codeplug_expanded = (
            self._codeplug.expand_static_talkgroups()
            .filter(replacements=self._replacements, **self._ordering)
            .replace_scanlists(self._scanlists)
        )
        logger.info("Expand static talkgroups %s", self._codeplug_expanded)

    def codeplug(self):
        self.build_codeplug()
        self.expand_codeplug()

    @staticmethod
    def _read_rows(path, required):
        """Rows of a CSV input with a value in the required column, or None without a path."""
        if path is None:
            return None
        with Path(path).open(newline="", encoding="utf-8-sig") as f:
            return [row for row in csv.DictReader(f) if (row.get(required) or "").strip()]

    def anytone(self):
        if not self.output_anytone:
            return  # False or None, skip output
        if self.output_anytone is True:
            # default is "latest supported models"
            models = None
        else:
            models = self.output_anytone
        anytone_outdir = append_dir_and_create(self.output_dir, "anytone")
        dzcb.anytone.Codeplug_to_anytone_csv(
            cp=self._codeplug_expanded,
            output_dir=anytone_outdir,
            models=models,
            talkgroup_metadata=(
                dzcb.brandmeister.TalkgroupMetadata()
                if self.anytone_talkgroup_metadata
                else None
            ),
            gps_roaming=self._gps_roaming if self.anytone_gps_roaming else None,
            digital_contacts=self.digital_contacts("dmr"),
            nxdn_contacts=self.digital_contacts("nxdn"),
            scanlist_keep=self.anytone_scanlist_keep,
            channel_overrides=self.anytone_channel_overrides,
            fm_broadcast=self._read_rows(self.anytone_fm_broadcast, "Frequency"),
            am_airband=self._read_rows(self.anytone_am_airband, "Frequency"),
            zone_defaults=self.anytone_zone_defaults,
        )
        if self.anytone_json_base:
            bases = dzcb.anytone_json.settings_bases(self.anytone_json_base)
            if not bases:
                logger.warning(
                    "anytone_json_base %s holds no CPS JSON settings; no JSON codeplug written",
                    self.anytone_json_base,
                )
            for model_type, base in bases.items():
                model = dzcb.anytone_json.MODELS.get(model_type)
                if model is None:
                    logger.warning("No JSON layout known for %s; no JSON codeplug written", model_type)
                    continue
                csv_dir = next(
                    (anytone_outdir / m for m in model["csv_models"] if (anytone_outdir / m).is_dir()),
                    None,
                )
                if csv_dir is None:
                    logger.warning(
                        "JSON settings for %s, but none of %s is an Anytone output; "
                        "no %s JSON codeplug written",
                        model_type,
                        ", ".join(model["csv_models"]),
                        model_type,
                    )
                    continue
                dzcb.anytone_json.csv_to_anytone_json(
                    csv_dir,
                    base,
                    append_dir_and_create(self.output_dir, "anytone_json", model["json_folder"]),
                    friends=self.digital_contacts_friends,
                    options=self.anytone_options,
                )
                if self.anytone_json_only:
                    shutil.rmtree(csv_dir)

    def digital_contacts(self, kind):
        """
        RadioID contacts for digital_contacts_states, fetched once per build.
        """
        if not self.digital_contacts_states:
            return None
        if kind not in self._digital_contacts:
            self._digital_contacts[kind] = dzcb.contacts.fetch_contacts(
                kind,
                tuple(self.digital_contacts_states),
                fcc_names=self.digital_contacts_fcc_names,
            )
        return self._digital_contacts[kind]

    @staticmethod
    def _templates_from_default(user_sequence, default_dir, suffix):
        if user_sequence is True:
            defaults = []
            # Iterate through all templates, generating codeplug for each
            for f in (files(dzcb.data) / default_dir).iterdir():
                if f.suffix != suffix:
                    continue
                defaults.append(f)
            return defaults
        return user_sequence

    def dmrconfig(self):
        if not self.output_dmrconfig:
            return
        dmrconfig_templates = self._templates_from_default(
            self.output_dmrconfig, "dmrconfig", ".conf"
        )

        dm_outdir = append_dir_and_create(self.output_dir, "dmrconfig")
        for dt in dmrconfig_templates:
            outfile = dm_outdir / dt.name
            outfile.write_text(
                dzcb.output.dmrconfig.Dmrconfig_Codeplug.from_codeplug(
                    self._codeplug_expanded,
                    template=cache_user_or_default_text(
                        "dmrconfig template",
                        dt,
                        default_path=None,
                        cache_dir=self.input_dir,
                    ),
                ).render_template()
            )
            logger.info("Wrote dmrconfig conf to '%s'", outfile)

    def farnsworth(self):
        if not self.output_farnsworth:
            return
        farnsworth_templates = self._templates_from_default(
            self.output_farnsworth, "farnsworth", ".json"
        )

        fw_outdir = append_dir_and_create(self.output_dir, "editcp")
        for ftj in farnsworth_templates:
            outfile = fw_outdir / ftj.name
            outfile.write_text(
                dzcb.farnsworth.Codeplug_to_json(
                    cp=self._codeplug_expanded,
                    based_on=cache_user_or_default_text(
                        "farnsworth template",
                        ftj,
                        default_path=None,
                        cache_dir=self.input_dir,
                    ),
                )
            )
            logger.info("Wrote editcp JSON to '%s'", outfile)

    def gb3gf(self):
        # GB3GF CSV - Radioddity GD77/OpenGD77, TYT MD-380, MD-9600, Baofeng DM1801, RD-5R
        # XXX: Only support OpenGD77 at the moment
        if not self.output_gb3gf:
            return  # False or None, skip output
        if self.output_gb3gf is True:
            # default is "latest supported models"
            radios = dzcb.gb3gf.DEFAULT_SUPPORTED_RADIOS
        else:
            radios = self.output_gb3gf
        for radio in radios:
            gb3gf_outdir = append_dir_and_create(self.output_dir, "gb3gf")
            if radio == "opengd77":
                opengd77_outdir = append_dir_and_create(gb3gf_outdir, "opengd77")
                dzcb.gb3gf.Codeplug_to_gb3gf_opengd77_csv(
                    cp=self._codeplug,
                    output_dir=opengd77_outdir,
                )

    def radiofoundry(self):
        if not self.output_radiofoundry:
            return
        rf_outdir = append_dir_and_create(self.output_dir, "radiofoundry")
        if self.output_radiofoundry is True:
            outputs = [("codeplug.yaml", None)]
        else:
            outputs = [
                (
                    path.name,
                    cache_user_or_default_text(
                        "radiofoundry template",
                        path,
                        default_path=None,
                        cache_dir=self.input_dir,
                    ),
                )
                for path in self.output_radiofoundry
            ]
        for name, template in outputs:
            outfile = rf_outdir / name
            # one channel per repeater, so this uses the codeplug before expansion
            outfile.write_text(
                dzcb.output.radiofoundry.Codeplug_to_radiofoundry_yaml(
                    self._codeplug, template=template
                ),
                encoding="utf-8",
            )
            logger.info("Wrote RadioFoundry YAML to '%s'", outfile)

    def chirp(self):
        if not self.output_chirp:
            return
        outdir = append_dir_and_create(self.output_dir, "chirp")
        for stale in outdir.glob("*.csv"):
            stale.unlink()
        dzcb.chirp.Codeplug_to_chirp_csv(self._codeplug, outdir, self.output_chirp)

    def uvpro(self):
        if not self.output_uvpro:
            return
        outdir = append_dir_and_create(self.output_dir, "uvpro")
        # a group renamed or moved would otherwise stay beside its new file
        for stale in outdir.rglob("*.csv"):
            stale.unlink()
        dzcb.uvpro.Codeplug_to_uvpro_csv(
            self._codeplug,
            outdir,
            groups=dzcb.uvpro.groups_from_csv(self.output_uvpro),
            rename=self.uvpro_rename,
            last_channel=self.uvpro_last_channel,
            am_airband=self._read_rows(self.anytone_am_airband, "Frequency"),
        )

    def output(self):
        self.anytone()
        self.dmrconfig()
        self.farnsworth()
        self.gb3gf()
        self.radiofoundry()
        self.uvpro()
        self.chirp()

    def deinitialize(self):
        dzcb.log.deinit_logging()

    def generate(self, output_dir):
        self.initialize(output_dir=output_dir)
        self.source()
        self.codeplug()
        self.output()
        self.deinitialize()
