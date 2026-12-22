import os
import re
from typing import Literal, Optional

import pandas as pd
import streamlit as st
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from modules.afval import is_geldig_cas, schoon_cas_nummer
from modules.berekeningen import check_cmr_status, extraheer_cmr_codes
from modules.database import schoon_stofnaam

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
GEMINI_MODEL = DEFAULT_GEMINI_MODEL

_H_CODE_REGEX = re.compile(r"\b(?:EU)?H\d{3}[A-Za-z]*\b", re.IGNORECASE)
_NUMMER_REGEX = re.compile(r"[-+]?\d+(?:[.,]\d+)?")

_DRUK_FACTOREN_NAAR_HPA: dict[str, float] = {
    "hpa": 1.0,
    "mbar": 1.0,
    "pa": 0.01,
    "kpa": 10.0,
    "mpa": 10000.0,
    "mmhg": 1.33322,
    "torr": 1.33322,
    "bar": 1000.0,
    "atm": 1013.25,
    "psi": 68.9476,
}

SDS_EXTRACTION_PROMPT = """
Je bent een expert in chemische veiligheid en Veiligheidsinformatiebladen (SDS/MSDS/VIB), zowel Europese (NL/EN CLP) als Amerikaanse (US OSHA 29 CFR 1910.1200).
Analyseer het bijgevoegde SDS-PDF-document zorgvuldig (inclusief alle tabellen) en extraheer de gegevens strikt volgens het JSON-schema:

1. Rubriek / Section 1:
   - productnaam: de officiële productnaam of stofnaam.
   - leverancier: naam van de fabrikant of leverancier (bijv. "Carl Roth" of "Fisher Scientific"), of null indien onbekend.
   - catalogusnummer: catalogus- of artikelnummer (bijv. "A156" of "AC327110000"), of null indien onbekend.
   - voorgestelde_synoniemen: voor mengsels/kits vul je hier de schone merkvrije naam én gebruikelijke Nederlandse/Engelse variant in (bijv. voor "ROTI®-Phenol/Chloroform/Isoamyl alcohol": ["Phenol/Chloroform/Isoamyl alcohol", "fenol/chloroform/isoamylalcohol"]). Gebruik GEEN losse generieke termen (zoals "buffer" of "oplossing") en GEEN afkortingen korter dan 3 tekens. Standaard een lege lijst [].
2. Rubriek / Section 2 (Gevarenidentificatie / Hazards identification):
   - h_zinnen: lijst van alle CLP/GHS H-codes voor het gehele product (zoals "H225", "H301", "H350i", "H360FD", "H362"). Alleen H-codes, geen P-codes.
   - BELANGRIJK voor Amerikaanse US OSHA SDS'en (29 CFR 1910.1200): als expliciete Hxxx-codes ontbreken in Rubriek 2 maar er wel officiële GHS Hazard Statements in tekst staan, vertaal die dan naar de exacte standaard GHS/CLP H-codes en zet h_zinnen_afgeleid_uit_tekst op true (anders false). Split gecombineerde zinnen op naar alle afzonderlijke H-codes. Voorbeelden:
     * "May cause cancer" -> "H350"; "Suspected of causing cancer" -> "H351"
     * "May cause genetic defects" -> "H340"; "Suspected of causing genetic defects" -> "H341"
     * "May damage the unborn child" -> "H360D"; "May damage fertility" -> "H360F"; "May damage fertility or the unborn child" -> "H360"
     * "Suspected of damaging the unborn child" -> "H361d"; "Suspected of damaging fertility" -> "H361f"; "May cause harm to breast-fed children" -> "H362"
     * "Causes severe skin burns and eye damage" -> "H314"
     * "Toxic if swallowed" -> "H301"; "Toxic in contact with skin" -> "H311"; "Toxic if inhaled" -> "H331" (bijv. "Toxic if swallowed, in contact with skin or if inhaled" -> ["H301", "H311", "H331"])
     * "Harmful if swallowed" -> "H302"; "Harmful in contact with skin" -> "H312"; "Harmful if inhaled" -> "H332"
     * "Causes skin irritation" -> "H315"; "Causes serious eye damage" -> "H318"; "Causes serious eye irritation" -> "H319"
     * "May cause respiratory irritation" -> "H335"; "May cause drowsiness or dizziness" -> "H336"
     * "Causes damage to organs through prolonged or repeated exposure" -> "H372"; "May cause damage to organs through prolonged or repeated exposure" -> "H373"
     * "Extremely flammable liquid and vapor" -> "H224"; "Highly flammable liquid and vapor" -> "H225"; "Flammable liquid and vapor" -> "H226"
   - h_zinnen_afgeleid_uit_tekst: true wanneer H-codes zijn afgeleid uit US OSHA/GHS-tekst zonder letterlijke Hxxx-codes in Rubriek 2, anders false.
3. Rubriek / Section 3 (Samenstelling / Composition):
   - type_product: "zuivere_stof" als het om één stof gaat (Rubriek 3.1), of "mengsel" als het om een mengsel gaat (Rubriek 3.2).
   - cas_nummer: bij een zuivere stof het hoofd-CAS-nummer (bijv. "67-56-1"); bij een mengsel null/leeg tenzij er één specifiek product-CAS is vermeld.
   - componenten: bij een mengsel alle gevaarlijke ingrediënten/componenten uit de tabel in Rubriek 3.2 (bij een zuivere stof optioneel of met concentratie 100.0):
     * naam: naam van de component. Laat interne ERP- of grondstofvoorvoegsels (zoals "RM,", "RM-", "RAW MATERIAL,") vóór chemische namen in Rubriek 3 weg en geef alleen de zuivere chemische naam terug.
     * cas_nummer: CAS-nummer (indien vermeld)
     * concentratie_tekst: originele concentratietekst uit de tabel, bijv. ">= 30 - < 50%"
     * concentratie_pct: float met de worst-case bovengrens van het concentratiebereik (bijv. 50.0 bij ">= 30 - < 50%", 100.0 bij zuivere stof)
     * h_zinnen: eigen H-codes van deze specifieke component uit Rubriek 3 (zoals ["H302", "H351"]). Vertaal ook hier GHS-tekst naar H-codes als letterlijke codes ontbreken.
4. Rubriek / Section 8 (Blootstelling / Exposure controls):
   - oel_mg_m3: beroepsmatige blootstellingslimiet (TWA / TGG 8 uur) in mg/m³ indien direct beschikbaar (anders null).
5. Rubriek / Section 9 (Fysische en chemische eigenschappen / Physical and chemical properties):
   - is_vast: true als de aggregatietoestand bij 20 °C vast is (poeder, kristallen, granulaat, pasta), false als het een vloeistof, oplossing of gas is.
   - dampspanning_hpa: dampdruk bij kamertemperatuur (~20-25 °C), ALTIJD omgerekend naar hPa:
     * Pa -> deel door 100
     * kPa -> vermenigvuldig met 10
     * mbar -> zelfde waarde (1 mbar = 1 hPa)
     * mmHg of Torr -> vermenigvuldig met 1.33322
     * bar -> vermenigvuldig met 1000
     * Geef null als geen betrouwbare dampdruk bij ~20-25 °C vermeld staat.
   - vlampunt_c: vlampunt in °C (reken °F om naar °C via (F - 32) * 5 / 9), of null als niet van toepassing / niet vermeld.
6. Koptekst / Rubriek 16:
   - revisiedatum: revisiedatum van het veiligheidsinformatieblad (bij voorkeur als YYYY-MM-DD, bijv. "2025-12-19"), of null indien niet vermeld.
""".strip()


class SdsComponent(BaseModel):
    naam: str
    cas_nummer: Optional[str] = None
    concentratie_tekst: Optional[str] = None
    concentratie_pct: float = 100.0
    h_zinnen: list[str] = Field(default_factory=list)
    is_cmr: bool = False
    is_zzs: bool = False
    bron_mengsel: Optional[str] = None
    sds_originele_naam: Optional[str] = None


class SdsAnalyseResultaat(BaseModel):
    productnaam: str
    type_product: Literal["zuivere_stof", "mengsel"]
    cas_nummer: Optional[str] = None
    h_zinnen: list[str] = Field(default_factory=list)
    h_zinnen_afgeleid_uit_tekst: bool = False
    is_vast: bool = False
    dampspanning_hpa: Optional[float] = None
    vlampunt_c: Optional[float] = None
    oel_mg_m3: Optional[float] = None
    leverancier: Optional[str] = None
    catalogusnummer: Optional[str] = None
    revisiedatum: Optional[str] = None
    voorgestelde_synoniemen: list[str] = Field(default_factory=list)
    componenten: list[SdsComponent] = Field(default_factory=list)


_GENERIEKE_SYNONIEM_TERMEN = {
    "buffer",
    "oplossing",
    "solution",
    "mix",
    "kit",
    "reagent",
    "reagens",
    "mengsel",
    "mixture",
    "set",
    "system",
    "assay",
    "diluent",
}


def _schoon_optionele_tekst(waarde: Optional[str]) -> Optional[str]:
    if waarde is None:
        return None
    schoon = str(waarde).strip()
    if not schoon or schoon.lower() in {"nan", "none", "null", "n/a", "n.v.t.", "-", "onbekend"}:
        return None
    return schoon


_ERP_VOORVOEGSEL_REGEX = re.compile(
    r"^\s*(?:RAW\s+MATERIAL(?:\s*[,:\-–—]+\s*|\s+)|RM(?:\s*[,:\-–—]+\s*|\s+))",
    re.IGNORECASE,
)


def schoon_componentnaam_op(naam: Optional[str]) -> str:
    """
    Stript bekende interne ERP-/leveranciersvoorvoegsels aan het begin van een componentnaam
    (zoals 'RM,', 'RM-', 'RM:', 'RM ', 'RAW MATERIAL,', 'RAW MATERIAL:', 'RAW MATERIAL -'),
    zonder ooit echte chemische locanten/prefixen (zoals N,N-, 1,2-, 1,3-, 2,4-, O-, p-, m-,
    (R)-, (S)-, D-, L-, cis-, trans-) aan te raken.
    """
    if naam is None or (not isinstance(naam, str) and pd.isna(naam)):
        return ""
    tekst = str(naam).strip()
    if not tekst:
        return ""

    while True:
        nieuw = _ERP_VOORVOEGSEL_REGEX.sub("", tekst, count=1).strip()
        if nieuw == tekst or not nieuw:
            break
        tekst = nieuw

    return tekst.strip(" ,;:")


def _schoon_voorgestelde_synoniemen(synoniemen) -> list[str]:
    if not synoniemen:
        return []
    if isinstance(synoniemen, str):
        kandidaten = [
            deel.strip().strip(",").strip()
            for deel in re.split(r"[;\r\n]+|,\s+|(?<=\w{3}),(?=[A-Za-z]{2})", synoniemen.strip())
        ]
    else:
        kandidaten = [str(item).strip().strip(",").strip() for item in synoniemen if item is not None]

    resultaat: list[str] = []
    gezien: set[str] = set()
    for term in kandidaten:
        if len(term) < 3:
            continue
        term_lower = term.lower()
        if term_lower in _GENERIEKE_SYNONIEM_TERMEN:
            continue
        if term_lower not in gezien:
            gezien.add(term_lower)
            resultaat.append(term)
    return resultaat


def _schoon_cas_optioneel(cas: Optional[str]) -> Optional[str]:
    if cas is None:
        return None
    schoon = schoon_cas_nummer(cas)
    if not schoon or schoon.lower() in {"nan", "none", "null", "n/a", "n.v.t.", "-", "onbekend"}:
        return None
    return schoon


def normaliseer_h_zinnen(h_zinnen) -> list[str]:
    """Extraheert genormaliseerde H-codes (bijv. H225, H350i, H360FD, H362) met behoud van volgorde."""
    if h_zinnen is None:
        return []
    if isinstance(h_zinnen, (list, tuple, set)):
        tekst = " ".join(str(item) for item in h_zinnen if item is not None and not pd.isna(item))
    else:
        if pd.isna(h_zinnen):
            return []
        tekst = str(h_zinnen)

    if not tekst.strip() or tekst.strip().lower() == "geen":
        return []

    resultaat: list[str] = []
    gezien: set[str] = set()
    for match in _H_CODE_REGEX.findall(tekst):
        raw_code = match.strip()
        if raw_code.upper().startswith("EUH"):
            code = "EUH" + raw_code[3:]
        else:
            code = "H" + raw_code[1:]
        sleutel = code.upper()
        if sleutel not in gezien:
            gezien.add(sleutel)
            resultaat.append(code)
    return resultaat


def bereken_worst_case_concentratie(concentratie_tekst: Optional[str], fallback: float = 100.0) -> float:
    """Berekent de worst-case bovengrens (0..100%) uit een concentratiebereik zoals '>= 30 - < 50%'."""
    if concentratie_tekst is None or (not isinstance(concentratie_tekst, str) and pd.isna(concentratie_tekst)):
        return max(0.0, min(100.0, float(fallback)))

    tekst = str(concentratie_tekst).strip()
    if not tekst:
        return max(0.0, min(100.0, float(fallback)))

    genormaliseerd = tekst.replace(",", ".")
    getallen = [float(x) for x in _NUMMER_REGEX.findall(genormaliseerd)]
    if not getallen:
        return max(0.0, min(100.0, float(fallback)))

    if len(getallen) >= 2:
        waarde = max(getallen)
    else:
        enkele = getallen[0]
        # Alleen een ondergrens (bijv. ">= 99%" of "> 90%") betekent worst-case tot 100%.
        if re.match(r"^\s*(?:>=|>|≥)", genormaliseerd):
            waarde = 100.0
        else:
            waarde = enkele

    return max(0.0, min(100.0, float(waarde)))


def converteer_dampspanning_naar_hpa(waarde: float, eenheid: str) -> float:
    """Converteert een dampdrukwaarde vanuit Pa, hPa, kPa, mbar, mmHg, Torr, bar, atm of psi naar hPa."""
    eenheid_norm = str(eenheid).strip().lower().replace(" ", "")
    if eenheid_norm not in _DRUK_FACTOREN_NAAR_HPA:
        raise ValueError(f"Onbekende dampdrukeenheid: {eenheid}")
    return float(waarde) * _DRUK_FACTOREN_NAAR_HPA[eenheid_norm]


def _normaliseer_resultaat(res: SdsAnalyseResultaat) -> SdsAnalyseResultaat:
    top_h = normaliseer_h_zinnen(res.h_zinnen)
    top_cas = _schoon_cas_optioneel(res.cas_nummer)

    genorm_componenten: list[SdsComponent] = []
    for comp in res.componenten:
        comp_h = normaliseer_h_zinnen(comp.h_zinnen)
        comp_cas = _schoon_cas_optioneel(comp.cas_nummer)
        pct = comp.concentratie_pct
        if pct is None or (isinstance(pct, float) and pd.isna(pct)):
            pct = bereken_worst_case_concentratie(comp.concentratie_tekst, fallback=100.0)
        else:
            pct_val = float(pct)
            if comp.concentratie_tekst and pct_val <= 0.0:
                pct = bereken_worst_case_concentratie(comp.concentratie_tekst, fallback=100.0)
            else:
                pct = max(0.0, min(100.0, pct_val))

        ruwe_comp_naam = comp.naam.strip()
        schone_comp_naam = schoon_componentnaam_op(ruwe_comp_naam) or ruwe_comp_naam
        orig_comp_naam = comp.sds_originele_naam
        if not orig_comp_naam and schone_comp_naam != ruwe_comp_naam:
            orig_comp_naam = ruwe_comp_naam

        genorm_componenten.append(
            SdsComponent(
                naam=schone_comp_naam,
                cas_nummer=comp_cas,
                concentratie_tekst=comp.concentratie_tekst.strip() if comp.concentratie_tekst else None,
                concentratie_pct=pct,
                h_zinnen=comp_h,
                is_cmr=bool(comp.is_cmr),
                is_zzs=bool(comp.is_zzs),
                bron_mengsel=comp.bron_mengsel,
                sds_originele_naam=orig_comp_naam,
            )
        )

    if res.type_product == "zuivere_stof" and genorm_componenten:
        for comp in genorm_componenten:
            if comp.concentratie_pct == 0.0 and not comp.concentratie_tekst:
                comp.concentratie_pct = 100.0

    damp_hpa = float(res.dampspanning_hpa) if res.dampspanning_hpa is not None else None
    if damp_hpa is not None and damp_hpa < 0:
        damp_hpa = None

    vlampunt = float(res.vlampunt_c) if res.vlampunt_c is not None else None
    oel = float(res.oel_mg_m3) if res.oel_mg_m3 is not None else None

    return SdsAnalyseResultaat(
        productnaam=res.productnaam.strip(),
        type_product=res.type_product,
        cas_nummer=top_cas,
        h_zinnen=top_h,
        h_zinnen_afgeleid_uit_tekst=bool(res.h_zinnen_afgeleid_uit_tekst),
        is_vast=bool(res.is_vast),
        dampspanning_hpa=damp_hpa,
        vlampunt_c=vlampunt,
        oel_mg_m3=oel,
        leverancier=_schoon_optionele_tekst(res.leverancier),
        catalogusnummer=_schoon_optionele_tekst(res.catalogusnummer),
        revisiedatum=_schoon_optionele_tekst(res.revisiedatum),
        voorgestelde_synoniemen=_schoon_voorgestelde_synoniemen(res.voorgestelde_synoniemen),
        componenten=genorm_componenten,
    )


def haal_gemini_api_key() -> str:
    """Leest GEMINI_API_KEY uit st.secrets met fallback naar de omgevingsvariabele GEMINI_API_KEY."""
    api_key = None
    try:
        api_key = st.secrets.get("GEMINI_API_KEY")
    except Exception:
        api_key = None

    if not api_key:
        api_key = os.environ.get("GEMINI_API_KEY")

    if not api_key or not str(api_key).strip():
        raise ValueError(
            "GEMINI_API_KEY ontbreekt. Voeg GEMINI_API_KEY toe aan .streamlit/secrets.toml "
            "of stel de omgevingsvariabele GEMINI_API_KEY in."
        )
    return str(api_key).strip()


def haal_gemini_model() -> str:
    """Leest optioneel GEMINI_MODEL uit st.secrets of omgevingsvariabele, met fallback naar gemini-3.5-flash-lite."""
    model_naam = None
    try:
        model_naam = st.secrets.get("GEMINI_MODEL")
    except Exception:
        model_naam = None

    if not model_naam:
        model_naam = os.environ.get("GEMINI_MODEL")

    if model_naam and str(model_naam).strip():
        return str(model_naam).strip()
    return GEMINI_MODEL


def analyseer_sds_pdf(
    pdf_bytes: bytes,
    api_key: Optional[str] = None,
    client=None,
    model: Optional[str] = None,
) -> SdsAnalyseResultaat:
    """Stuurt SDS-PDF-bytes rechtstreeks naar Gemini en geeft gestructureerde SDS-data terug."""
    if not pdf_bytes:
        raise ValueError("Het geüploade PDF-bestand is leeg.")

    if client is None:
        sleutel = api_key.strip() if api_key and api_key.strip() else haal_gemini_api_key()
        client = genai.Client(api_key=sleutel)

    gekozen_model = model.strip() if model and model.strip() else haal_gemini_model()
    pdf_part = types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf")
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=SdsAnalyseResultaat,
        temperature=0.0,
    )

    response = client.models.generate_content(
        model=gekozen_model,
        contents=[pdf_part, SDS_EXTRACTION_PROMPT],
        config=config,
    )

    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, SdsAnalyseResultaat):
        return _normaliseer_resultaat(parsed)
    if isinstance(parsed, dict):
        return _normaliseer_resultaat(SdsAnalyseResultaat.model_validate(parsed))

    raw_text = getattr(response, "text", None)
    if raw_text:
        return _normaliseer_resultaat(SdsAnalyseResultaat.model_validate_json(raw_text))

    raise ValueError("Gemini gaf geen geldig gestructureerd SDS-resultaat terug.")


def merge_sofos_met_sds(sofos_h_zinnen, sofos_is_cmr, sds_h_zinnen) -> dict:
    """
    Voegt SDS H-zinnen en CMR-detectie veilig en additief toe boven op SOFOS-gegevens.
    Bestaande SOFOS H-zinnen worden nooit verwijderd en een SOFOS CMR-vinkje gaat nooit uit.
    """
    sofos_codes = normaliseer_h_zinnen(sofos_h_zinnen)
    sds_codes = normaliseer_h_zinnen(sds_h_zinnen)

    sofos_upper = {c.upper() for c in sofos_codes}
    sds_upper = {c.upper() for c in sds_codes}

    toegevoegde_h_zinnen = [c for c in sds_codes if c.upper() not in sofos_upper]
    gecombineerde_h_zinnen = sofos_codes + toegevoegde_h_zinnen
    alleen_in_sofos_h_zinnen = [c for c in sofos_codes if c.upper() not in sds_upper]

    sofos_heeft_cmr = check_cmr_status(sofos_codes, sofos_is_cmr)
    sds_heeft_cmr = bool(extraheer_cmr_codes(sds_codes))

    is_cmr = bool(sofos_heeft_cmr or sds_heeft_cmr)
    cmr_nieuw_door_sds = (not sofos_heeft_cmr) and sds_heeft_cmr
    cmr_alleen_in_sofos = sofos_heeft_cmr and (not sds_heeft_cmr)
    heeft_sofos_behouden_melding = bool(alleen_in_sofos_h_zinnen or cmr_alleen_in_sofos)

    if isinstance(sofos_h_zinnen, str) and sofos_h_zinnen.strip() and sofos_h_zinnen.strip().lower() != "geen":
        basis_tekst = sofos_h_zinnen.strip()
        if toegevoegde_h_zinnen:
            h_zinnen_tekst = f"{basis_tekst}, {', '.join(toegevoegde_h_zinnen)}"
        else:
            h_zinnen_tekst = basis_tekst
    else:
        h_zinnen_tekst = ", ".join(gecombineerde_h_zinnen) if gecombineerde_h_zinnen else "Geen"

    return {
        "gecombineerde_h_zinnen": gecombineerde_h_zinnen,
        "h_zinnen_tekst": h_zinnen_tekst,
        "toegevoegde_h_zinnen": toegevoegde_h_zinnen,
        "alleen_in_sofos_h_zinnen": alleen_in_sofos_h_zinnen,
        "is_cmr": is_cmr,
        "sofos_heeft_cmr": sofos_heeft_cmr,
        "sds_heeft_cmr": sds_heeft_cmr,
        "cmr_nieuw_door_sds": cmr_nieuw_door_sds,
        "cmr_alleen_in_sofos": cmr_alleen_in_sofos,
        "heeft_sofos_behouden_melding": heeft_sofos_behouden_melding,
    }


def _haal_h_zinnen_uit_row(row) -> str:
    h_val = row.get("H-ZINNEN (TEKST", None)
    if h_val is None or pd.isna(h_val) or str(h_val).strip() in ("", "Geen"):
        h_val = row.get("H-ZINNEN (TEKST)", "Geen")
    if h_val is None or pd.isna(h_val) or str(h_val).strip() == "":
        return "Geen"
    return str(h_val).strip()


_KIT_MENGSEL_WOORDEN = (
    "kit",
    "buffer",
    "solution",
    "oplossing",
    "mix",
    "assay",
    "diluent",
    "reagent",
    "set",
    "system",
)
_KIT_MENGSEL_REGEX = re.compile(
    r"\b(?:" + "|".join(_KIT_MENGSEL_WOORDEN) + r")\b",
    re.IGNORECASE,
)


def _normaliseer_stofnaam_vergelijking(naam: Optional[str]) -> str:
    """Eenvoudige EN/NL-normalisatie voor naamvergelijking (ph->f, th->t, c->k)."""
    if not naam:
        return ""
    tekst = str(naam).strip().lower()
    tekst = tekst.replace("ph", "f").replace("th", "t").replace("c", "k")
    tekst = re.sub(r"[^a-z0-9]+", "", tekst)
    return tekst


def _is_mengsel_rij(row, mengsel_col: Optional[str]) -> bool:
    if not mengsel_col:
        return False
    val = row.get(mengsel_col, None)
    if val is None or (not isinstance(val, bool) and pd.isna(val)):
        return False
    if isinstance(val, bool):
        return val
    val_str = str(val).strip().lower()
    return "aangevinkt" in val_str or val_str in {"true", "1", "ja", "yes"}


def _bereken_kandidaat_score(
    row,
    sds_naam: Optional[str],
    mengsel_col: Optional[str],
) -> tuple[int, int, int, str]:
    """
    Berekent een sorteersleutel voor SOFOS-kandidaten (lager is beter via -score):
    1) Sterke voorkeur voor zuivere stoffen (IS MENGSEL != Aangevinkt)
    2) Strafpunten voor kit-/mengselnamen
    3) Bonuspunten op basis van naamovereenkomst (incl. EN/NL ph->f, th->t, c->k)
    4) Kortste stofnaam als tie-breaker
    """
    sorteernaam = schoon_stofnaam(row.get("SORTEERNAAM NL", ""))
    sorteernaam_en = schoon_stofnaam(row.get("SORTEERNAAM EN", ""))
    orig_name = schoon_stofnaam(row.get("original_name", ""))
    is_handmatig = 1 if bool(row.get("is_handmatig", False)) else 0

    score = 0

    # 1) IS MENGSEL-kolom
    if mengsel_col:
        if _is_mengsel_rij(row, mengsel_col):
            score -= 100
        else:
            score += 100

    # 2) Strafpunten voor kit-/mengselnamen
    kit_hits = set(m.lower() for m in _KIT_MENGSEL_REGEX.findall(sorteernaam))
    if kit_hits:
        score -= 50 + (len(kit_hits) - 1) * 15

    # 3) Bonuspunten op naamovereenkomst (NL, EN en original_name)
    sds_raw = str(sds_naam or "").strip().lower()
    sds_norm = _normaliseer_stofnaam_vergelijking(sds_naam)
    db_raw = sorteernaam.lower()
    db_en_raw = sorteernaam_en.lower()
    db_norm = _normaliseer_stofnaam_vergelijking(sorteernaam)
    db_en_norm = _normaliseer_stofnaam_vergelijking(sorteernaam_en)
    orig_norm = _normaliseer_stofnaam_vergelijking(orig_name)

    if sds_raw:
        if (
            db_raw == sds_raw
            or (db_en_raw and db_en_raw == sds_raw)
            or (orig_name and orig_name.lower() == sds_raw)
        ):
            score += 65
        elif sds_norm and (
            db_norm == sds_norm
            or (db_en_norm and db_en_norm == sds_norm)
            or (orig_norm and orig_norm == sds_norm)
        ):
            score += 60
        elif sds_norm and len(sds_norm) >= 4 and (
            sds_norm in db_norm
            or (db_norm and db_norm in sds_norm)
            or (db_en_norm and (sds_norm in db_en_norm or db_en_norm in sds_norm))
        ):
            score += 25
        else:
            sds_tokens = {
                _normaliseer_stofnaam_vergelijking(t)
                for t in re.split(r"[^A-Za-z0-9]+", sds_raw)
                if len(t) >= 3
            }
            db_tokens = {
                _normaliseer_stofnaam_vergelijking(t)
                for t in re.split(r"[^A-Za-z0-9]+", f"{db_raw} {db_en_raw}")
                if len(t) >= 3
            }
            overlap = len((sds_tokens & db_tokens) - {""})
            if overlap:
                score += min(20, overlap * 10)

    # 4) Tie-breakers: hoogste score eerst (-score), dan kortste naam, dan SOFOS boven handmatig
    return (-score, len(sorteernaam), is_handmatig, db_raw)


def _maak_db_match_dict(row, cas_col: str, match_type: str, mengsel_col: Optional[str] = None) -> dict:
    sorteernaam = schoon_stofnaam(row.get("SORTEERNAAM NL", ""))
    sorteernaam_en = schoon_stofnaam(row.get("SORTEERNAAM EN", ""))
    cas_val = schoon_cas_nummer(row.get(cas_col, ""))
    h_zinnen = _haal_h_zinnen_uit_row(row)
    cmr_raw = row.get("CMR", "")
    is_handmatig = bool(row.get("is_handmatig", False))
    return {
        "sorteernaam": sorteernaam,
        "sorteernaam_en": sorteernaam_en,
        "cas_nummer": cas_val,
        "h_zinnen": h_zinnen,
        "cmr": cmr_raw,
        "is_cmr": check_cmr_status(h_zinnen, cmr_raw),
        "is_handmatig": is_handmatig,
        "is_mengsel": _is_mengsel_rij(row, mengsel_col),
        "match_type": match_type,
    }


def zoek_database_kandidaten(
    cas_nummer: Optional[str],
    naam: Optional[str],
    df_stoffen: pd.DataFrame,
) -> list[dict]:
    """
    Zoekt alle bijpassende SOFOS-kandidaten (primair op exact CAS-nummer, secundair op naam)
    en rangschikt ze van beste (zuivere stof / beste naamovereenkomst) naar minst passend.
    """
    if df_stoffen is None or df_stoffen.empty:
        return []

    cas_col = next((col for col in df_stoffen.columns if "cas" in col.lower()), "CAS-NUMMER")
    mengsel_col = next((col for col in df_stoffen.columns if col.strip().lower() == "is mengsel"), None)
    cas_clean = schoon_cas_nummer(cas_nummer)

    matches: list[tuple[tuple[int, int, int, str], dict]] = []

    # 1. Primaire match op exact geldig CAS-nummer
    if is_geldig_cas(cas_clean) and cas_col in df_stoffen.columns:
        for _, row in df_stoffen.iterrows():
            row_cas = schoon_cas_nummer(row.get(cas_col, ""))
            if row_cas == cas_clean:
                sleutel = _bereken_kandidaat_score(row, naam, mengsel_col)
                matches.append((sleutel, _maak_db_match_dict(row, cas_col, "cas", mengsel_col)))

    # 2. Secundaire match op naam (exact of EN/NL-genormaliseerd op SORTEERNAAM NL, SORTEERNAAM EN / original_name)
    if not matches:
        naam_opgeschoond = schoon_componentnaam_op(naam) or str(naam or "")
        naam_clean = schoon_stofnaam(naam_opgeschoond).lower()
        naam_norm = _normaliseer_stofnaam_vergelijking(naam_clean)
        if naam_clean:
            for _, row in df_stoffen.iterrows():
                sorteernaam = schoon_stofnaam(row.get("SORTEERNAAM NL", ""))
                if not sorteernaam:
                    continue
                sorteernaam_en = schoon_stofnaam(row.get("SORTEERNAAM EN", ""))
                orig_name = schoon_stofnaam(row.get("original_name", ""))

                en_kandidaten: list[str] = []
                if sorteernaam_en:
                    en_kandidaten.append(sorteernaam_en)
                    # Basisnaam vóór ',', ' with ' of los achtervoegsel ' glacial'
                    for basis in (
                        re.split(r",\s+|,$", sorteernaam_en, maxsplit=1)[0].strip()
                        if re.search(r",\s+|,$", sorteernaam_en)
                        else "",
                        re.split(r"\s+with\s+", sorteernaam_en, maxsplit=1, flags=re.IGNORECASE)[0].strip()
                        if re.search(r"\s+with\s+", sorteernaam_en, flags=re.IGNORECASE)
                        else "",
                        re.sub(r"\s+glacial$", "", sorteernaam_en, flags=re.IGNORECASE).strip(),
                    ):
                        if len(basis) >= 5 and basis.lower() != sorteernaam_en.lower():
                            en_kandidaten.append(basis)

                heeft_en_match = any(
                    cand.lower() == naam_clean
                    or (naam_norm and _normaliseer_stofnaam_vergelijking(cand) == naam_norm)
                    for cand in en_kandidaten
                )

                if (
                    sorteernaam.lower() == naam_clean
                    or (orig_name and orig_name.lower() == naam_clean)
                    or (naam_norm and _normaliseer_stofnaam_vergelijking(sorteernaam) == naam_norm)
                    or (naam_norm and orig_name and _normaliseer_stofnaam_vergelijking(orig_name) == naam_norm)
                    or heeft_en_match
                ):
                    sleutel = _bereken_kandidaat_score(row, naam, mengsel_col)
                    matches.append((sleutel, _maak_db_match_dict(row, cas_col, "naam", mengsel_col)))

    if not matches:
        return []

    matches.sort(key=lambda item: item[0])

    # Dedupliceer op sorteernaam met behoud van de hoogst gerankte rij
    uniek: list[dict] = []
    gezien: set[str] = set()
    for _, match_dict in matches:
        naam_key = match_dict["sorteernaam"].lower()
        if naam_key and naam_key not in gezien:
            gezien.add(naam_key)
            uniek.append(match_dict)
    return uniek


def koppel_component_aan_database(
    cas_nummer: Optional[str],
    naam: Optional[str],
    df_stoffen: pd.DataFrame,
) -> Optional[dict]:
    """
    Zoekt de best gerankte match in df_stoffen (SOFOS + handmatige_chemicalien)
    en levert via 'kandidaten' ook alle gerankte kandidaten terug voor de UI.
    """
    kandidaten = zoek_database_kandidaten(cas_nummer, naam, df_stoffen)
    if not kandidaten:
        return None
    beste = dict(kandidaten[0])
    beste["kandidaten"] = kandidaten
    return beste


def zoek_component_in_sds(
    sds_resultaat: SdsAnalyseResultaat,
    stofnaam: str,
    cas_nummer: Optional[str],
) -> Optional[SdsComponent]:
    """Zoekt de bijpassende component in een mengsel-SDS (eerst op CAS, daarna op naam)."""
    if not sds_resultaat or not sds_resultaat.componenten:
        return None

    cas_clean = schoon_cas_nummer(cas_nummer)
    if is_geldig_cas(cas_clean):
        for comp in sds_resultaat.componenten:
            if comp.cas_nummer and schoon_cas_nummer(comp.cas_nummer) == cas_clean:
                return comp

    naam_clean = str(stofnaam or "").strip().lower()
    if naam_clean:
        for comp in sds_resultaat.componenten:
            if comp.naam.strip().lower() == naam_clean:
                return comp
        for comp in sds_resultaat.componenten:
            comp_lower = comp.naam.strip().lower()
            if len(naam_clean) > 3 and (naam_clean in comp_lower or comp_lower in naam_clean):
                return comp

    return None
