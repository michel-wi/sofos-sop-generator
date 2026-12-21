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


_GELDIGE_H_CODE_REGEX = re.compile(r"^(?:EU)?H\d{3}[A-Za-z]*$", re.IGNORECASE)
_H_CODE_IN_TEKST_REGEX = re.compile(r"\b(?:EU)?H\d{3}[A-Za-z]*\b", re.IGNORECASE)
_CAS_GELDIG_REGEX = re.compile(r"^\d{2,7}-\d{2}-\d$")


def _is_geldig_cas_intern(cas) -> bool:
    if cas is None or (not isinstance(cas, str) and pd.isna(cas)):
        return False
    schoon = str(cas).strip()
    if not _CAS_GELDIG_REGEX.match(schoon):
        return False
    return schoon not in {"00-00-0", "000-00-0", "0000-00-0"}


def is_zzs_waarde(waarde) -> bool:
    """Leest de SOFOS ZZS-kolom (bijv. 'Aangevinkt', True, '1', 'Ja') defensief als bool."""
    if waarde is None or (not isinstance(waarde, bool) and pd.isna(waarde)):
        return False
    if isinstance(waarde, bool):
        return waarde
    val_str = str(waarde).strip().lower()
    return "aangevinkt" in val_str or val_str in {"true", "1", "ja", "yes"}


def is_fysische_h_zin(code: str) -> bool:
    """Geeft True voor alle fysische gevarencodes (H2xx zoals H200–H205, H224–H228)."""
    schoon = str(code or "").strip().upper()
    return bool(re.match(r"^H2\d{2}[A-Z]*$", schoon))


def _basis_h_code(code: str) -> str:
    """Extraheert de basiscode (bijv. 'H350i' -> 'H350', 'EUH430' -> 'EUH430')."""
    schoon = str(code or "").strip().upper()
    m = re.match(r"^((?:EU)?H\d{3})", schoon)
    return m.group(1) if m else schoon


def _extraheer_codes_lijst(h_zinnen) -> list[str]:
    if h_zinnen is None:
        return []
    if isinstance(h_zinnen, (list, tuple, set)):
        tekst = " ".join(str(item) for item in h_zinnen if item is not None and not pd.isna(item))
    else:
        if pd.isna(h_zinnen):
            return []
        tekst = str(h_zinnen)
    resultaat: list[str] = []
    gezien: set[str] = set()
    for match in _H_CODE_IN_TEKST_REGEX.findall(tekst):
        code = match.strip()
        if code.upper().startswith("EUH"):
            code = "EUH" + code[3:]
        else:
            code = "H" + code[1:]
        sleutel = code.upper()
        if sleutel not in gezien:
            gezien.add(sleutel)
            resultaat.append(code)
    return resultaat


def parse_extra_h_zinnen(extra_h_zinnen) -> tuple[list[str], list[str]]:
    """
    Parset handmatig opgegeven extra H-/EUH-zinnen (string of lijst).
    Geeft `(geldige_codes, ongeldige_tokens)` terug, met geldige codes in hoofdletters,
    getrimd en ontdubbeld.
    """
    if extra_h_zinnen is None:
        return [], []
    if isinstance(extra_h_zinnen, (list, tuple, set)):
        ruwe_tokens: list[str] = []
        for item in extra_h_zinnen:
            if item is None or (not isinstance(item, str) and pd.isna(item)):
                continue
            ruwe_tokens.extend(re.split(r"[,;\s]+", str(item).strip()))
    else:
        if not isinstance(extra_h_zinnen, str) and pd.isna(extra_h_zinnen):
            return [], []
        ruwe_tokens = re.split(r"[,;\s]+", str(extra_h_zinnen).strip())

    geldig: list[str] = []
    ongeldig: list[str] = []
    gezien_geldig: set[str] = set()
    gezien_ongeldig: set[str] = set()

    for token in ruwe_tokens:
        schoon = token.strip()
        if not schoon:
            continue
        if _GELDIGE_H_CODE_REGEX.match(schoon):
            code = schoon.upper()
            if code not in gezien_geldig:
                gezien_geldig.add(code)
                geldig.append(code)
        else:
            if schoon not in gezien_ongeldig:
                gezien_ongeldig.add(schoon)
                ongeldig.append(schoon)

    return geldig, ongeldig


def heeft_szw_cmr_boven_drempel(
    componenten,
    szw_index,
    drempel_pct: float = 0.1,
) -> dict:
    """
    Controleert mengselcomponenten tegen de SZW-CMR-lijst met concentratiedrempel (standaard >= 0.1%).
    Componenten onder `< drempel_pct` triggeren geen automatische SZW-CMR-alert voor het gehele mengsel.
    """
    if not isinstance(szw_index, dict) or not componenten:
        return _lege_szw_match()

    relevante_cas: list[str] = []
    for comp in componenten:
        if isinstance(comp, dict):
            pct_raw = comp.get("concentratie_max_pct", comp.get("concentratie_pct"))
            cas_raw = comp.get("cas_nummer")
        else:
            pct_raw = getattr(comp, "concentratie_max_pct", getattr(comp, "concentratie_pct", None))
            cas_raw = getattr(comp, "cas_nummer", None)

        pct_val: float | None = None
        if pct_raw is not None and not (not isinstance(pct_raw, (int, float)) and pd.isna(pct_raw)):
            try:
                if not pd.isna(pct_raw):
                    pct_val = float(pct_raw)
            except (TypeError, ValueError):
                pct_val = None

        if pct_val is not None and pct_val < float(drempel_pct):
            continue
        if cas_raw and _is_geldig_cas_intern(cas_raw):
            relevante_cas.append(str(cas_raw).strip())

    if not relevante_cas:
        return _lege_szw_match()
    return check_szw_cmr("", "", szw_index, extra_cas_nummers=relevante_cas)


def bereken_mengsel_h_zinnen_met_drempels(
    componenten,
    extra_h_zinnen=None,
    geforceerd_actieve_h_zinnen=None,
    uitgesloten_h_zinnen=None,
    vlampunt_c: float | None = None,
    extreme_ph: bool = False,
) -> dict:
    """
    Berekent voor een mengsel/buffer op basis van de algemene CLP-concentratiedrempels:
    - `actieve_h_zinnen`: unieke actieve H-/EUH-codes (incl. CLP-terugval, additiviteit,
      `geforceerd_actieve_h_zinnen` en geldige `extra_h_zinnen`, minus uitgesloten fysische `H2xx`).
    - `fysische_h_zinnen`: alle herkende actieve fysische H-zinnen (`H2xx`) vóór uitsluiting.
    - `gefilterde_items`: lijst van `(component_naam, pct, h_zin, drempel_reden)`.
    - `waarschuwingen`: gerichte tekstmeldingen (EUH208, additiviteit, SVHC/SZW, ZZS, vlampunt,
      ATE, M-factor, uitgevinkte fysische H-zinnen, extreme pH, en vaste SCL/ATE/M-factor/pH-herinnering).
    - `componenten_met_actieve_gevaren`: set van componentnamen die >= 1 actieve H-zin of CMR/ZZS >= 0.1% hebben.
    """
    actieve: list[str] = []
    actieve_upper: set[str] = set()
    fysische: list[str] = []
    fysische_upper: set[str] = set()
    gefilterde_items: list[tuple[str, float, str, str]] = []
    waarschuwingen: list[str] = []
    waarschuwingen_gezien: set[str] = set()
    componenten_met_actieve_gevaren: set[str] = set()

    def _voeg_actief_toe(code: str, comp_naam: str | None = None) -> None:
        schoon = str(code or "").strip()
        if not schoon:
            return
        sleutel = schoon.upper()
        if sleutel not in actieve_upper:
            actieve_upper.add(sleutel)
            actieve.append(schoon)
        if comp_naam:
            componenten_met_actieve_gevaren.add(comp_naam)

    def _voeg_waarschuwing_toe(tekst: str) -> None:
        schoon = str(tekst or "").strip()
        if schoon and schoon not in waarschuwingen_gezien:
            waarschuwingen_gezien.add(schoon)
            waarschuwingen.append(schoon)

    # Voor additiviteit huid-/oogirritatie (som van componenten >= 1.0%)
    som_h315_pct = 0.0
    som_h319_pct = 0.0
    h315_bijdragers: list[str] = []
    h319_bijdragers: list[str] = []

    for comp in componenten or []:
        if not isinstance(comp, dict):
            continue
        naam = str(comp.get("naam") or "").strip() or "Onbekende component"
        pct_raw = comp.get("concentratie_max_pct", comp.get("concentratie_pct", 0.0))
        try:
            pct = float(pct_raw) if pct_raw is not None and not pd.isna(pct_raw) else 0.0
        except (TypeError, ValueError):
            pct = 0.0
        pct = max(0.0, min(100.0, pct))

        comp_h_lijst = _extraheer_codes_lijst(comp.get("h_zinnen"))
        comp_is_cmr = bool(comp.get("is_cmr", False))
        comp_is_zzs = is_zzs_waarde(comp.get("is_zzs", False))

        if comp_is_cmr and pct >= 0.1:
            componenten_met_actieve_gevaren.add(naam)

        if comp_is_zzs and pct >= 0.1:
            componenten_met_actieve_gevaren.add(naam)
            _voeg_waarschuwing_toe(
                f"ZZS/REACH-aandachtsstof ({naam}, {pct:g}% >= 0,1%): niet via de gootsteen lozen; "
                "controleer eventuele EUH/autorisatieplicht."
            )

        heeft_h315_bijdrage = False
        heeft_h319_bijdrage = False

        for code in comp_h_lijst:
            base = _basis_h_code(code)

            # Fysische gevaren (alle H2xx): nooit blind wegfilteren
            if is_fysische_h_zin(code):
                if code.upper() not in fysische_upper:
                    fysische_upper.add(code.upper())
                    fysische.append(code.upper())
                _voeg_actief_toe(code.upper(), naam)
                continue

            # CMR Cat. 1A/1B C/M (H340, H350 incl. subvarianten)
            if base in {"H340", "H350"}:
                if pct >= 0.1:
                    _voeg_actief_toe(code, naam)
                else:
                    gefilterde_items.append((naam, pct, code, "Onder CLP-drempel >= 0,1% (CMR Cat. 1A/1B)"))
                continue

            # CMR Cat. 1A/1B Repro / Borstvoeding (H360, H362 incl. subvarianten)
            if base in {"H360", "H362"}:
                if pct >= 0.3:
                    _voeg_actief_toe(code, naam)
                else:
                    gefilterde_items.append((naam, pct, code, "Onder CLP-drempel >= 0,3% (Repro 1A/1B / borstvoeding)"))
                    if pct >= 0.1:
                        _voeg_waarschuwing_toe(
                            f"{naam} ({pct:g}%, {code}): onder 0,3% maar >= 0,1% — "
                            "REACH/SVHC- en NL-praktijkdrempel >= 0,1% van toepassing."
                        )
                continue

            # Verdacht CMR Cat. 2 (H341, H351)
            if base in {"H341", "H351"}:
                if pct >= 1.0:
                    _voeg_actief_toe(code, naam)
                else:
                    gefilterde_items.append((naam, pct, code, "Onder CLP-drempel >= 1,0% (CMR Cat. 2)"))
                continue

            # Verdacht Repro Cat. 2 (H361 incl. subvarianten)
            if base == "H361":
                if pct >= 3.0:
                    _voeg_actief_toe(code, naam)
                else:
                    gefilterde_items.append((naam, pct, code, "Onder CLP-drempel >= 3,0% (Repro Cat. 2)"))
                    if pct >= 1.0:
                        _voeg_waarschuwing_toe(
                            f"{naam} ({pct:g}%, {code}): tussen 1,0% en 3,0% — onder algemene CLP-drempel 3,0%; "
                            "controleer eventuele stofspecifieke grens (SCL)."
                        )
                continue

            # Bijtend (H314) met terugvalregels
            if base == "H314":
                if pct >= 5.0:
                    _voeg_actief_toe("H314", naam)
                elif pct >= 3.0:
                    _voeg_actief_toe("H315", naam)
                    _voeg_actief_toe("H318", naam)
                    heeft_h315_bijdrage = True
                    heeft_h319_bijdrage = True
                    gefilterde_items.append((naam, pct, code, "Terugval bij 3,0%–<5,0%: H315 + H318 i.p.v. H314"))
                elif pct >= 1.0:
                    _voeg_actief_toe("H315", naam)
                    _voeg_actief_toe("H319", naam)
                    heeft_h315_bijdrage = True
                    heeft_h319_bijdrage = True
                    gefilterde_items.append((naam, pct, code, "Terugval bij 1,0%–<3,0%: H315 + H319 i.p.v. H314"))
                else:
                    gefilterde_items.append((naam, pct, code, "Onder CLP-drempel >= 1,0% (terugval) / >= 5,0% (H314)"))
                continue

            # Ernstig oogletsel (H318) met terugvalregel
            if base == "H318":
                if pct >= 3.0:
                    _voeg_actief_toe("H318", naam)
                elif pct >= 1.0:
                    _voeg_actief_toe("H319", naam)
                    heeft_h319_bijdrage = True
                    gefilterde_items.append((naam, pct, code, "Terugval bij 1,0%–<3,0%: H319 i.p.v. H318"))
                else:
                    gefilterde_items.append((naam, pct, code, "Onder CLP-drempel >= 1,0% (terugval H319) / >= 3,0% (H318)"))
                continue

            # Huid-/oogirritatie (H315, H319) + additiviteit
            if base in {"H315", "H319"}:
                if pct >= 10.0:
                    _voeg_actief_toe(base, naam)
                else:
                    gefilterde_items.append(
                        (naam, pct, code, "Onder CLP-drempel >= 10,0% (individueel; additiviteit wordt gecontroleerd)")
                    )
                if pct >= 1.0:
                    if base == "H315":
                        heeft_h315_bijdrage = True
                    else:
                        heeft_h319_bijdrage = True
                continue

            # Sensibilisatie (H317, H334)
            if base in {"H317", "H334"}:
                if pct >= 1.0:
                    _voeg_actief_toe(base, naam)
                else:
                    gefilterde_items.append((naam, pct, code, "Onder CLP-drempel >= 1,0% (sensibilisatie)"))
                    if pct >= 0.1:
                        _voeg_waarschuwing_toe(
                            f"{naam} ({pct:g}%, {base}): EUH208-vermeldingsplicht mogelijk; "
                            "let op subcat. 1A vanaf 0,1% / 0,01%."
                        )
                continue

            # STOT SE 1 / RE 1 met terugval naar Cat. 2
            if base == "H370":
                if pct >= 10.0:
                    _voeg_actief_toe("H370", naam)
                elif pct >= 1.0:
                    _voeg_actief_toe("H371", naam)
                    gefilterde_items.append((naam, pct, code, "Terugval bij 1,0%–<10,0%: H371 i.p.v. H370"))
                else:
                    gefilterde_items.append((naam, pct, code, "Onder CLP-drempel >= 1,0% (terugval H371) / >= 10,0% (H370)"))
                continue

            if base == "H372":
                if pct >= 10.0:
                    _voeg_actief_toe("H372", naam)
                elif pct >= 1.0:
                    _voeg_actief_toe("H373", naam)
                    gefilterde_items.append((naam, pct, code, "Terugval bij 1,0%–<10,0%: H373 i.p.v. H372"))
                else:
                    gefilterde_items.append((naam, pct, code, "Onder CLP-drempel >= 1,0% (terugval H373) / >= 10,0% (H372)"))
                continue

            if base in {"H371", "H373"}:
                if pct >= 10.0:
                    _voeg_actief_toe(base, naam)
                else:
                    gefilterde_items.append((naam, pct, code, "Onder CLP-drempel >= 10,0% (STOT Cat. 2)"))
                continue

            if base in {"H335", "H336"}:
                if pct >= 20.0:
                    _voeg_actief_toe(base, naam)
                else:
                    gefilterde_items.append((naam, pct, code, "Onder CLP-drempel >= 20,0% (STOT SE 3)"))
                continue

            # Acute toxiciteit Cat. 1-3 vs Cat. 4
            if base in {"H300", "H301", "H310", "H311", "H330", "H331"}:
                if pct >= 0.1:
                    _voeg_actief_toe(base, naam)
                    _voeg_waarschuwing_toe(
                        f"Acute toxiciteit ({naam}, {pct:g}%, {base}): controleer de ATE-mengselberekening (CLP)."
                    )
                else:
                    gefilterde_items.append((naam, pct, code, "Onder CLP-drempel >= 0,1% (acute toxiciteit Cat. 1–3)"))
                continue

            if base in {"H302", "H312", "H332"}:
                if pct >= 1.0:
                    _voeg_actief_toe(base, naam)
                    _voeg_waarschuwing_toe(
                        f"Acute toxiciteit ({naam}, {pct:g}%, {base}): controleer de ATE-mengselberekening (CLP)."
                    )
                else:
                    gefilterde_items.append((naam, pct, code, "Onder CLP-drempel >= 1,0% (acute toxiciteit Cat. 4)"))
                continue

            # Aspiratie (H304)
            if base == "H304":
                if pct >= 10.0:
                    _voeg_actief_toe("H304", naam)
                else:
                    gefilterde_items.append((naam, pct, code, "Onder CLP-drempel >= 10,0% (aspiratiegevaar)"))
                continue

            # Milieu / ED / PBT / PMT
            if base in {"H400", "H410"}:
                if pct >= 0.1:
                    _voeg_actief_toe(base, naam)
                    _voeg_waarschuwing_toe(
                        f"Milieugevaar ({naam}, {pct:g}%, {base}): let op eventuele M-factor (kan drempel verlagen)."
                    )
                else:
                    gefilterde_items.append((naam, pct, code, "Onder CLP-drempel >= 0,1% (aquatisch Cat. 1)"))
                continue

            if base in {"H411", "H412", "H413"}:
                if pct >= 1.0:
                    _voeg_actief_toe(base, naam)
                else:
                    gefilterde_items.append((naam, pct, code, "Onder CLP-drempel >= 1,0% (aquatisch Cat. 2–4)"))
                continue

            if base in {"EUH380", "EUH430", "EUH440", "EUH441", "EUH450", "EUH451"}:
                if pct >= 0.1:
                    _voeg_actief_toe(base, naam)
                else:
                    gefilterde_items.append((naam, pct, code, "Onder CLP-drempel >= 0,1% (ED/PBT/PMT Cat. 1)"))
                continue

            if base in {"EUH381", "EUH431"}:
                if pct >= 1.0:
                    _voeg_actief_toe(base, naam)
                else:
                    gefilterde_items.append((naam, pct, code, "Onder CLP-drempel >= 1,0% (ED Cat. 2)"))
                continue

            # Overige niet-gespecificeerde H-zinnen: veilige fallback >= 1.0%
            if pct >= 1.0:
                _voeg_actief_toe(code, naam)
            else:
                gefilterde_items.append((naam, pct, code, "Onder CLP-fallbackdrempel >= 1,0%"))

        if heeft_h315_bijdrage:
            som_h315_pct += pct
            h315_bijdragers.append(naam)
        if heeft_h319_bijdrage:
            som_h319_pct += pct
            h319_bijdragers.append(naam)

    # Additiviteit huid-/oogirritatie (som >= 10.0%)
    if som_h315_pct >= 10.0 and "H315" not in actieve_upper:
        _voeg_actief_toe("H315")
        for b_naam in h315_bijdragers:
            componenten_met_actieve_gevaren.add(b_naam)
        _voeg_waarschuwing_toe(
            f"Additiviteit huidirritatie (H315): som van relevante componenten >= 1% is {som_h315_pct:g}% (>= 10,0%) — H315 toegevoegd."
        )
    if som_h319_pct >= 10.0 and "H319" not in actieve_upper:
        _voeg_actief_toe("H319")
        for b_naam in h319_bijdragers:
            componenten_met_actieve_gevaren.add(b_naam)
        _voeg_waarschuwing_toe(
            f"Additiviteit oogirritatie (H319): som van relevante componenten >= 1% is {som_h319_pct:g}% (>= 10,0%) — H319 toegevoegd."
        )

    # Handmatig uitgevinkte fysische H-zinnen (uitsluitend toegestaan voor H2xx)
    uitgesloten_set = {
        str(c).strip().upper()
        for c in (uitgesloten_h_zinnen or [])
        if is_fysische_h_zin(str(c))
    }
    uitgesloten_fysisch: list[str] = []
    if uitgesloten_set:
        nieuwe_actieve: list[str] = []
        nieuwe_upper: set[str] = set()
        for code in actieve:
            if code.upper() in uitgesloten_set and is_fysische_h_zin(code):
                uitgesloten_fysisch.append(code.upper())
                _voeg_waarschuwing_toe(
                    f"{code.upper()} handmatig uitgevinkt — controleer dat het vlampunt/mengsel "
                    "daadwerkelijk niet meer ontvlambaar is."
                )
                continue
            nieuwe_actieve.append(code)
            nieuwe_upper.add(code.upper())
        actieve = nieuwe_actieve
        actieve_upper = nieuwe_upper

    # Geforceerd actieve H-zinnen ("Toch meenemen", bijv. SCL / voorzorg)
    for code in geforceerd_actieve_h_zinnen or []:
        schoon = str(code or "").strip()
        if schoon and _GELDIGE_H_CODE_REGEX.match(schoon):
            _voeg_actief_toe(schoon)

    # Extra handmatig toegevoegde H-zinnen (bijv. extreme pH of ontbrekende SOFOS-gevaren)
    geldige_extra, ongeldige_extra = parse_extra_h_zinnen(extra_h_zinnen)
    for code in geldige_extra:
        _voeg_actief_toe(code)
    if ongeldige_extra:
        _voeg_waarschuwing_toe(
            f"Ongeldige extra H-zin(nen) genegeerd: {', '.join(ongeldige_extra)} (gebruik formaat zoals H314 of EUH208)."
        )

    # Vlampunt-herinnering bij actieve H224–H226 zonder ingevuld vlampunt
    actieve_brandbaar = [c for c in actieve if _basis_h_code(c) in {"H224", "H225", "H226"}]
    if actieve_brandbaar and vlampunt_c is None:
        _voeg_waarschuwing_toe(
            f"Brandbaarheids-H-zin ({', '.join(actieve_brandbaar)}) actief zonder vlampunt — "
            "vul het vlampunt van het nieuwe mengsel in of controleer de ontvlambaarheid."
        )

    # Optionele extreme pH-waarschuwing
    if extreme_ph:
        _voeg_waarschuwing_toe(
            "Extreme pH (<= 2 of >= 11,5) aangevinkt — overweeg om H314 / H318 als voorzorg "
            "via 'Optioneel extra H-zinnen toevoegen' op te nemen."
        )

    # Vaste algemene herinnering voor complexe mengsels
    _voeg_waarschuwing_toe(
        "Let op: controleer bij complexe mengsels altijd handmatig op eventuele stofspecifieke "
        "concentratiegrenzen (SCL), acute toxiciteit (ATE), M-factor en extreme pH (<= 2 of >= 11,5)."
    )

    return {
        "actieve_h_zinnen": actieve,
        "fysische_h_zinnen": fysische,
        "uitgesloten_fysische_h_zinnen": uitgesloten_fysisch,
        "gefilterde_items": gefilterde_items,
        "waarschuwingen": waarschuwingen,
        "ongeldige_extra_h_zinnen": ongeldige_extra,
        "componenten_met_actieve_gevaren": componenten_met_actieve_gevaren,
    }


def vouw_mengsel_componenten_uit(
    gekozen_items,
    opgeslagen_mengsels: dict | None = None,
    eigen_sleutel: str | None = None,
) -> list[dict]:
    """
    Vouwt een lijst van gekozen ingrediënten (losse stoffen en/of opgeslagen mengsels) uit
    naar een platte lijst van basiscomponenten met teruggerekende percentages en `bron_mengsel`.
    - Voorkomt oneindige recursie / zelfverwijzing via `bezochte_sleutels`.
    - Telt overlappende basiscomponenten (op geldig CAS-nummer, anders genormaliseerde naam)
      samen tot maximaal 100.0%, neemt de unie van `h_zinnen`, behoudt `is_cmr`/`is_zzs` zodra
      één bron True is, en combineert de `bron_mengsel`-herkomsten.
    """
    mengsels_map = opgeslagen_mengsels or {}
    ruwe_componenten: list[dict] = []

    def _vouw_recursief(items, schaal_factor: float, bron_pad: str | None, bezocht: set[str]) -> None:
        for item in items or []:
            if not isinstance(item, dict):
                continue
            item_type = str(item.get("type") or "stof").strip().lower()
            pct_raw = item.get(
                "aandeel_pct",
                item.get("concentratie_max_pct", item.get("concentratie_pct", 0.0)),
            )
            try:
                pct = float(pct_raw) if pct_raw is not None and not pd.isna(pct_raw) else 0.0
            except (TypeError, ValueError):
                pct = 0.0
            pct = max(0.0, min(100.0, pct))
            effectief_pct = round(pct * schaal_factor, 4)

            if item_type == "mengsel":
                sleutel = str(item.get("sleutel") or "").strip()
                if not sleutel or sleutel in bezocht:
                    continue
                rij = mengsels_map.get(sleutel)
                if not isinstance(rij, dict):
                    continue
                mengsel_naam = str(item.get("naam") or rij.get("productnaam") or sleutel).strip()
                nieuw_bron = f"{mengsel_naam} ({pct:g}%)"
                volledig_bron = f"{bron_pad} -> {nieuw_bron}" if bron_pad else nieuw_bron
                sub_comps = rij.get("componenten_json") or []
                sub_items = [
                    {
                        "type": "stof",
                        "naam": str(c.get("naam") or "").strip(),
                        "cas_nummer": c.get("cas_nummer"),
                        "concentratie_max_pct": c.get("concentratie_max_pct", c.get("concentratie_pct", 0.0)),
                        "h_zinnen": c.get("h_zinnen") or [],
                        "is_cmr": bool(c.get("is_cmr", False)),
                        "is_zzs": is_zzs_waarde(c.get("is_zzs", False)),
                    }
                    for c in sub_comps
                    if isinstance(c, dict) and str(c.get("naam") or "").strip()
                ]
                _vouw_recursief(
                    sub_items,
                    schaal_factor=schaal_factor * (pct / 100.0),
                    bron_pad=volledig_bron,
                    bezocht=bezocht | {sleutel},
                )
            else:
                naam = str(item.get("naam") or "").strip()
                if not naam:
                    continue
                cas_raw = item.get("cas_nummer")
                cas_clean = str(cas_raw).strip() if cas_raw is not None and not (not isinstance(cas_raw, str) and pd.isna(cas_raw)) else ""
                if not _is_geldig_cas_intern(cas_clean):
                    cas_clean = None
                h_lijst = _extraheer_codes_lijst(item.get("h_zinnen"))
                comp_bron = bron_pad or item.get("bron_mengsel")
                ruwe_componenten.append(
                    {
                        "naam": naam,
                        "cas_nummer": cas_clean,
                        "concentratie_max_pct": effectief_pct,
                        "concentratie_pct": effectief_pct,
                        "h_zinnen": h_lijst,
                        "is_cmr": bool(item.get("is_cmr", False) or extraheer_cmr_codes(h_lijst)),
                        "is_zzs": is_zzs_waarde(item.get("is_zzs", False)),
                        "bron_mengsel": comp_bron,
                    }
                )

    init_bezocht = {str(eigen_sleutel).strip()} if eigen_sleutel else set()
    _vouw_recursief(gekozen_items, schaal_factor=1.0, bron_pad=None, bezocht=init_bezocht)

    # Combineer overlappende basiscomponenten (op geldig CAS, anders genormaliseerde naam)
    samengevoegd: dict[str, dict] = {}
    volgorde: list[str] = []

    for comp in ruwe_componenten:
        cas = comp["cas_nummer"]
        sleutel = f"cas:{cas}" if cas else f"naam:{comp['naam'].strip().lower()}"
        if sleutel not in samengevoegd:
            volgorde.append(sleutel)
            bronnen = [comp["bron_mengsel"]] if comp.get("bron_mengsel") else []
            samengevoegd[sleutel] = {
                "naam": comp["naam"],
                "cas_nummer": cas,
                "concentratie_max_pct": min(100.0, round(comp["concentratie_max_pct"], 4)),
                "concentratie_pct": min(100.0, round(comp["concentratie_max_pct"], 4)),
                "h_zinnen": list(comp["h_zinnen"]),
                "is_cmr": bool(comp["is_cmr"]),
                "is_zzs": bool(comp["is_zzs"]),
                "_bronnen": bronnen,
                "_heeft_losse_bron": comp.get("bron_mengsel") is None,
            }
        else:
            bestaand = samengevoegd[sleutel]
            nieuw_pct = min(100.0, round(bestaand["concentratie_max_pct"] + comp["concentratie_max_pct"], 4))
            bestaand["concentratie_max_pct"] = nieuw_pct
            bestaand["concentratie_pct"] = nieuw_pct
            bestaande_h_upper = {h.upper() for h in bestaand["h_zinnen"]}
            for h in comp["h_zinnen"]:
                if h.upper() not in bestaande_h_upper:
                    bestaande_h_upper.add(h.upper())
                    bestaand["h_zinnen"].append(h)
            bestaand["is_cmr"] = bool(bestaand["is_cmr"] or comp["is_cmr"])
            bestaand["is_zzs"] = bool(bestaand["is_zzs"] or comp["is_zzs"])
            if comp.get("bron_mengsel"):
                if comp["bron_mengsel"] not in bestaand["_bronnen"]:
                    bestaand["_bronnen"].append(comp["bron_mengsel"])
            else:
                bestaand["_heeft_losse_bron"] = True

    resultaat: list[dict] = []
    for sleutel in volgorde:
        entry = samengevoegd[sleutel]
        bronnen = list(entry.pop("_bronnen"))
        heeft_los = entry.pop("_heeft_losse_bron")
        if bronnen and heeft_los:
            entry["bron_mengsel"] = "Los + " + " + ".join(bronnen)
        elif bronnen:
            entry["bron_mengsel"] = " + ".join(bronnen)
        else:
            entry["bron_mengsel"] = None
        entry["concentratie_tekst"] = f"{entry['concentratie_max_pct']:g}%"
        resultaat.append(entry)

    return resultaat


def combineer_h_zinnen_unie(*bronnen) -> list[str]:
    """
    Neemt de ontdubbelde, getrimde unie van één of meer H-/EUH-zinnen-bronnen
    (strings of lijsten) met behoud van volgorde. Bestaande codes gaan nooit verloren.
    """
    resultaat: list[str] = []
    gezien: set[str] = set()
    for bron in bronnen:
        for code in _extraheer_codes_lijst(bron):
            sleutel = code.upper()
            if sleutel not in gezien:
                gezien.add(sleutel)
                resultaat.append(code)
    return resultaat


def _bouw_zuivere_sds_h_lookup(msds_bibliotheek) -> dict[str, list[str]]:
    """
    Bouwt een lookup `cas_nummer -> list[str]` van alle `type_product == 'zuivere_stof'`
    records uit `msds_bibliotheek` (zowel het geneste bibliotheek-dict als een ruwe lijst rijen).
    Negeert ongeldige/lege CAS-nummers.
    """
    lookup: dict[str, list[str]] = {}
    if not msds_bibliotheek:
        return lookup

    rijen: list[dict] = []
    if isinstance(msds_bibliotheek, dict):
        zuiver_map = msds_bibliotheek.get("zuivere_stoffen")
        if isinstance(zuiver_map, dict):
            for cas_key, rij in zuiver_map.items():
                if isinstance(rij, dict):
                    kopie = dict(rij)
                    kopie.setdefault("cas_nummer", cas_key)
                    kopie.setdefault("type_product", "zuivere_stof")
                    rijen.append(kopie)
        elif msds_bibliotheek.get("type_product") == "zuivere_stof":
            rijen.append(msds_bibliotheek)
    elif isinstance(msds_bibliotheek, (list, tuple)):
        for rij in msds_bibliotheek:
            if isinstance(rij, dict):
                rijen.append(rij)

    for rij in rijen:
        type_prod = str(rij.get("type_product") or "").strip().lower()
        if type_prod and type_prod != "zuivere_stof":
            continue
        cas_raw = rij.get("cas_nummer")
        if not _is_geldig_cas_intern(cas_raw):
            continue
        cas_clean = str(cas_raw).strip()
        sds_codes = _extraheer_codes_lijst(rij.get("h_zinnen_sds", rij.get("h_zinnen")))
        if not sds_codes:
            continue
        bestaand = lookup.get(cas_clean, [])
        lookup[cas_clean] = combineer_h_zinnen_unie(bestaand, sds_codes)

    return lookup


def verrijk_componenten_met_msds_h_zinnen(componenten, msds_bibliotheek) -> list[dict]:
    """
    Verrijkt mengselcomponenten op geldig `cas_nummer` met de H-/EUH-zinnen uit opgeslagen
    `zuivere_stof`-SDS'en in `msds_gegevens` (`msds_bibliotheek`).
    Neemt altijd de ontdubbelde unie van component-H-zinnen en SDS-H-zinnen zonder
    bestaande velden te verliezen, en markeert `h_zinnen_bron` (bijv. 'SOFOS + SDS').
    """
    zuiver_lookup = _bouw_zuivere_sds_h_lookup(msds_bibliotheek)
    verrijkt: list[dict] = []

    for comp in componenten or []:
        if not isinstance(comp, dict):
            continue
        kopie = dict(comp)
        eigen_h = _extraheer_codes_lijst(kopie.get("h_zinnen"))
        cas_raw = kopie.get("cas_nummer")
        sds_h: list[str] = []
        if _is_geldig_cas_intern(cas_raw):
            sds_h = zuiver_lookup.get(str(cas_raw).strip(), [])

        gecombineerd = combineer_h_zinnen_unie(eigen_h, sds_h)
        eigen_upper = {c.upper() for c in eigen_h}
        nieuwe_uit_sds = [c for c in sds_h if c.upper() not in eigen_upper]

        kopie["h_zinnen"] = gecombineerd
        kopie["is_cmr"] = bool(kopie.get("is_cmr", False) or extraheer_cmr_codes(gecombineerd))
        if nieuwe_uit_sds:
            kopie["h_zinnen_bron"] = "SOFOS + SDS" if eigen_h else "SDS"
            kopie["sds_verrijkt"] = True
        elif sds_h and eigen_h:
            kopie.setdefault("h_zinnen_bron", "SOFOS + SDS")
        elif eigen_h:
            kopie.setdefault("h_zinnen_bron", "SOFOS")
        verrijkt.append(kopie)

    return verrijkt


def verrijk_mengsel_h_zinnen_voor_geheel(
    opgeslagen_h_zinnen,
    componenten,
    msds_bibliotheek,
    pdf_pad=None,
    vlampunt_c: float | None = None,
) -> list[str]:
    """
    Verrijkt voor eigen labbuffers (`pdf_pad` is leeg/None) de opgeslagen mengsel-H-zinnen
    on-the-fly met nieuw gevonden niet-fysische H-zinnen uit `zuivere_stof`-SDS'en die de
    CLP-drempel halen.
    - Commerciële leveranciers-SDS'en (`pdf_pad` gevuld) blijven volledig ongemoeid.
    - Fysische H-zinnen (`H2xx`) worden NIET automatisch teruggeplaatst zodat een handmatig
      uitgevinkte `H225` bij een verdunde eigen buffer nooit onbedoeld terugkeert.
    """
    basis_h = _extraheer_codes_lijst(opgeslagen_h_zinnen)
    if pdf_pad and str(pdf_pad).strip():
        return basis_h
    if not componenten or not msds_bibliotheek:
        return basis_h

    verrijkte_comps = verrijk_componenten_met_msds_h_zinnen(componenten, msds_bibliotheek)
    drempel_res = bereken_mengsel_h_zinnen_met_drempels(
        verrijkte_comps,
        vlampunt_c=vlampunt_c,
    )
    niet_fysisch_actief = [
        code for code in drempel_res["actieve_h_zinnen"] if not is_fysische_h_zin(code)
    ]
    return combineer_h_zinnen_unie(basis_h, niet_fysisch_actief)
