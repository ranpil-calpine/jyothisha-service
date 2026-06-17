"""
Proportional antar-dasha corrections for PyJHora conditional dasha modules.

For dashas with unequal maha periods the correct sub-period formula is:
    child_duration = parent_duration × (child_planet_years / total_cycle_years)

PyJHora uses equal split (parent / n) in six modules, producing wrong antara
dates.  This file monkey-patches those modules so the fix survives .venv
rebuilds.  Call apply_patches() once at startup (done at the bottom of chart.py
imports).
"""
import importlib
import importlib.metadata

from jhora import const, utils
from jhora.panchanga import drik

# (importable module path, name of the module's immediate-children helper)
_MODULES_TO_PATCH = [ # (module_path, dasha_fn_name, children_fn_name, adhipathi_list_attr_name)
    ("jhora.horoscope.dhasa.graha.sataatbika",      "get_dhasa_bhukthi", "sataatbika_immediate_children", "dhasa_adhipathi_list"),
    ("jhora.horoscope.dhasa.graha.shodasottari",    "get_dhasa_bhukthi", "shodasottari_immediate_children", "dhasa_adhipathi_list"),
    ("jhora.horoscope.dhasa.graha.dwadasottari",    "get_dhasa_bhukthi", "dwadasottari_immediate_children", "dhasa_adhipathi_list"),
    ("jhora.horoscope.dhasa.graha.panchottari",     "get_dhasa_bhukthi", "panchottari_immediate_children", "dhasa_adhipathi_list"),
    ("jhora.horoscope.dhasa.graha.shastihayani",    "get_dhasa_bhukthi", "shastihayani_immediate_children", "dhasa_adhipathi_list"),
    ("jhora.horoscope.dhasa.graha.shattrimsa_sama", "get_dhasa_bhukthi", "shattrimsa_sama_immediate_children", "dhasa_adhipathi_list"),
]


def _call_antardhasa(mod, lord, antardhasa_option):
    """Call mod._antardhasa tolerating modules that don't accept antardhasa_option."""
    try:
        return list(mod._antardhasa(lord, antardhasa_option))
    except TypeError:
        return list(mod._antardhasa(lord))


def _make_proportional_get_dhasa_bhukthi(mod, adhipathi_list_name, dasha_fn_name):
    """
    Returns a replacement get_dhasa_bhukthi whose antara durations are proportional
    to each planet's share of the total dasha cycle.
    """
    dhasa_adhipathi_list = getattr(mod, adhipathi_list_name)
    if hasattr(dhasa_adhipathi_list, "values"): 
        total_years = sum(dhasa_adhipathi_list.values())
    else:
        total_years = sum(dhasa_adhipathi_list)
    _orig = getattr(mod, dasha_fn_name)

    def _proportional(dob, tob, place, *,
                      dhasa_level_index=const.MAHA_DHASA_DEPTH.ANTARA,
                      round_duration=True,
                      **kwargs):

        def _get_maha_rows(level, round_dur):
            try:
                # Standard PyJHora signature used by most graha dashas
                return _orig(dob, tob, place,
                             dhasa_level_index=level,
                             round_duration=round_dur,
                             **kwargs)
            except TypeError:
                # Signature fallback for ashtottari and other jd-based modules
                y, m, d = dob.year, dob.month, dob.day
                fh, _, _ = tob
                jd = utils.julian_day_number(drik.Date(int(y), int(m), int(d)), (fh, 0, 0))
                pkgs = kwargs.copy()
                pkgs.pop("round_duration", None)
                return _orig(jd, place, dhasa_level_index=level, **pkgs)

        # Maha-only requests are always correct — delegate directly.
        if int(dhasa_level_index) == int(const.MAHA_DHASA_DEPTH.MAHA_DHASA_ONLY):
            return _get_maha_rows(dhasa_level_index, round_duration)

        # Get maha rows (always correct).
        maha_rows = _get_maha_rows(const.MAHA_DHASA_DEPTH.MAHA_DHASA_ONLY, False)

        antardhasa_option = kwargs.get("antardhasa_option", 1)
        depth = int(dhasa_level_index)
        result = []

        for (maha_lord,), maha_start_tuple, maha_dur_years in maha_rows:
            antara_lords = _call_antardhasa(mod, maha_lord, antardhasa_option)
            y, m, d, fh = maha_start_tuple
            cursor_jd = utils.julian_day_number(drik.Date(int(y), int(m), int(d)), (fh, 0, 0))

            for antar_lord in antara_lords:
                child_dur = maha_dur_years * dhasa_adhipathi_list[antar_lord] / total_years
                start_tuple = utils.jd_to_gregorian(cursor_jd)
                durn = round(child_dur, depth) if round_duration else child_dur
                result.append(((maha_lord, antar_lord), start_tuple, durn))
                cursor_jd += child_dur * const.sidereal_year

        return result

    return _proportional


def _make_proportional_immediate_children(mod, adhipathi_list_name):
    """
    Returns a proportional replacement for *_immediate_children used by
    get_running_dhasa_for_given_date inside each module.
    """
    dhasa_adhipathi_list = getattr(mod, adhipathi_list_name)
    if hasattr(dhasa_adhipathi_list, "values"):
        total_years = sum(dhasa_adhipathi_list.values())
    else:
        total_years = sum(dhasa_adhipathi_list)
    YEAR_DAYS = const.sidereal_year

    def _proportional(parent_lords, parent_start,
                      parent_duration=None, parent_end=None,
                      *, jd_at_dob=None, place=None,
                      antardhasa_option=1, **kwargs):
        if isinstance(parent_lords, int):
            path = (parent_lords,)
        elif isinstance(parent_lords, (list, tuple)) and parent_lords:
            path = tuple(parent_lords)
        else:
            raise ValueError("parent_lords must be int or non-empty tuple/list of ints")
        parent_lord = path[-1]

        def _tuple_to_jd(t):
            y, m, d, fh = t
            return utils.julian_day_number(drik.Date(int(y), int(m), int(d)), (fh, 0, 0))

        def _jd_to_tuple(jd_val):
            return utils.jd_to_gregorian(jd_val)

        start_jd = _tuple_to_jd(parent_start)
        if (parent_duration is None) == (parent_end is None):
            raise ValueError("Provide exactly one of parent_duration or parent_end.")

        if parent_end is None:
            parent_years = float(parent_duration)
            end_jd = start_jd + parent_years * YEAR_DAYS
        else:
            end_jd = _tuple_to_jd(parent_end)
            parent_years = (end_jd - start_jd) / YEAR_DAYS

        if end_jd <= start_jd:
            return []

        child_lords = _call_antardhasa(mod, parent_lord, antardhasa_option)
        if not child_lords:
            return []

        n = len(child_lords)
        children = []
        cursor = start_jd
        for i, cl in enumerate(child_lords):
            child_years = parent_years * dhasa_adhipathi_list[cl] / total_years
            child_end = end_jd if i == n - 1 else cursor + child_years * YEAR_DAYS
            children.append([path + (cl,), _jd_to_tuple(cursor), _jd_to_tuple(child_end)])
            cursor = child_end
            if cursor >= end_jd:
                break

        if children:
            children[-1][2] = _jd_to_tuple(end_jd)
        return children

    return _proportional


_VERIFIED_PYJHORA_MINOR = "4.8"  # major.minor — patch bumps within this are safe


def apply_patches():
    """Monkey-patch all affected PyJHora modules with proportional sub-period logic."""
    installed = importlib.metadata.version("PyJHora")
    installed_minor = ".".join(installed.split(".")[:2])
    if installed_minor != _VERIFIED_PYJHORA_MINOR:
        raise RuntimeError(
            f"dasha_patches.py was verified against PyJHora {_VERIFIED_PYJHORA_MINOR}.x "
            f"but {installed} is installed. Re-verify that the equal-split bug still exists "
            f"in the new version and update _VERIFIED_PYJHORA_MINOR once confirmed."
        )
    for module_path, dasha_fn_name, children_fn_name, adhipathi_list_name in _MODULES_TO_PATCH:
        mod = importlib.import_module(module_path)
        mod.get_dhasa_bhukthi = _make_proportional_get_dhasa_bhukthi(mod, adhipathi_list_name, dasha_fn_name)
        setattr(mod, children_fn_name, _make_proportional_immediate_children(mod, adhipathi_list_name))

        # Ensure standard running dasha entry point name exists for unpatched-style modules
        if not hasattr(mod, "get_running_dhasa_for_given_date"):
            mod_name_part = module_path.split('.')[-1]
            specific_running_fn = f"get_{mod_name_part}_running_dhasa_for_given_date"
            if hasattr(mod, specific_running_fn):
                mod.get_running_dhasa_for_given_date = getattr(mod, specific_running_fn)
