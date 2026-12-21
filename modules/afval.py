import re
import time
import pandas as pd
import requests
import streamlit as st

CAT_1 = "Categorie 1: Anorganische zuren"
CAT_2 = "Categorie 2: Alkalische anorganische stoffen"
CAT_3 = "Categorie 3: Halogeenvrije organische stoffen (vlampunt < 60 °C)"
CAT_3A = "Categorie 3A: Halogeenvrije organische stoffen (vlampunt > 60 °C)"
CAT_4 = "Categorie 4: Halogeen bevattende organische stoffen"
CAT_5 = "Categorie 5: Bijzondere afvalstoffen"
CAT_6 = "Categorie 6: Buitengewone risico's"
CAT_7 = "Categorie 7: Onbekend"

AFVAL_CATEGORIEEN = [
    CAT_1,
    CAT_2,
    CAT_3,
    CAT_3A,
    CAT_4,
    CAT_5,
    CAT_6,
    CAT_7,
]

CAS_REGEX = re.compile(r"^\d{2,7}-\d{2}-\d$")
PUBCHEM_TIMEOUT = 8
PUBCHEM_RETRY_STATUS = {429, 500, 502, 503, 504}

ONTVLAMBAAR_HZINNEN = {"H224", "H225", "H226", "H228"}

CAT6_HZINNEN = {
    "H200", "H201", "H202", "H203", "H204", "H205",
    "H240", "H241", "H242",
    "H250", "H251", "H252",
    "H260", "H261",
    "H270", "H271", "H272",
    "H280", "H281",
    "H350",
}

CAT6_TERMEN = (
    "pikrinezuur",
    "picric",
    "azide",
    "trinitro",
    "perchloraat",
    "perchlorate",
    "peroxide",
)

ZWARE_METALEN = {
    "Hg", "Pb", "Cd", "Cr", "As", "Ag", "Cu", "Ni", "Co", "Zn",
    "Ba", "U", "Fe", "Mn", "Mo", "V", "La", "Sb", "Au", "Ir",
    "Lr", "Sn", "Ru", "Pt", "Os", "Ce", "Tb", "Bi", "W", "Se",
}

HALOGENEN = {"F", "Cl", "Br", "I"}

ANORGANISCHE_ZUREN_FORMULES = {
    "FH", "ClH", "BrH", "Cl3OP", "HKO4S", "F2H5N", "H3O4P", "HO3P",
}

BORAAT_METALEN = {"Na", "K", "Ca", "Mg", "Li"}
FOSFAAT_ELEMENTEN = {"P", "O", "H", "Na", "K", "Ca", "Mg", "N"}
FOSFAAT_KATIONEN = {"Na", "K", "Ca", "Mg", "N"}

ORGANISCHE_STAMMEN_CYANIDE = (
    "meth", "eth", "prop", "but", "benz", "fen", "phen",
    "vinyl", "allyl", "glyc", "fluorescein", "guanid",
)

ORGANISCHE_STAMMEN_FLUORIDE = (
    "meth", "eth", "prop", "but", "benz", "fen", "phen",
    "vinyl", "allyl", "glyc", "pvdf", "poly", "acyl", "sulfonyl",
)

ORGANISCHE_STAMMEN_BASEN = (
    "meth", "eth", "prop", "but", "benz", "fen", "phen",
    "vinyl", "allyl", "glyc",
)

HYPOCHLORIET_TERMEN = ("hypochloriet", "hypochlorite", "chloorbleek")

CAT5_TERMEN = (
    "kwik", "mercury", "batterij", "accu",
    "spuitbus", "aerosol", "tl-lamp", "zware metaal",
)

CAT1_ZUUR_TERMEN = (
    "zuur", "acid", "hcl", "hno3", "h2so4", "h3po4",
    "zoutzuur", "salpeterzuur", "zwavelzuur", "fosforzuur",
    "hydrogeenchloride", "hydrogeenfluoride", "hydrogeenbromide",
    "fosfortrichloride-oxide", "fosfortrichlorideoxide",
    "kaliumhydrogeensulfaat", "ammoniumhydrogeendifluoride",
)

CAT1_ZUUR_UITSLUITINGEN = ("organisch", "acetic", "citric", "zuurstof")

CAT2_BASEN_TERMEN = (
    "hydroxide", "sodium hydroxide", "kaliumhydroxide",
    "ammoniak", "ammonia", "natriumhydroxide", "koh", "naoh",
    "carbonaat", "carbonate", "tetraboraat", "tetraborate",
    "metasilicaat", "metasilicate",
)

CAT4_HALOGEEN_TERMEN = (
    "chloro", "bromo", "fluoro", "iodo", "chloor", "broom", "jood",
    "dichloormethaan", "dichloromethane", "chloroform", "trichloorethyleen",
)

CAT3_ORGANISCH_TERMEN = (
    "ethanol", "methanol", "acetone", "aceton", "isopropanol", "butanol",
    "ethylde", "hexane", "heptaan", "tolueen", "xyleen", "dmso",
    "acetonitrile", "ethylacetate",
)

_TEMP_RANGE_RE = re.compile(
    r"(?P<lt><\s*)?"
    r"(?P<v1>-?\d+(?:\.\d+)?)\s*(?:-|to)\s*(?P<v2>-?\d+(?:\.\d+)?)\s*"
    r"(?:°\s*(?P<u1>[CF])|deg\.?\s*(?P<u2>[CF])|degrees?\s*(?P<u3>[CF])\b|(?P<u4>[℃℉]))",
    re.IGNORECASE,
)

_TEMP_SINGLE_RE = re.compile(
    r"(?P<lt><\s*)?"
    r"(?<![A-Za-z0-9])(?P<v>-?\d+(?:\.\d+)?)\s*"
    r"(?:°\s*(?P<u1>[CF])|deg\.?\s*(?P<u2>[CF])|degrees?\s*(?P<u3>[CF])\b|(?P<u4>[℃℉]))",
    re.IGNORECASE,
)


def _schoon_tekst(waarde) -> str:
    if waarde is None or pd.isna(waarde):
        return ""
    return str(waarde).strip()


def schoon_cas_nummer(cas_nummer) -> str:
    return _schoon_tekst(cas_nummer)


def is_geldig_cas(cas_nummer) -> bool:
    cas_clean = schoon_cas_nummer(cas_nummer)
    return bool(CAS_REGEX.match(cas_clean)) and cas_clean != "00-00-0"


def extraheer_h_codes(h_zinnen) -> set[str]:
    tekst = _schoon_tekst(h_zinnen).upper()
    if not tekst:
        return set()
    return set(re.findall(r"H\d{3}", tekst))


def _pubchem_get_json(url: str):
    for poging in range(2):
        try:
            response = requests.get(url, timeout=PUBCHEM_TIMEOUT)
            if response.status_code == 200:
                return response.json()
            if response.status_code in PUBCHEM_RETRY_STATUS and poging == 0:
                time.sleep(0.5)
                continue
            return None
        except requests.RequestException:
            if poging == 0:
                time.sleep(0.5)
                continue
            return None
        except ValueError:
            return None
    return None


@st.cache_data(ttl=86400)
def haal_pubchem_formule(cas_clean: str) -> str | None:
    if not is_geldig_cas(cas_clean):
        return None
    url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{cas_clean}/property/MolecularFormula/JSON"
    data = _pubchem_get_json(url)
    if not data:
        return None
    try:
        props = data["PropertyTable"]["Properties"]
        if props and "MolecularFormula" in props[0]:
            return str(props[0]["MolecularFormula"]).strip()
    except (KeyError, IndexError, TypeError):
        return None
    return None


@st.cache_data(ttl=86400)
def haal_pubchem_cid(cas_clean: str) -> int | None:
    if not is_geldig_cas(cas_clean):
        return None
    url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{cas_clean}/cids/JSON"
    data = _pubchem_get_json(url)
    if not data:
        return None
    try:
        cids = data["IdentifierList"]["CID"]
        if cids:
            return int(cids[0])
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return None


@st.cache_data(ttl=86400)
def haal_pubchem_flash_point_json(cid: int):
    if not cid:
        return None
    url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug_view/data/compound/{cid}/JSON?heading=Flash+Point"
    return _pubchem_get_json(url)


def _naar_celsius(waarde: float, eenheid: str) -> float:
    eenheid_norm = eenheid.upper()
    if eenheid_norm in ("F", "℉"):
        return (waarde - 32.0) * 5.0 / 9.0
    return waarde


def _parse_temperaturen_uit_tekst(tekst: str) -> tuple[list[float], bool]:
    """
    Extraheert alle temperatuurwaarden in °C uit een Flash Point tekststring.
    Geeft (waarden_in_c, heeft_onzekere_bovengrens) terug.
    """
    if not tekst:
        return [], False

    genormaliseerd = tekst.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
    waarden: list[float] = []
    onzekere_bovengrens = False

    def _vervang_bereik(match: re.Match) -> str:
        nonlocal onzekere_bovengrens
        eenheid = match.group("u1") or match.group("u2") or match.group("u3") or match.group("u4")
        v1 = _naar_celsius(float(match.group("v1")), eenheid)
        v2 = _naar_celsius(float(match.group("v2")), eenheid)
        if match.group("lt"):
            onzekere_bovengrens = True
        for v in (v1, v2):
            if -273.15 <= v <= 2000.0:
                waarden.append(v)
        return " "

    resterend = _TEMP_RANGE_RE.sub(_vervang_bereik, genormaliseerd)

    for match in _TEMP_SINGLE_RE.finditer(resterend):
        eenheid = match.group("u1") or match.group("u2") or match.group("u3") or match.group("u4")
        v = _naar_celsius(float(match.group("v")), eenheid)
        if match.group("lt"):
            onzekere_bovengrens = True
        if -273.15 <= v <= 2000.0:
            waarden.append(v)

    return waarden, onzekere_bovengrens


def _parse_vlampunt_uit_pug_view(pug_view_json) -> float | None:
    """
    Doorzoekt een PubChem PUG-View Flash Point JSON-structuur en geeft het laagste
    betrouwbare vlampunt in °C terug, of None als er geen betrouwbare waarde is.
    """
    if not isinstance(pug_view_json, dict):
        return None

    alle_waarden: list[float] = []
    heeft_onzekere_bovengrens = False

    def _doorzoek(node):
        nonlocal heeft_onzekere_bovengrens
        if isinstance(node, dict):
            if "StringWithMarkup" in node and isinstance(node["StringWithMarkup"], list):
                for item in node["StringWithMarkup"]:
                    if isinstance(item, dict) and isinstance(item.get("String"), str):
                        gevonden, onzeker = _parse_temperaturen_uit_tekst(item["String"])
                        alle_waarden.extend(gevonden)
                        if onzeker:
                            heeft_onzekere_bovengrens = True
            if "Number" in node and "Unit" in node:
                unit = str(node.get("Unit", "")).strip()
                unit_match = re.search(r"(°\s*[CF]|deg\.?\s*[CF]|[℃℉]|\b[CF]\b)", unit, re.IGNORECASE)
                if unit_match:
                    eenheid = "F" if ("F" in unit.upper() or "℉" in unit) else "C"
                    nummers = node["Number"] if isinstance(node["Number"], list) else [node["Number"]]
                    for num in nummers:
                        try:
                            v = _naar_celsius(float(num), eenheid)
                            if -273.15 <= v <= 2000.0:
                                alle_waarden.append(v)
                        except (TypeError, ValueError):
                            pass
            for val in node.values():
                _doorzoek(val)
        elif isinstance(node, list):
            for item in node:
                _doorzoek(item)

    _doorzoek(pug_view_json)

    if not alle_waarden:
        return None

    laagste = min(alle_waarden)
    if heeft_onzekere_bovengrens and laagste > 60.0:
        return None
    return laagste


def bepaal_cat3_of_3a(cas_nummer, h_codes, vlampunt_c: float | None = None) -> str:
    """
    Bepaalt of een Categorie 3-stof valt onder:
    - Categorie 3 (vlampunt < 60 °C)
    - Categorie 3A (vlampunt > 60 °C)
    """
    if isinstance(h_codes, str):
        codes = extraheer_h_codes(h_codes)
    elif h_codes is None:
        codes = set()
    else:
        codes = {str(c).upper() for c in h_codes if c}

    # Stap A: ontvlambaarheidscodes aanwezig -> Categorie 3
    if codes & ONTVLAMBAAR_HZINNEN:
        return CAT_3

    # Stap A2: expliciet vlampunt uit SDS beschikbaar
    if vlampunt_c is not None:
        return CAT_3A if float(vlampunt_c) > 60.0 else CAT_3

    # Stap B: wel H-zinnen bekend, maar geen ontvlambaarheidscode -> Categorie 3A
    if codes:
        return CAT_3A

    # Stap C: vangnet bij lege H-zinnen via PubChem PUG-View Flash Point
    cas_clean = schoon_cas_nummer(cas_nummer)
    if not is_geldig_cas(cas_clean):
        return CAT_3

    cid = haal_pubchem_cid(cas_clean)
    if not cid:
        return CAT_3

    flash_point_json = haal_pubchem_flash_point_json(cid)
    if not flash_point_json:
        return CAT_3

    vlampunt_c = _parse_vlampunt_uit_pug_view(flash_point_json)
    if vlampunt_c is not None and vlampunt_c > 60.0:
        return CAT_3A

    return CAT_3


def _is_anorganisch_fosfaatzout_elementen(elementen: set[str]) -> bool:
    return (
        "C" not in elementen
        and "P" in elementen
        and elementen <= FOSFAAT_ELEMENTEN
        and bool(elementen & FOSFAAT_KATIONEN)
    )


def is_anorganisch_fosfaatzout(cas_nummer) -> bool:
    """Geeft True terug als het CAS-nummer overeenkomt met een anorganisch fosfaatzout."""
    cas_clean = schoon_cas_nummer(cas_nummer)
    if not is_geldig_cas(cas_clean):
        return False
    formule = haal_pubchem_formule(cas_clean)
    if not formule:
        return False
    elementen = set(re.findall(r"[A-Z][a-z]?", formule))
    return _is_anorganisch_fosfaatzout_elementen(elementen)


@st.cache_data(ttl=86400)
def bepaal_afvalcategorie(stofnaam, h_zinnen, cas_nummer, vlampunt_c: float | None = None) -> str:
    naam = _schoon_tekst(stofnaam).lower()
    h_codes = extraheer_h_codes(h_zinnen)
    cas_clean = schoon_cas_nummer(cas_nummer)

    # Prioriteit 1 — Categorie 6 (Buitengewone risico's)
    if (h_codes & CAT6_HZINNEN) or any(term in naam for term in CAT6_TERMEN):
        return CAT_6

    # Prioriteit 1b — Categorie 2 (Anorganische cyaniden, thiocyanaten & hexacyanoferraten)
    if "isothiocyanaat" not in naam and "isothiocyanate" not in naam:
        if any(term in naam for term in ("hexacyaan", "hexacyano", "cyanogen")):
            return CAT_2
        if (
            any(term in naam for term in ("cyanide", "thiocyanaat", "thiocyanate"))
            and not any(stam in naam for stam in ORGANISCHE_STAMMEN_CYANIDE)
        ):
            return CAT_2

    # Prioriteit 2 — PubChem-molecuulformule
    if is_geldig_cas(cas_clean):
        formule = haal_pubchem_formule(cas_clean)
        if formule:
            elementen = set(re.findall(r"[A-Z][a-z]?", formule))

            # 2a. Categorie 5 (Zware metalen & aluminiumzouten)
            if (elementen & ZWARE_METALEN) or ("Al" in elementen and "Si" not in elementen):
                return CAT_5

            # 2b. Categorie 4 en Categorie 3/3A (Organische stoffen)
            if "C" in elementen:
                if elementen & HALOGENEN:
                    return CAT_4
                if "H" in elementen:
                    return bepaal_cat3_of_3a(cas_clean, h_codes, vlampunt_c=vlampunt_c)

            # 2c. Specifieke anorganische groepen zonder C
            if "C" not in elementen:
                if formule in ANORGANISCHE_ZUREN_FORMULES or "F" in elementen:
                    return CAT_1

                if any(term in naam for term in HYPOCHLORIET_TERMEN):
                    return CAT_2

                if "B" in elementen and "O" in elementen and (elementen & BORAAT_METALEN):
                    return CAT_2

                if "H314" in h_codes:
                    is_trifosfaat = "P" in elementen and any(
                        term in naam for term in ("trisodium", "tripotassium", "trinatrium", "trikalium")
                    )
                    is_metasilicaat = "Si" in elementen and "metasilica" in naam
                    is_sulfide = "S" in elementen and "sulfide" in naam and "disulfiet" not in naam
                    if is_trifosfaat or is_metasilicaat or is_sulfide:
                        return CAT_2

                if _is_anorganisch_fosfaatzout_elementen(elementen):
                    return CAT_7

    # Prioriteit 3 — Tekst-fallback
    if any(term in naam for term in CAT5_TERMEN):
        return CAT_5

    if any(term in naam for term in HYPOCHLORIET_TERMEN):
        return CAT_2

    if any(term in naam for term in CAT1_ZUUR_TERMEN) and not any(
        uitsl in naam for uitsl in CAT1_ZUUR_UITSLUITINGEN
    ):
        return CAT_1

    if "fluoride" in naam and not any(stam in naam for stam in ORGANISCHE_STAMMEN_FLUORIDE):
        return CAT_1

    if any(term in naam for term in CAT2_BASEN_TERMEN) and not any(
        stam in naam for stam in ORGANISCHE_STAMMEN_BASEN
    ):
        return CAT_2

    if any(term in naam for term in CAT4_HALOGEEN_TERMEN):
        return CAT_4

    if any(term in naam for term in CAT3_ORGANISCH_TERMEN) or (h_codes & ONTVLAMBAAR_HZINNEN):
        return bepaal_cat3_of_3a(cas_clean, h_codes, vlampunt_c=vlampunt_c)

    return CAT_7


_MENGSEL_AFVAL_PRIORITEIT: dict[str, int] = {
    CAT_6: 60,
    CAT_5: 50,
    CAT_4: 40,
    CAT_3: 30,
    CAT_3A: 20,
    CAT_1: 10,
    CAT_2: 10,
    CAT_7: 0,
}


def _h_zinnen_naar_tekst(h_zinnen) -> str:
    if h_zinnen is None:
        return ""
    if isinstance(h_zinnen, (list, tuple, set)):
        return ", ".join(str(item).strip() for item in h_zinnen if item is not None and not pd.isna(item))
    if pd.isna(h_zinnen):
        return ""
    return str(h_zinnen).strip()


def bepaal_mengsel_afvalcategorie(
    mengselnaam,
    mengsel_h_zinnen,
    componenten_lijst,
    vlampunt_c: float | None = None,
) -> tuple[str, str]:
    """
    Bepaalt de afvalcategorie van een als geheel opgenomen mengsel volgens de
    UU-strengste-componentregel, inclusief 2%-halogeengrens en vlampuntcontrole.
    """
    mengsel_h_str = _h_zinnen_naar_tekst(mengsel_h_zinnen)
    mengsel_naam_str = _schoon_tekst(mengselnaam)

    # 1) Toets eerst het mengsel zelf (Rubriek 2 / naam) — Categorie 6 wint direct
    mengsel_eigen_cat = bepaal_afvalcategorie(mengsel_naam_str, mengsel_h_str, "", vlampunt_c=vlampunt_c)
    if mengsel_eigen_cat == CAT_6:
        return CAT_6, "Bepaald door mengselgevaren (Rubriek 2 / productnaam)"

    # 2) Bepaal per relevante component de afvalcategorie via bestaande logica
    component_resultaten: list[dict] = []
    alle_comp_h_codes: set[str] = extraheer_h_codes(mengsel_h_str)

    for comp in componenten_lijst or []:
        if isinstance(comp, dict):
            comp_naam = _schoon_tekst(comp.get("naam"))
            comp_cas = schoon_cas_nummer(comp.get("cas_nummer"))
            comp_h_raw = comp.get("h_zinnen")
            comp_pct_raw = comp.get("concentratie_max_pct", comp.get("concentratie_pct"))
            comp_is_cmr_flag = bool(comp.get("is_cmr", False))
            comp_zzs_raw = comp.get("is_zzs", False)
        else:
            comp_naam = _schoon_tekst(getattr(comp, "naam", ""))
            comp_cas = schoon_cas_nummer(getattr(comp, "cas_nummer", ""))
            comp_h_raw = getattr(comp, "h_zinnen", None)
            comp_pct_raw = getattr(comp, "concentratie_max_pct", getattr(comp, "concentratie_pct", None))
            comp_is_cmr_flag = bool(getattr(comp, "is_cmr", False))
            comp_zzs_raw = getattr(comp, "is_zzs", False)

        comp_h_str = _h_zinnen_naar_tekst(comp_h_raw)
        comp_h_codes = extraheer_h_codes(comp_h_str)

        comp_pct: float | None = None
        if comp_pct_raw is not None and not (not isinstance(comp_pct_raw, (int, float)) and pd.isna(comp_pct_raw)):
            try:
                if not pd.isna(comp_pct_raw):
                    comp_pct = float(comp_pct_raw)
            except (TypeError, ValueError):
                comp_pct = None

        if not comp_naam and not is_geldig_cas(comp_cas) and not comp_h_codes:
            continue

        cat = bepaal_afvalcategorie(comp_naam, comp_h_str, comp_cas)

        # Sporenzouten < 1.0% negeren, behalve Cat. 6, Cat. 5 (zware metalen) of CMR/ZZS >= 0.1%
        if comp_pct is not None and comp_pct < 1.0:
            heeft_cmr_h = any(
                c.startswith(("H340", "H341", "H350", "H351", "H360", "H361", "H362"))
                for c in comp_h_codes
            )
            if isinstance(comp_zzs_raw, bool):
                comp_is_zzs = comp_zzs_raw
            else:
                zzs_str = str(comp_zzs_raw or "").strip().lower()
                comp_is_zzs = "aangevinkt" in zzs_str or zzs_str in {"true", "1", "ja", "yes"}
            is_uitzondering = (
                cat in (CAT_6, CAT_5)
                or ((comp_is_cmr_flag or heeft_cmr_h or comp_is_zzs) and comp_pct >= 0.1)
            )
            if not is_uitzondering:
                continue

        alle_comp_h_codes |= comp_h_codes
        label = f"{comp_naam} ({comp_cas})" if (comp_naam and is_geldig_cas(comp_cas)) else (comp_naam or comp_cas)
        component_resultaten.append(
            {
                "label": label,
                "cas": comp_cas,
                "h_codes": comp_h_codes,
                "pct": comp_pct,
                "cat": cat,
            }
        )

    # 3) 2%-halogeengrens op Categorie 4-componenten
    cat4_items = [item for item in component_resultaten if item["cat"] == CAT_4]
    halogeen_onder_grens_note = ""
    if cat4_items:
        alle_pct_bekend = all(item["pct"] is not None for item in cat4_items)
        totaal_cat4_pct = sum(float(item["pct"]) for item in cat4_items) if alle_pct_bekend else None
        if alle_pct_bekend and totaal_cat4_pct is not None and totaal_cat4_pct < 2.0:
            for item in cat4_items:
                item["cat"] = bepaal_cat3_of_3a(item["cas"], item["h_codes"], vlampunt_c=vlampunt_c)
            halogeen_onder_grens_note = (
                f"halogeencomponenten totaal {totaal_cat4_pct:g}% (< 2%-halogeengrens)"
            )

    # 4) Strengste-component-prioriteit
    herkende = [item for item in component_resultaten if item["cat"] != CAT_7]
    if not herkende:
        if mengsel_eigen_cat != CAT_7:
            return mengsel_eigen_cat, "Bepaald door algemene mengseleigenschappen (Rubriek 2/9)"
        return CAT_7, "Geen componenten herkend met een eenduidige afvalcategorie"

    max_prio = max(_MENGSEL_AFVAL_PRIORITEIT.get(item["cat"], 0) for item in herkende)

    # Zowel Cat 1 als Cat 2 zonder zwaardere categorie -> veilig terugvallen op Cat 7
    aanwezige_cats = {item["cat"] for item in herkende}
    if max_prio == 10 and CAT_1 in aanwezige_cats and CAT_2 in aanwezige_cats:
        return (
            CAT_7,
            "Mengsel bevat zowel anorganische zuren (Cat 1) als alkalische componenten (Cat 2) zonder zwaardere categorie",
        )

    leidend = next(item for item in herkende if _MENGSEL_AFVAL_PRIORITEIT.get(item["cat"], 0) == max_prio)
    gekozen_cat = leidend["cat"]

    # 5) Extra vlampuntcheck bij Categorie 3 / 3A
    if gekozen_cat in (CAT_3, CAT_3A) and vlampunt_c is not None:
        try:
            if not pd.isna(vlampunt_c):
                vp = float(vlampunt_c)
                if vp <= 60.0:
                    gekozen_cat = CAT_3
                elif not (alle_comp_h_codes & ONTVLAMBAAR_HZINNEN):
                    gekozen_cat = CAT_3A
        except (TypeError, ValueError):
            pass

    reden = f"Bepaald door strengste component: {leidend['label']}"
    if halogeen_onder_grens_note:
        reden = f"{reden} ({halogeen_onder_grens_note})"
    return gekozen_cat, reden
