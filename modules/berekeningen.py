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


def check_cmr_status(h_zinnen_tekst, db_cmr_val="") -> bool:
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
    return bool(db_is_cmr or extraheer_cmr_codes(h_zinnen_tekst))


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
