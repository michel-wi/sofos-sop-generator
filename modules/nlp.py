import re
from typing import Optional

import pandas as pd
from pypdf import PdfReader

from modules.afval import schoon_cas_nummer
from modules.berekeningen import check_cmr_status
from modules.database import schoon_stofnaam
from modules.msds_bibliotheek import (
    bouw_mengsel_regex,
    is_geldig_cas,
    normaliseer_mengsel_zoekterm,
    parse_synoniemen,
    sorteer_mengsel_kandidaten,
    strip_merk_prefix,
)
from modules.msds_reader import koppel_component_aan_database, normaliseer_h_zinnen

_ENGELSE_BASISNAAM_STOPWOORDEN: frozenset[str] = frozenset(
    {
        "acid",
        "acids",
        "water",
        "salt",
        "salts",
        "oxide",
        "solution",
        "solutions",
        "buffer",
        "buffers",
        "mixture",
        "mixtures",
        "solid",
        "liquid",
        "powder",
        "reagent",
        "reagents",
        "aqueous",
        "anhydrous",
        "concentrated",
        "dilute",
        "pure",
        "standard",
        "compound",
        "compounds",
        "alcohol",
        "ether",
        "ester",
        "amine",
        "amide",
        "chloride",
        "sulfate",
        "sulphate",
        "nitrate",
        "phosphate",
        "carbonate",
        "hydroxide",
        "sodium",
        "potassium",
        "calcium",
        "magnesium",
        "silver",
        "copper",
        "nickel",
        "cobalt",
        "mercury",
        "lead",
        "zinc",
        "iron",
        "gold",
        "amber",
        "white",
        "black",
        "green",
        "yellow",
        "orange",
        "brown",
        "violet",
        "clear",
        "heavy",
        "light",
        "grade",
        "class",
        "group",
        "alpha",
        "beta",
        "gamma",
        "delta",
        "trans",
        "ortho",
        "meta",
        "para",
        "other",
        "total",
        "sample",
        "samples",
        "table",
        "value",
        "level",
        "range",
        "ratio",
        "phase",
        "media",
        "medium",
        "serum",
        "plasma",
        "tissue",
        "cells",
        "protein",
        "enzyme",
        "metal",
        "glass",
        "paper",
        "plastic",
        "filter",
        "column",
        "plate",
        "flask",
        "beaker",
        "pipette",
        "volume",
        "weight",
        "method",
        "protocol",
        "assay",
        "chemical",
        "chemicals",
        "substance",
        "substances",
        "material",
        "materials",
    }
)


def _heeft_gebalanceerde_haakjes(tekst: str) -> bool:
    return (
        tekst.count("(") == tekst.count(")")
        and tekst.count("[") == tekst.count("]")
        and tekst.count("{") == tekst.count("}")
    )


def _haal_h_zinnen_uit_rij(row) -> str:
    if not hasattr(row, "get"):
        return ""
    h_val = row.get("H-ZINNEN (TEKST", None)
    if h_val is None or (not isinstance(h_val, str) and pd.isna(h_val)) or str(h_val).strip() in ("", "Geen"):
        h_val = row.get("H-ZINNEN (TEKST)", "")
    if h_val is None or (not isinstance(h_val, str) and pd.isna(h_val)):
        return ""
    tekst = str(h_val).strip()
    if tekst.lower() in {"", "geen", "nan", "none", "null", "-", "–", "—"}:
        return ""
    return tekst


def _heeft_geldige_h_zinnen(h_zinnen_tekst: str) -> bool:
    if not h_zinnen_tekst:
        return False
    return bool(normaliseer_h_zinnen(h_zinnen_tekst))


def _mag_basisnaam_afleiden(row, cas_col: str = "CAS-NUMMER") -> bool:
    """
    Bepaalt of een verkorte basisnaam (vóór ',', ' with ' of ' glacial') mag worden afgeleid.
    Voor non-chemische items zonder geldig CAS-nummer, zonder H-zinnen én zonder CMR-status
    (zoals 'Glass beads, unwashed' met CAS '00-00-0') wordt géén verkorte basisnaam afgeleid.
    """
    if not hasattr(row, "get"):
        return False
    cas_val = row.get(cas_col, "")
    if is_geldig_cas(cas_val):
        return True
    h_tekst = _haal_h_zinnen_uit_rij(row)
    if _heeft_geldige_h_zinnen(h_tekst):
        return True
    if check_cmr_status(h_tekst, row.get("CMR", "")):
        return True
    return False


def extraheer_engelse_zoektermen(naam_en, sta_basisnaam_toe: bool = True) -> list[str]:
    """
    Geeft de geldige Engelse zoektermen terug voor een `SORTEERNAAM EN`-waarde:
    1) De opgeschoonde volledige naam (indien > 2 tekens).
    2) Eventuele veilige basisnaam vóór `,`, ` with ` of een los achtervoegsel ` glacial`
       (alleen indien `sta_basisnaam_toe=True`, >= 5 tekens, gebalanceerde haakjes en niet in de stopwoordenlijst).
    """
    schoon = schoon_stofnaam(naam_en)
    if len(schoon) <= 2:
        return []

    termen: list[str] = [schoon]
    if not sta_basisnaam_toe:
        return termen

    gezien_lower: set[str] = {schoon.lower()}

    kandidaten: list[str] = []

    # Basisnaam vóór komma gevolgd door witruimte of aan het einde (vermijdt locanten zoals '1,2-dichloor...')
    if re.search(r",\s+|,$", schoon):
        kandidaten.append(re.split(r",\s+|,$", schoon, maxsplit=1)[0].strip())

    # Basisnaam vóór ' with ' (case-insensitive)
    if re.search(r"\s+with\s+", schoon, flags=re.IGNORECASE):
        kandidaten.append(re.split(r"\s+with\s+", schoon, maxsplit=1, flags=re.IGNORECASE)[0].strip())

    # Los achtervoegsel ' glacial' aan het einde (ook na eventuele komma-strip)
    uitbreiding: list[str] = []
    for cand in [schoon] + kandidaten:
        zonder_glacial = re.sub(r"\s+glacial$", "", cand, flags=re.IGNORECASE).strip()
        if zonder_glacial and zonder_glacial.lower() != cand.lower():
            uitbreiding.append(zonder_glacial)
    kandidaten.extend(uitbreiding)

    for basis in kandidaten:
        basis_clean = basis.strip(" ,;:-–—")
        basis_lower = basis_clean.lower()
        if (
            len(basis_clean) >= 5
            and basis_lower not in gezien_lower
            and basis_lower not in _ENGELSE_BASISNAAM_STOPWOORDEN
            and _heeft_gebalanceerde_haakjes(basis_clean)
            and any(ch.isalpha() for ch in basis_clean)
        ):
            gezien_lower.add(basis_lower)
            termen.append(basis_clean)

    return termen


def extract_text_from_pdf(uploaded_file):
    text = ""
    try:
        if hasattr(uploaded_file, "seek"):
            try:
                uploaded_file.seek(0)
            except Exception:
                pass
        pdf_reader = PdfReader(uploaded_file)
        for page in pdf_reader.pages:
            page_text = page.extract_text()
            if page_text:
                text += page_text + "\n"
    except Exception:
        pass
    return text


def _bouw_gecombineerd_df(df_chemicalien: Optional[pd.DataFrame], extra_handmatige_dict: dict) -> pd.DataFrame:
    frames = []
    if df_chemicalien is not None and not df_chemicalien.empty:
        frames.append(df_chemicalien)

    handmatige_rijen = []
    for naam, data in (extra_handmatige_dict or {}).items():
        if not isinstance(data, dict):
            continue
        rij = dict(data)
        rij["SORTEERNAAM NL"] = naam
        rij.setdefault("is_handmatig", True)
        handmatige_rijen.append(rij)

    if handmatige_rijen:
        frames.append(pd.DataFrame(handmatige_rijen))

    if not frames:
        return pd.DataFrame(columns=["SORTEERNAAM NL", "CAS-NUMMER", "H-ZINNEN (TEKST)", "CMR"])
    return pd.concat(frames, ignore_index=True)


def vind_stoffen_in_tekst(
    text,
    df_chemicalien,
    extra_handmatige_dict=None,
    msds_bibliotheek: Optional[dict] = None,
    return_mengsels: bool = False,
):
    if extra_handmatige_dict is None:
        extra_handmatige_dict = {}

    if not text:
        return ([], []) if return_mengsels else []

    tekst_str = str(text)
    df_zoek = _bouw_gecombineerd_df(df_chemicalien, extra_handmatige_dict)

    # 1) Eerst opgeslagen mengsels herkennen + gematchte fragmenten maskeren tegen dubbeltellingen
    herkende_mengsels: list[dict] = []
    geziene_groepen: set[tuple[str, ...]] = set()
    gemaskeerde_chars = list(tekst_str)
    werktekst = tekst_str

    if msds_bibliotheek:
        # Groepeer alle mengsel-kandidaten per genormaliseerde zoekterm
        termen_groepen: dict[str, dict] = {}
        for sleutel, rij in (msds_bibliotheek.get("mengsels") or {}).items():
            productnaam = str(rij.get("productnaam") or "").strip()
            kandidaten_namen = [productnaam, strip_merk_prefix(productnaam)] + parse_synoniemen(
                rij.get("synoniemen")
            )
            gezien_voor_rij: set[str] = set()
            for term in kandidaten_namen:
                term_clean = str(term or "").strip()
                if len(term_clean) < 3:
                    continue
                norm_term = normaliseer_mengsel_zoekterm(term_clean)
                if not norm_term or norm_term in gezien_voor_rij:
                    continue
                gezien_voor_rij.add(norm_term)
                groep = termen_groepen.setdefault(
                    norm_term,
                    {"rep_term": term_clean, "kandidaten": []},
                )
                if len(term_clean) > len(groep["rep_term"]):
                    groep["rep_term"] = term_clean
                groep["kandidaten"].append(rij)

        # Langste zoekterm eerst zodat volledige namen vóór korte synoniemen maskeren
        gesorteerde_groepen = sorted(
            termen_groepen.values(),
            key=lambda g: len(g["rep_term"]),
            reverse=True,
        )

        for groep in gesorteerde_groepen:
            rep_term = groep["rep_term"]
            patroon = bouw_mengsel_regex(rep_term)
            if patroon is None:
                continue
            heeft_match = False
            eerste_match_tekst = None
            for match in patroon.finditer(werktekst):
                heeft_match = True
                if eerste_match_tekst is None:
                    eerste_match_tekst = match.group(0)
                for pos in range(match.start(), match.end()):
                    gemaskeerde_chars[pos] = " "
            if heeft_match:
                werktekst = "".join(gemaskeerde_chars)
                kandidaten = sorteer_mengsel_kandidaten(groep["kandidaten"])
                groep_sleutel = tuple(sorted(str(r.get("sleutel") or "") for r in kandidaten))
                if kandidaten and groep_sleutel not in geziene_groepen:
                    geziene_groepen.add(groep_sleutel)
                    beste = kandidaten[0]
                    herkende_mengsels.append(
                        {
                            "sleutel": str(beste.get("sleutel") or ""),
                            "productnaam": str(beste.get("productnaam") or "").strip(),
                            "gematchte_tekst": eerste_match_tekst or rep_term,
                            "zoekterm": rep_term,
                            "rij": beste,
                            "kandidaten": kandidaten,
                        }
                    )

    # 2) Losse stofnamen (NL + EN + slimme EN-basisnamen) in de overgebleven tekst
    gevonden_stoffen: list[str] = []
    werktekst_lower = werktekst.lower()

    # Bouw koppeling van elke zoekterm -> interne sleutel (SORTEERNAAM NL)
    zoek_koppelingen: list[tuple[str, str]] = []
    geziene_koppelingen: set[tuple[str, str]] = set()

    def _voeg_zoekterm_toe(zoekterm: str, doel_nl: str) -> None:
        term_lower = zoekterm.lower()
        sleutel = (term_lower, doel_nl)
        if sleutel not in geziene_koppelingen:
            geziene_koppelingen.add(sleutel)
            zoek_koppelingen.append((term_lower, doel_nl))

    if df_chemicalien is not None and not df_chemicalien.empty and "SORTEERNAAM NL" in df_chemicalien.columns:
        heeft_en_col = "SORTEERNAAM EN" in df_chemicalien.columns
        cas_col = next((col for col in df_chemicalien.columns if "cas" in col.lower()), "CAS-NUMMER")
        for _, row in df_chemicalien.iterrows():
            nl_naam = schoon_stofnaam(row.get("SORTEERNAAM NL", ""))
            if not nl_naam:
                continue
            if len(nl_naam) > 2:
                _voeg_zoekterm_toe(nl_naam, nl_naam)
                if nl_naam.lower() == "aceton":
                    _voeg_zoekterm_toe("acetone", nl_naam)
            if heeft_en_col:
                sta_basisnaam_toe = _mag_basisnaam_afleiden(row, cas_col=cas_col)
                for en_term in extraheer_engelse_zoektermen(
                    row.get("SORTEERNAAM EN", ""),
                    sta_basisnaam_toe=sta_basisnaam_toe,
                ):
                    _voeg_zoekterm_toe(en_term, nl_naam)

    for naam, data in (extra_handmatige_dict or {}).items():
        nl_naam = schoon_stofnaam(naam)
        if not nl_naam:
            continue
        if len(nl_naam) > 2:
            _voeg_zoekterm_toe(nl_naam, nl_naam)
            if nl_naam.lower() == "aceton":
                _voeg_zoekterm_toe("acetone", nl_naam)
        if isinstance(data, dict):
            sta_basisnaam_toe = _mag_basisnaam_afleiden(data)
            for en_term in extraheer_engelse_zoektermen(
                data.get("SORTEERNAAM EN", ""),
                sta_basisnaam_toe=sta_basisnaam_toe,
            ):
                _voeg_zoekterm_toe(en_term, nl_naam)

    for term_lower, doel_nl in zoek_koppelingen:
        if term_lower not in werktekst_lower:
            continue
        pattern = r"(?<!\w)" + re.escape(term_lower) + r"(?!\w)"
        if re.search(pattern, werktekst_lower):
            gevonden_stoffen.append(doel_nl)

    # 3) Synoniemen van opgeslagen zuivere stoffen (korter dan 3 tekens negeren)
    if msds_bibliotheek:
        zuivere_stoffen = msds_bibliotheek.get("zuivere_stoffen") or {}
        for cas_nummer, synoniem in msds_bibliotheek.get("zuivere_synoniemen") or []:
            syn_clean = str(synoniem or "").strip()
            if len(syn_clean) < 3 or not is_geldig_cas(cas_nummer):
                continue
            syn_patroon = re.compile(r"(?<!\w)" + re.escape(syn_clean) + r"(?!\w)", re.IGNORECASE)
            if syn_patroon.search(werktekst):
                bib_rij = zuivere_stoffen.get(cas_nummer) or {}
                product_hint = str(bib_rij.get("productnaam") or "").strip() or None
                db_match = koppel_component_aan_database(cas_nummer, product_hint, df_zoek)
                if db_match:
                    gevonden_stoffen.append(db_match["sorteernaam"])
                elif product_hint:
                    gevonden_stoffen.append(product_hint)

    # 4) CAS-nummers in tekst koppelen via slimme CAS-ranking (dummy-CAS negeren)
    cas_patroon = r"\b\d{2,7}-\d{2}-\d\b"
    gevonden_cas_in_tekst = set(re.findall(cas_patroon, werktekst))
    for cas in sorted(gevonden_cas_in_tekst):
        cas_clean = cas.strip()
        if not is_geldig_cas(cas_clean):
            continue
        db_match = koppel_component_aan_database(cas_clean, None, df_zoek)
        if db_match:
            gevonden_stoffen.append(db_match["sorteernaam"])

    unieke_stoffen = _ontdubbel_sofos_op_cas(
        list(dict.fromkeys(gevonden_stoffen)),
        df_chemicalien,
        extra_handmatige_dict,
    )
    if return_mengsels:
        return unieke_stoffen, herkende_mengsels
    return unieke_stoffen


def _is_rij_handmatig(row) -> bool:
    if not hasattr(row, "get"):
        return False
    val = row.get("is_handmatig", False)
    if val is None or (not isinstance(val, bool) and pd.isna(val)):
        return False
    if isinstance(val, bool):
        return val
    return str(val).strip().lower() in {"true", "1", "ja", "yes"}


def _is_rij_mengsel(row, mengsel_col: Optional[str]) -> bool:
    if not mengsel_col or not hasattr(row, "get"):
        return False
    val = row.get(mengsel_col, None)
    if val is None or (not isinstance(val, bool) and pd.isna(val)):
        return False
    if isinstance(val, bool):
        return val
    val_str = str(val).strip().lower()
    return "aangevinkt" in val_str or val_str in {"true", "1", "ja", "yes"}


def _score_sofos_rij_compleetheid(row, nl_naam: str, mengsel_col: Optional[str]) -> tuple:
    """
    Rangschikt SOFOS-rijen met hetzelfde geldige CAS-nummer (hoger is completer):
    1) CMR = Aangevinkt (of CMR via H-zinnen)
    2) Meeste unieke H-zinnen
    3) Gevulde tweetalige NL/EN-naam (EN gevuld én verschillend van NL), daarna EN gevuld
    4) Zuivere stof boven mengsel
    5) Kortere naam als stabiele tie-breaker
    """
    h_tekst = _haal_h_zinnen_uit_rij(row)
    aantal_h = len(normaliseer_h_zinnen(h_tekst))
    is_cmr = 1 if check_cmr_status(h_tekst, row.get("CMR", "")) else 0
    en_naam = schoon_stofnaam(row.get("SORTEERNAAM EN", ""))
    heeft_tweetalig = 1 if (en_naam and en_naam.lower() != nl_naam.lower()) else 0
    heeft_en = 1 if en_naam else 0
    is_zuiver = 0 if _is_rij_mengsel(row, mengsel_col) else 1
    return (is_cmr, aantal_h, heeft_tweetalig, heeft_en, is_zuiver, -len(nl_naam))


def _ontdubbel_sofos_op_cas(
    unieke_stoffen: list[str],
    df_chemicalien: Optional[pd.DataFrame],
    extra_handmatige_dict: dict,
) -> list[str]:
    """
    Ontdubbelt gematchte SOFOS-rijen (`is_handmatig` == False) die exact hetzelfde geldige
    CAS-nummer delen tot één (meest complete) SOFOS-rij. Handmatige stoffen uit
    `handmatige_chemicalien` of `extra_handmatige_dict` blijven altijd onaangeroerd behouden.
    """
    if (
        len(unieke_stoffen) <= 1
        or df_chemicalien is None
        or df_chemicalien.empty
        or "SORTEERNAAM NL" not in df_chemicalien.columns
    ):
        return unieke_stoffen

    cas_col = next((col for col in df_chemicalien.columns if "cas" in col.lower()), None)
    if not cas_col:
        return unieke_stoffen

    mengsel_col = next(
        (col for col in df_chemicalien.columns if col.strip().lower() == "is mengsel"),
        None,
    )
    handmatige_namen = {
        schoon_stofnaam(k) for k in (extra_handmatige_dict or {}).keys() if schoon_stofnaam(k)
    }
    gevonden_set = set(unieke_stoffen)

    # Verzamel per gevonden SOFOS-stof de beste rij-metadata (alleen voor niet-handmatige rijen)
    sofos_info: dict[str, tuple[str, tuple]] = {}
    handmatig_in_df: set[str] = set()

    for _, row in df_chemicalien.iterrows():
        nl_naam = schoon_stofnaam(row.get("SORTEERNAAM NL", ""))
        if nl_naam not in gevonden_set:
            continue
        if _is_rij_handmatig(row):
            handmatig_in_df.add(nl_naam)
            continue
        cas_clean = schoon_cas_nummer(row.get(cas_col, ""))
        if not is_geldig_cas(cas_clean):
            continue
        score = _score_sofos_rij_compleetheid(row, nl_naam, mengsel_col)
        bestaande = sofos_info.get(nl_naam)
        if bestaande is None or score > bestaande[1]:
            sofos_info[nl_naam] = (cas_clean, score)

    # Bepaal per geldig CAS-nummer de winnende SOFOS-stof
    beste_per_cas: dict[str, tuple[str, tuple]] = {}
    for stof in unieke_stoffen:
        if stof in handmatige_namen or stof in handmatig_in_df:
            continue
        info = sofos_info.get(stof)
        if info is None:
            continue
        cas_clean, score = info
        huidige_winnaar = beste_per_cas.get(cas_clean)
        if huidige_winnaar is None or score > huidige_winnaar[1]:
            beste_per_cas[cas_clean] = (stof, score)

    # Bouw resultaat met behoud van volgorde (winnaar op plek van eerste SOFOS-match voor dat CAS)
    resultaat: list[str] = []
    geplaatste_cas: set[str] = set()
    for stof in unieke_stoffen:
        if stof in handmatige_namen or stof in handmatig_in_df or stof not in sofos_info:
            resultaat.append(stof)
            continue
        cas_clean, _ = sofos_info[stof]
        if cas_clean in geplaatste_cas:
            continue
        winnaar_stof, _ = beste_per_cas[cas_clean]
        geplaatste_cas.add(cas_clean)
        resultaat.append(winnaar_stof)

    return resultaat
