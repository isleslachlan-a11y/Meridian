"""
Meridian — AIRAH Location Design Conditions Database.

Merges three AIRAH design-conditions spreadsheets with a most-recent-wins
priority rule:

  data/design_conditions.xlsx              — prior to 1990  (pre-1990)
  data/design_conditions_1990_plus.xls     — 1990 and after (1990-onwards)
  data/design_conditions_2000_2021.xlsx    — 2000 to 2021   (2000-2021, authoritative)

For any given station (identified by Locn No.), the 2000-2021 file is used
if present; otherwise 1990+; otherwise pre-1990.

Solar irradiance data (W/m² by orientation) is NOT in any spreadsheet.
Capital-city values from AIRAH Technical Handbook are embedded here;
all other sites fall back to the nearest capital by state.

Public API:
    LOCATION_DB                 — dict keyed "Site Name (State)" (title-case)
    list_locations()            — flat list for st.selectbox
    get_design_conditions(key)  — dict with all values needed by the UI
    nearest_capital_solar(state)
    nearest_capital_name(state)
"""

from __future__ import annotations

import pathlib
import warnings as _warnings
from typing import Optional

import pandas as pd

from calculators.heat_load import (
    P_ATM_DEFAULT,
    enthalpy_moist_air,
    humidity_ratio_from_rh,
    humidity_ratio_from_wb,
    saturation_pressure,
)

# ── Capital-city solar gains (AIRAH Technical Handbook, W/m²) ─────────────────

CAPITAL_SOLAR_GAINS: dict[str, dict[str, float]] = {
    "Brisbane":  {"N": 270, "NE": 370, "E": 430, "SE": 380, "S": 120, "SW": 380, "W": 430, "NW": 370},
    "Sydney":    {"N": 280, "NE": 360, "E": 420, "SE": 375, "S": 110, "SW": 375, "W": 420, "NW": 360},
    "Melbourne": {"N": 260, "NE": 340, "E": 390, "SE": 350, "S": 100, "SW": 350, "W": 390, "NW": 340},
    "Adelaide":  {"N": 300, "NE": 375, "E": 430, "SE": 380, "S": 110, "SW": 380, "W": 430, "NW": 375},
    "Perth":     {"N": 310, "NE": 385, "E": 440, "SE": 390, "S": 115, "SW": 390, "W": 440, "NW": 385},
    "Darwin":    {"N": 340, "NE": 400, "E": 450, "SE": 400, "S": 140, "SW": 400, "W": 450, "NW": 400},
    "Hobart":    {"N": 240, "NE": 310, "E": 360, "SE": 325, "S":  90, "SW": 325, "W": 360, "NW": 310},
    "Canberra":  {"N": 265, "NE": 345, "E": 400, "SE": 360, "S": 105, "SW": 360, "W": 400, "NW": 345},
}

# State → default capital for fallback solar lookup
_STATE_CAPITAL: dict[str, str] = {
    "Australian Capital Territory": "Canberra",
    "New South Wales":              "Sydney",
    "Queensland":                   "Brisbane",
    "South Australia":              "Adelaide",
    "Western Australia":            "Perth",
    "Northern Territory":           "Darwin",
    "Tasmania":                     "Hobart",
    "Victoria":                     "Melbourne",
}

# The eight valid Australian state/territory names. Any non-numeric Locn No.
# that is NOT in this set terminates processing (handles "New Zealand",
# "Australian External Territories", etc.).
_AU_STATES: frozenset[str] = frozenset(_STATE_CAPITAL.keys())

# Site-name prefixes that identify capital-city stations.
_CAPITAL_PREFIXES: dict[str, str] = {
    "CANBERRA":  "Canberra",
    "SYDNEY":    "Sydney",
    "BRISBANE":  "Brisbane",
    "ADELAIDE":  "Adelaide",
    "PERTH":     "Perth",
    "DARWIN":    "Darwin",
    "HOBART":    "Hobart",
    "MELBOURNE": "Melbourne",
}

# ── Column-name normalisation ──────────────────────────────────────────────────
# The three spreadsheets use slightly different column names for identical fields.
# normalise_df() renames all variants to the canonical names below so the
# extraction code can be written once.

_COL_MAP: dict[str, str] = {
    # Locn No.
    "Locn   No.":                  "locn_no",
    # Site Name
    "Site Name":                   "site_name",
    # Years of record
    "Years  for Des. Cond.":       "years",
    # Comfort 3pm conditions
    "Comfort 3pm DB":              "comfort_db",
    "Comfort 3pm WB":              "comfort_wb",
    # Daily range — pre-1990 spells it "Range"; 1990+ / 2000+ spell it "Rnge"
    "Daily Range":                 "daily_range",
    "Daily Rnge":                  "daily_range",
    # Winter conditions — pre-1990 has separate columns; newer files merge into one header
    "Winter DB":                   "winter_db",
    "Winter RH":                   "winter_rh",
    "Winter             DB    RH": "winter_db",   # 1990+ and 2000-2021
    "Unnamed: 31":                 "winter_rh",   # 1990+ and 2000-2021 (RH sits in next col)
    # Latitude / Longitude — 1990+/2000+ have a leading space in "Long"
    "Lat":                         "lat",
    "Long":                        "lon",
    " Long":                       "lon",
}


def normalise_df(df: pd.DataFrame) -> pd.DataFrame:
    """Rename variant column names to canonical names.

    Only columns that exist in the DataFrame are renamed; no error is raised
    for missing columns.  This makes the function safe to apply to all three
    files without branching.
    """
    rename = {col: canonical for col, canonical in _COL_MAP.items() if col in df.columns}
    return df.rename(columns=rename)


# ── Solar helpers ─────────────────────────────────────────────────────────────

def nearest_capital_solar(state: str) -> dict[str, float]:
    """Return solar gains dict for the nearest capital in a given state."""
    capital = _STATE_CAPITAL.get(state, "Brisbane")
    return CAPITAL_SOLAR_GAINS[capital]


def nearest_capital_name(state: str) -> str:
    """Return the name of the nearest capital city for a given state."""
    return _STATE_CAPITAL.get(state, "Brisbane")


def _resolve_solar(site_name: str, state: str) -> tuple[dict[str, float], bool]:
    """Return (solar_gains, has_solar_data) for a site."""
    upper = site_name.strip().upper()
    for prefix, capital in _CAPITAL_PREFIXES.items():
        if upper.startswith(prefix):
            return CAPITAL_SOLAR_GAINS[capital], True
    return nearest_capital_solar(state), False


# ── Coordinate parsers ────────────────────────────────────────────────────────

def _parse_lat(val) -> Optional[float]:
    """Parse '27.5 S' to -27.5, '35.3 S' to -35.3."""
    if pd.isna(val):
        return None
    parts = str(val).strip().split()
    try:
        num = float(parts[0])
        if len(parts) > 1 and parts[1].upper() == "S":
            num = -num
        return num
    except (ValueError, IndexError):
        return None


def _parse_lon(val) -> Optional[float]:
    """Parse '153.0' or '153.0 E' to 153.0."""
    if pd.isna(val):
        return None
    parts = str(val).strip().split()
    try:
        return float(parts[0])
    except (ValueError, IndexError):
        return None


def _clean_locn(raw) -> Optional[str]:
    """Convert a locn_no cell to a clean integer string, e.g. '40913.0' → '40913'.

    Returns None if the value cannot be parsed as a number.
    """
    try:
        return str(int(float(raw)))
    except (ValueError, TypeError):
        return None


def _safe_float(val) -> Optional[float]:
    """Convert a cell value to float, handling European comma-decimal format.

    The 1990+ .xls file stores some numeric fields with a comma as the decimal
    separator (e.g. '11,0').  pandas reads these as strings rather than floats.
    """
    if pd.isna(val):
        return None
    try:
        return float(str(val).replace(",", "."))
    except (ValueError, TypeError):
        return None


# ── Row extraction ─────────────────────────────────────────────────────────────

def _parse_rows(df: pd.DataFrame) -> dict[str, dict]:
    """Extract site data rows from a normalised DataFrame.

    State header rows update the current state.  Any non-numeric Locn No. that
    is not a known AU state terminates processing (handles 'New Zealand',
    'Australian External Territories', etc.).

    Returns:
        dict keyed by locn_no (clean integer string) → raw site data dict.
    """
    result: dict[str, dict] = {}
    current_state = "Unknown"

    for _, row in df.iterrows():
        locn_raw = row.get("locn_no")

        # ── Non-numeric Locn No. → state header or stop signal ─────────────────
        locn_str = _clean_locn(locn_raw)
        if locn_str is None:
            if pd.notna(locn_raw):
                state_candidate = str(locn_raw).strip()
                if state_candidate in _AU_STATES:
                    current_state = state_candidate
                else:
                    # Non-AU entry (e.g. "New Zealand") — stop processing
                    break
            continue

        # ── Data row ──────────────────────────────────────────────────────────
        site_name = str(row.get("site_name", "")).strip()
        if not site_name or site_name.lower() == "nan":
            continue

        comfort_db = _safe_float(row.get("comfort_db"))
        comfort_wb = _safe_float(row.get("comfort_wb"))
        winter_db  = _safe_float(row.get("winter_db"))
        daily_rng  = _safe_float(row.get("daily_range"))

        if comfort_db is None or comfort_wb is None or winter_db is None:
            continue

        # winter_rh is stored as percentage (80.0) in the files; convert to fraction
        winter_rh_raw = _safe_float(row.get("winter_rh", 80.0))
        winter_rh_frac = (winter_rh_raw / 100.0) if (winter_rh_raw is not None and winter_rh_raw > 1.0) else (winter_rh_raw or 0.80)

        result[locn_str] = {
            "site_name":   site_name.title(),
            "state":       current_state,
            "locn_no":     locn_str,
            "lat":         _parse_lat(row.get("lat")),
            "lon":         _parse_lon(row.get("lon")),
            "daily_range": daily_rng,
            "summer_db":   comfort_db,
            "summer_wb":   comfort_wb,
            "winter_db":   winter_db,
            "winter_rh":   winter_rh_frac,
        }

    return result


# ── Three-file merge ───────────────────────────────────────────────────────────

def build_location_db(xlsx_path: str) -> dict[str, dict]:
    """Build the location database by merging all three AIRAH design-conditions files.

    The function signature is unchanged (xlsx_path points to the pre-1990 file).
    The other two files are resolved relative to the same data/ directory.

    Priority: 2000-2021 data > 1990-onwards data > pre-1990 data.
    """
    data_dir = pathlib.Path(xlsx_path).parent

    file_pre90 = data_dir / "design_conditions.xlsx"
    file_1990  = data_dir / "design_conditions_1990_plus.xls"
    file_2000  = data_dir / "design_conditions_2000_2021.xlsx"

    def _read(path: pathlib.Path, engine: Optional[str] = None) -> dict[str, dict]:
        if not path.exists():
            _warnings.warn(f"location_data: file not found, skipping: {path}")
            return {}
        try:
            df = pd.read_excel(str(path), sheet_name=0, header=0,
                               **({"engine": engine} if engine else {}))
            return _parse_rows(normalise_df(df))
        except Exception as exc:
            _warnings.warn(f"location_data: could not read {path.name} ({exc})")
            return {}

    rows_pre90 = _read(file_pre90)
    rows_1990  = _read(file_1990, engine="xlrd")
    rows_2000  = _read(file_2000)

    all_locns = set(rows_pre90) | set(rows_1990) | set(rows_2000)

    result: dict[str, dict] = {}

    for locn_no in all_locns:
        if locn_no in rows_2000:
            site_data     = rows_2000[locn_no]
            source_period = "2000-2021"
        elif locn_no in rows_1990:
            site_data     = rows_1990[locn_no]
            source_period = "1990-onwards"
        else:
            site_data     = rows_pre90[locn_no]
            source_period = "pre-1990"

        site_name = site_data["site_name"]
        state     = site_data["state"]

        solar_gains, has_solar = _resolve_solar(site_name, state)

        key = f"{site_name} ({state})"
        result[key] = {
            **site_data,
            "solar_gains":    solar_gains,
            "has_solar_data": has_solar,
            "source_period":  source_period,
        }

    return result


# ── Module-level database (populated once at import) ──────────────────────────

_DATA_FILE = pathlib.Path(__file__).parent.parent / "data" / "design_conditions.xlsx"

try:
    LOCATION_DB: dict[str, dict] = build_location_db(str(_DATA_FILE))
except Exception as _exc:
    _warnings.warn(f"location_data: could not build location database ({_exc})")
    LOCATION_DB = {}


# ── Public helpers ─────────────────────────────────────────────────────────────

def get_design_conditions(location_key: str) -> dict:
    """Return all design condition values needed to populate the UI panel.

    Computes humidity ratios and enthalpies from the raw DB/WB values.
    Returns summer_rh_pct for the DB+RH UI widgets and source_period for
    the data-provenance caption.
    """
    loc = LOCATION_DB[location_key]

    summer_db = loc["summer_db"]
    summer_wb = loc["summer_wb"]
    winter_db = loc["winter_db"]

    summer_omega = humidity_ratio_from_wb(summer_db, summer_wb)
    summer_h     = enthalpy_moist_air(summer_db, summer_omega)

    winter_omega = humidity_ratio_from_rh(winter_db, loc["winter_rh"])
    winter_h     = enthalpy_moist_air(winter_db, winter_omega)

    # Convert summer omega back to RH% for the DB+RH UI pair
    pws_db = saturation_pressure(summer_db)
    pw = summer_omega * P_ATM_DEFAULT / (0.62198 + summer_omega)
    summer_rh_pct = min(100.0, max(0.0, pw / pws_db * 100.0))

    return {
        "summer_db":             summer_db,
        "summer_wb":             summer_wb,
        "summer_rh_pct":         round(summer_rh_pct, 1),
        "summer_humidity_ratio": round(summer_omega, 5),
        "summer_enthalpy":       round(summer_h, 2),
        "winter_db":             winter_db,
        "winter_rh_pct":         loc["winter_rh"] * 100.0,
        "winter_humidity_ratio": round(winter_omega, 5),
        "winter_enthalpy":       round(winter_h, 2),
        "solar_gains":           loc["solar_gains"],
        "daily_range":           loc["daily_range"],
        "lat":                   loc["lat"],
        "lon":                   loc["lon"],
        "has_solar_data":        loc["has_solar_data"],
        "source_period":         loc.get("source_period", ""),
    }


def list_locations() -> list[str]:
    """Flat list for st.selectbox.

    State names are prefixed with '── ' and must be detected and skipped in
    the UI layer.  Cities within each state are sorted alphabetically.
    State order follows the spreadsheet (ACT → NSW → Qld → SA → WA → NT → Tas → Vic).
    """
    from collections import defaultdict

    state_order: list[str] = []
    by_state: dict[str, list[str]] = defaultdict(list)
    seen_states: set[str] = set()

    for key, loc in LOCATION_DB.items():
        st = loc["state"]
        if st not in seen_states:
            state_order.append(st)
            seen_states.add(st)
        by_state[st].append(key)

    result: list[str] = []
    for state in state_order:
        result.append(f"── {state}")
        result.extend(sorted(by_state[state]))

    return result
