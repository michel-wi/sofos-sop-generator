import re
from typing import Optional

import pandas as pd
import PyPDF2

from modules.msds_bibliotheek import (
    bouw_mengsel_regex,
    is_geldig_cas,
    parse_synoniemen,
    strip_merk_prefix,
)
from modules.msds_reader import koppel_component_aan_database


def extract_text_from_pdf(uploaded_file):
    text = ""
    try:
        pdf_reader = PyPDF2.PdfReader(uploaded_file)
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
    geziene_mengsels: set[str] = set()
    gemaskeerde_chars = list(tekst_str)
    werktekst = tekst_str

    if msds_bibliotheek:
        mengsel_termen: list[tuple[str, str, dict]] = []
        for sleutel, rij in (msds_bibliotheek.get("mengsels") or {}).items():
            productnaam = str(rij.get("productnaam") or "").strip()
            kandidaten = [productnaam, strip_merk_prefix(productnaam)] + parse_synoniemen(
                rij.get("synoniemen")
            )
            gezien_voor_rij: set[str] = set()
            for term in kandidaten:
                term_clean = str(term or "").strip()
                if len(term_clean) < 3:
                    continue
                term_key = term_clean.lower()
                if term_key not in gezien_voor_rij:
                    gezien_voor_rij.add(term_key)
                    mengsel_termen.append((term_clean, sleutel, rij))

        # Langste zoekterm eerst zodat volledige namen vóór korte synoniemen maskeren
        mengsel_termen.sort(key=lambda item: len(item[0]), reverse=True)

        for term, sleutel, rij in mengsel_termen:
            patroon = bouw_mengsel_regex(term)
            if patroon is None:
                continue
            heeft_match = False
            for match in patroon.finditer(werktekst):
                heeft_match = True
                if sleutel not in geziene_mengsels:
                    geziene_mengsels.add(sleutel)
                    herkende_mengsels.append(
                        {
                            "sleutel": sleutel,
                            "productnaam": str(rij.get("productnaam") or "").strip(),
                            "gematchte_tekst": match.group(0),
                            "zoekterm": term,
                            "rij": rij,
                        }
                    )
                for pos in range(match.start(), match.end()):
                    gemaskeerde_chars[pos] = " "
            if heeft_match:
                werktekst = "".join(gemaskeerde_chars)

    # 2) Losse stofnamen in de (na mengsel-maskering) overgebleven tekst
    gevonden_stoffen: list[str] = []
    werktekst_lower = werktekst.lower()

    alle_stofnamen: list[str] = []
    if df_chemicalien is not None and not df_chemicalien.empty and "SORTEERNAAM NL" in df_chemicalien.columns:
        alle_stofnamen.extend(df_chemicalien["SORTEERNAAM NL"].dropna().unique().tolist())
    alle_stofnamen.extend(list(extra_handmatige_dict.keys()))

    for stof in alle_stofnamen:
        stof_str = str(stof).strip()
        if len(stof_str) > 2:
            pattern = r"(?<!\w)" + re.escape(stof_str.lower()) + r"(?!\w)"
            if re.search(pattern, werktekst_lower):
                gevonden_stoffen.append(stof_str)
            elif stof_str.lower() == "aceton" and re.search(r"(?<!\w)acetone(?!\w)", werktekst_lower):
                gevonden_stoffen.append(stof_str)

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

    unieke_stoffen = list(dict.fromkeys(gevonden_stoffen))
    if return_mengsels:
        return unieke_stoffen, herkende_mengsels
    return unieke_stoffen
