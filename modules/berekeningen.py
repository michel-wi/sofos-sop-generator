import re
import pandas as pd


CMR_BASIS_CODES: tuple[str, ...] = (
    "H340",
    "H341",
    "H350",
    "H351",
    "H360",
    "H361",
    "H362",
)
CMR_CODE_REGEX = re.compile(
    r"\b(?:" + "|".join(CMR_BASIS_CODES) + r")(?:[A-Za-z]+)?\b",
    re.IGNORECASE,
)


def extraheer_cmr_codes(h_zinnen) -> list[str]:
    """Extraheert unieke CMR H-codes (incl. subvarianten zoals H350i, H360FD) uit tekst of lijsten."""
    if h_zinnen is None:
        return []
    if isinstance(h_zinnen, (list, tuple, set)):
        tekst = " ".join(str(item) for item in h_zinnen if item is not None and not pd.isna(item))
    else:
        if pd.isna(h_zinnen):
            return []
        tekst = str(h_zinnen)

    gevonden: list[str] = []
    gezien: set[str] = set()
    for match in CMR_CODE_REGEX.findall(tekst):
        genormaliseerd = "H" + match[1:].strip()
        sleutel = genormaliseerd.upper()
        if sleutel not in gezien:
            gezien.add(sleutel)
            gevonden.append(genormaliseerd)
    return gevonden


def bereken_blootstellingsscore(
    dampspanning, is_vast, hoeveelheid, locatie, ventilatie, duur, frequentie, concentratie: float = 100.0
):
    if is_vast:
        Ei = 0.01
    else:
        Ei = min(1.0, max(0.0, (float(dampspanning) * (float(concentratie) / 100.0)) / 300.0))

    score_em = Ei * hoeveelheid * locatie * ventilatie * duur * frequentie

    if score_em <= 0.00002:
        klasse = 1
    elif score_em <= 0.002:
        klasse = 2
    elif score_em <= 0.2:
        klasse = 3
    else:
        klasse = 4
    return Ei, score_em, klasse


def bereken_coshh_klasse(h_zinnen_tekst):
    if not h_zinnen_tekst or pd.isna(h_zinnen_tekst):
        return "A"
    h_zinnen = str(h_zinnen_tekst).upper()
    h_lijst = re.findall(r'H\d{3}[A-Z]*', h_zinnen)
    hoogste_klasse = "A"

    klasse_E = ["H340", "H350", "H350I", "H330"]
    klasse_D = ["H314", "H318", "H334", "H341", "H351", "H360", "H372"]
    klasse_C = ["H311", "H314", "H315", "H319", "H320", "H331", "H335", "H361", "H362", "H370", "H373"]
    klasse_B = [
        "H200", "H220", "H221", "H222", "H223", "H224", "H225", "H226", "H228",
        "H300", "H301", "H302", "H303", "H304", "H305", "H310", "H311", "H312",
        "H313", "H315", "H316", "H317", "H319", "H320", "H331", "H332", "H333",
        "H334", "H335", "H336", "H371", "H400",
    ]

    for h in h_lijst:
        if h in klasse_E:
            return "E"
        if h in klasse_D and hoogste_klasse not in ["E"]:
            hoogste_klasse = "D"
        if h in klasse_C and hoogste_klasse not in ["E", "D"]:
            hoogste_klasse = "C"
        if h in klasse_B and hoogste_klasse not in ["E", "D", "C"]:
            hoogste_klasse = "B"
    return hoogste_klasse


_LEGE_SZW_WAARDEN = {
    "",
    "nan",
    "none",
    "null",
    "-",
    "–",
    "—",
    "n.v.t.",
    "nvt",
    "onbekend",
    "unknown",
}


def _normaliseer_szw_input(waarde) -> str:
    if waarde is None or (not isinstance(waarde, str) and pd.isna(waarde)):
        return ""
    tekst = str(waarde).strip()
    if tekst.lower() in _LEGE_SZW_WAARDEN:
        return ""
    return tekst


def _lege_szw_match() -> dict:
    return {
        "is_szw_cmr": False,
        "match_type": None,
        "cas_nummer": None,
        "cmr_categorie": "",
        "szw_naam": "",
        "is_carcinogeen": False,
        "is_mutageen": False,
        "is_reprotoxisch": False,
        "repro_vruchtbaarheid": "",
        "repro_ontwikkeling": "",
        "repro_borstvoeding": False,
        "lijst_versie": "",
        "matches": [],
    }


def _bouw_szw_match_resultaat(rijen: list[dict], match_type: str) -> dict:
    eerste = rijen[0]
    is_c = any(bool(r.get("is_carcinogeen")) for r in rijen)
    is_m = any(bool(r.get("is_mutageen")) for r in rijen)
    is_r = any(bool(r.get("is_reprotoxisch")) for r in rijen)

    if len(rijen) == 1:
        categorie = str(eerste.get("cmr_categorie") or "").strip()
    else:
        cat_delen = []
        if is_c or any("C" in str(r.get("cmr_categorie") or "").upper().split("/") for r in rijen):
            cat_delen.append("C")
        if is_m or any("M" in str(r.get("cmr_categorie") or "").upper().split("/") for r in rijen):
            cat_delen.append("M")
        if is_r or any("R" in str(r.get("cmr_categorie") or "").upper().split("/") for r in rijen):
            cat_delen.append("R")
        categorie = "/".join(cat_delen) if cat_delen else str(eerste.get("cmr_categorie") or "").strip()

    return {
        "is_szw_cmr": True,
        "match_type": match_type,
        "cas_nummer": eerste.get("cas_nummer"),
        "cmr_categorie": categorie,
        "szw_naam": str(eerste.get("naam") or "").strip(),
        "is_carcinogeen": is_c,
        "is_mutageen": is_m,
        "is_reprotoxisch": is_r,
        "repro_vruchtbaarheid": str(eerste.get("repro_vruchtbaarheid") or "").strip(),
        "repro_ontwikkeling": str(eerste.get("repro_ontwikkeling") or "").strip(),
        "repro_borstvoeding": any(bool(r.get("repro_borstvoeding")) for r in rijen),
        "lijst_versie": str(eerste.get("lijst_versie") or "").strip(),
        "matches": list(rijen),
    }


def check_szw_cmr(cas_nummer, stofnaam, szw_index, extra_cas_nummers=None) -> dict:
    """
    Controleert een stof tegen de SZW-CMR-lijst (Gezondheidsraad / Staatscourant):
    1) Primair: als `cas_nummer` bekend/niet-leeg is -> UITSLUITEND exacte CAS-match (geen naam-fallback!).
    2) Mengselcomponenten: als `extra_cas_nummers` zijn meegegeven -> controleer alle component-CAS-nummers.
    3) Fallback op naam/synoniem: ALLEEN als `cas_nummer` leeg/onbekend is (en geen component-CAS match),
       exacte case-insensitive match op `naam` of los synoniem in `szw_index["op_naam"]`.
    """
    if not isinstance(szw_index, dict):
        return _lege_szw_match()

    op_cas = szw_index.get("op_cas") or {}
    op_naam = szw_index.get("op_naam") or {}

    cas_clean = _normaliseer_szw_input(cas_nummer)

    # Stap 1: Primair op bekend CAS-nummer
    if cas_clean:
        if cas_clean in op_cas:
            return _bouw_szw_match_resultaat([op_cas[cas_clean]], "CAS")

    # Stap 2: Eventuele mengselcomponenten (extra_cas_nummers)
    if extra_cas_nummers:
        component_hits: list[dict] = []
        gezien_cas: set[str] = set()
        for extra_cas in extra_cas_nummers:
            extra_clean = _normaliseer_szw_input(extra_cas)
            if extra_clean and extra_clean in op_cas and extra_clean not in gezien_cas:
                gezien_cas.add(extra_clean)
                component_hits.append(op_cas[extra_clean])
        if component_hits:
            return _bouw_szw_match_resultaat(component_hits, "COMPONENT_CAS")

    # Als er een bekend CAS-nummer was maar niet op de SZW-lijst -> GEEN fallback naar naamzoeken!
    if cas_clean:
        return _lege_szw_match()

    # Stap 3: Alleen bij ontbrekend/leeg CAS-nummer -> exacte case-insensitive match op naam/synoniem
    naam_clean = _normaliseer_szw_input(stofnaam)
    if not naam_clean:
        return _lege_szw_match()

    naam_hit = op_naam.get(naam_clean.lower())
    if naam_hit:
        return _bouw_szw_match_resultaat([naam_hit], "NAAM")

    return _lege_szw_match()


def _formatteer_enkele_szw_rij(rij: dict, engels: bool = False) -> str:
    cat = str(rij.get("cmr_categorie") or "").strip() or "CMR"
    naam = str(rij.get("naam") or "").strip()
    repro_delen: list[str] = []
    vrucht = str(rij.get("repro_vruchtbaarheid") or "").strip()
    ontw = str(rij.get("repro_ontwikkeling") or "").strip()
    borst = bool(rij.get("repro_borstvoeding", False))

    if vrucht:
        repro_delen.append(f"{'Fertility' if engels else 'Vruchtbaarheid'}: {vrucht}")
    if ontw:
        repro_delen.append(f"{'Development' if engels else 'Ontwikkeling'}: {ontw}")
    if borst:
        repro_delen.append("Lactation" if engels else "Borstvoeding")

    repro_txt = f" ({', '.join(repro_delen)})" if repro_delen else ""
    if naam:
        return f"{cat} — {naam}{repro_txt}"
    return f"{cat}{repro_txt}"


def formatteer_szw_cmr_bron(szw_result: dict | None, engels: bool = False) -> str:
    """
    Formatteert een SZW-CMR match naar een leesbare bronmelding, bijv.:
    `SZW-lijst (juli 2026): C/R — ethanol (Vruchtbaarheid: 1A, Ontwikkeling: 1A, Borstvoeding)`.
    """
    if not szw_result or not szw_result.get("is_szw_cmr"):
        return ""
    versie = str(szw_result.get("lijst_versie") or "").strip()
    prefix = "SZW list" if engels else "SZW-lijst"
    if versie:
        prefix = f"{prefix} ({versie})"

    matches = szw_result.get("matches") or []
    if matches:
        details = "; ".join(_formatteer_enkele_szw_rij(m, engels=engels) for m in matches)
    else:
        details = _formatteer_enkele_szw_rij(
            {
                "cmr_categorie": szw_result.get("cmr_categorie"),
                "naam": szw_result.get("szw_naam"),
                "repro_vruchtbaarheid": szw_result.get("repro_vruchtbaarheid"),
                "repro_ontwikkeling": szw_result.get("repro_ontwikkeling"),
                "repro_borstvoeding": szw_result.get("repro_borstvoeding"),
            },
            engels=engels,
        )
    return f"{prefix}: {details}"


def check_cmr_status(
    h_zinnen_tekst,
    db_cmr_val="",
    is_cmr_sds: bool = False,
    is_szw_cmr: bool = False,
) -> bool:
    if db_cmr_val is None or (not isinstance(db_cmr_val, bool) and pd.isna(db_cmr_val)):
        db_is_cmr = False
    elif isinstance(db_cmr_val, bool):
        db_is_cmr = db_cmr_val
    else:
        db_str = str(db_cmr_val).strip().lower()
        db_is_cmr = (
            'aangevinkt' in db_str
            or 'true' in db_str
            or '1' in db_str
        )
    return bool(
        db_is_cmr
        or extraheer_cmr_codes(h_zinnen_tekst)
        or bool(is_cmr_sds)
        or bool(is_szw_cmr)
    )


def bepaal_risico_kleur(coshh, exp_klasse, is_cmr):
    if is_cmr or coshh == "E" or exp_klasse >= 3:
        return "Hoog (Rood / High - Red / CMR Zorgwekkend)"
    if exp_klasse == 1 and coshh in ["A", "B"]:
        return "Laag (Groen / Low - Green)"
    return "Midden (Oranje / Medium - Orange)"


def formatteer_blootstellingsscore(score_em: float) -> str:
    """Formatteert de berekende blootstellingsscore leesbaar, ook voor zeer kleine positieve waarden."""
    waarde = float(score_em)
    if waarde == 0.0:
        return "0.0000000"
    if 0.0 < waarde < 1e-6:
        return f"{waarde:.2e}"
    return f"{waarde:.7f}"


def heeft_ontbrekende_dampdruk_waarschuwing(dampdruk_hpa, is_vast: bool) -> bool:
    """Geeft True voor vloeistoffen waarbij geen positieve dampdruk (<= 0,0 hPa) is ingevuld."""
    if bool(is_vast):
        return False
    if dampdruk_hpa is None or (not isinstance(dampdruk_hpa, (int, float)) and pd.isna(dampdruk_hpa)):
        return True
    try:
        waarde = float(dampdruk_hpa)
    except (TypeError, ValueError):
        return True
    if pd.isna(waarde):
        return True
    return waarde <= 0.0
