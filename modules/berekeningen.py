import re
import pandas as pd


def bereken_blootstellingsscore(dampspanning, is_vast, hoeveelheid, locatie, ventilatie, duur, frequentie):
    if is_vast:
        Ei = 0.01
    else:
        if dampspanning >= 800:
            Ei = 1.00000
        elif dampspanning >= 200:
            Ei = 0.80000
        elif dampspanning >= 50:
            Ei = 0.19000
        else:
            Ei = 0.02267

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


def check_cmr_status(h_zinnen_tekst, db_cmr_val):
    db_is_cmr = (
        'aangevinkt' in str(db_cmr_val).strip().lower()
        or 'true' in str(db_cmr_val).strip().lower()
        or '1' in str(db_cmr_val).strip().lower()
    )
    h_zinnen = str(h_zinnen_tekst).upper()
    cmr_h_zinnen = ["H340", "H350", "H350I", "H360", "H341", "H351", "H361"]
    h_found = any(h in h_zinnen for h in cmr_h_zinnen)
    return db_is_cmr or h_found


def bepaal_risico_kleur(coshh, exp_klasse, is_cmr):
    if is_cmr or coshh == "E" or exp_klasse >= 3:
        return "Hoog (Rood / High - Red / CMR Zorgwekkend)"
    if exp_klasse == 1 and coshh in ["A", "B"]:
        return "Laag (Groen / Low - Green)"
    return "Midden (Oranje / Medium - Orange)"
