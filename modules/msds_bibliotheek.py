from datetime import datetime, timezone
import json
import re
from typing import Optional
import unicodedata

import pandas as pd
import streamlit as st

from modules.afval import CAS_REGEX, schoon_cas_nummer
from modules.berekeningen import check_cmr_status
from modules.msds_reader import SdsAnalyseResultaat, SdsComponent, normaliseer_h_zinnen

MSDS_TABEL = "msds_gegevens"
MSDS_BUCKET = "msds-pdfs"

KIT_MENGSEL_WOORDEN = (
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
    r"\b(?:" + "|".join(KIT_MENGSEL_WOORDEN) + r")\b",
    re.IGNORECASE,
)

_MERK_PREFIX_REGEX = re.compile(
    r"^\s*[^®™©/:(\n]{1,40}[®™©]+\s*[-–—:]?\s*"
)
_ALL_ZERO_CAS_REGEX = re.compile(r"^0+-0+-0$")

_MSDS_TABEL_KOLOMMEN = {
    "sleutel",
    "cas_nummer",
    "productnaam",
    "catalogusnummer",
    "type_product",
    "dampspanning_hpa",
    "is_vast",
    "vlampunt_c",
    "oel_mg_m3",
    "h_zinnen_sds",
    "is_cmr_sds",
    "h_zinnen_afgeleid_uit_tekst",
    "componenten_json",
    "leverancier",
    "revisiedatum",
    "pdf_pad",
    "synoniemen",
    "bijgewerkt_op",
}


def is_geldig_cas(cas_nummer) -> bool:
    """Geeft True voor geldige CAS-nummers en False voor leeg, Onbekend of dummy-CAS (zoals 00-00-0 / 000-00-0)."""
    cas_clean = schoon_cas_nummer(cas_nummer)
    if not cas_clean or not CAS_REGEX.match(cas_clean):
        return False
    if _ALL_ZERO_CAS_REGEX.match(cas_clean) or all(ch in "0-" for ch in cas_clean):
        return False
    return True


def strip_merk_prefix(naam) -> str:
    """Verwijdert merkvoorvoegsels met ®, ™ of © gevolgd door optionele -, : of spaties."""
    if naam is None or (not isinstance(naam, str) and pd.isna(naam)):
        return ""
    tekst = str(naam).strip()
    if not tekst or tekst.lower() == "nan":
        return ""
    while True:
        match = _MERK_PREFIX_REGEX.match(tekst)
        if not match:
            break
        rest = tekst[match.end():].strip()
        if not rest:
            break
        tekst = rest
    return tekst


def _slugify(tekst: Optional[str]) -> str:
    if tekst is None or (not isinstance(tekst, str) and pd.isna(tekst)):
        return ""
    norm = unicodedata.normalize("NFKD", str(tekst))
    ascii_tekst = norm.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_tekst).strip("-")
    return slug


def maak_zuivere_stof_sleutel(cas_nummer) -> Optional[str]:
    """Maakt de centrale sleutel `cas:<cas_nummer>` voor een zuivere stof, of None bij ongeldig CAS."""
    cas_clean = schoon_cas_nummer(cas_nummer)
    if not is_geldig_cas(cas_clean):
        return None
    return f"cas:{cas_clean}"


def maak_mengsel_sleutel(
    productnaam: str,
    leverancier: Optional[str] = None,
    catalogusnummer: Optional[str] = None,
) -> str:
    """Maakt een stabiele, genormaliseerde mengselsleutel op basis van merkvrije productnaam en leverancier/catnr."""
    schone_naam = strip_merk_prefix(productnaam) or str(productnaam or "").strip()
    slug_naam = _slugify(schone_naam) or "onbekend"
    slug_lev = _slugify(leverancier) if leverancier else ""
    slug_cat = _slugify(catalogusnummer) if catalogusnummer else ""

    if slug_lev:
        return f"mengsel:{slug_naam}|{slug_lev}"
    if slug_cat:
        return f"mengsel:{slug_naam}|{slug_cat}"
    return f"mengsel:{slug_naam}"


def maak_pdf_pad(sleutel: str) -> str:
    """Zet een SDS-sleutel om naar een veilige Storage-bestandsnaam eindigend op .pdf."""
    basis = str(sleutel or "").strip().replace(":", "_").replace("|", "_")
    basis = re.sub(r"[^A-Za-z0-9._-]+", "-", basis)
    basis = re.sub(r"_+", "_", basis)
    basis = re.sub(r"-+", "-", basis)
    basis = basis.strip("._-") or "sds"
    if not basis.lower().endswith(".pdf"):
        basis = f"{basis}.pdf"
    return basis


def is_sofos_mengsel_of_kit(stof_rij, stofnaam: Optional[str] = None) -> bool:
    """
    Geeft True als de SOFOS-rij gemarkeerd is als mengsel (`IS MENGSEL == Aangevinkt`)
    of als de stofnaam kit-/mengselwoorden bevat.
    """
    if stof_rij is not None and hasattr(stof_rij, "items"):
        for k, v in stof_rij.items():
            if str(k).strip().lower() in {"is mengsel", "is_mengsel"}:
                if isinstance(v, bool):
                    if v:
                        return True
                elif v is not None and not pd.isna(v):
                    v_str = str(v).strip().lower()
                    if "aangevinkt" in v_str or v_str in {"true", "1", "ja", "yes"}:
                        return True

    naam_tekst = stofnaam
    if not naam_tekst and stof_rij is not None and hasattr(stof_rij, "get"):
        naam_tekst = stof_rij.get("SORTEERNAAM NL", "")
    if naam_tekst is None or (not isinstance(naam_tekst, str) and pd.isna(naam_tekst)):
        return False
    return bool(_KIT_MENGSEL_REGEX.search(str(naam_tekst).strip()))


def normaliseer_mengsel_zoekterm(tekst) -> str:
    """
    Normaliseert een mengselnaam of -synoniem naar een canonieke lookup-sleutel:
    kleine letters, `/`, `:` en `-` (met omringende spaties) gelijkgetrokken naar `/`,
    en optionele spatie vóór `alcohol` verwijderd.
    """
    if tekst is None or (not isinstance(tekst, str) and pd.isna(tekst)):
        return ""
    schoon = str(tekst).strip().lower()
    if not schoon or schoon == "nan":
        return ""
    schoon = re.sub(r"\s*[/:\-–—]\s*", "/", schoon)
    schoon = re.sub(r"(?<=[a-z]{2})\s+alcohol\b", "alcohol", schoon)
    schoon = re.sub(r"\s+", " ", schoon).strip()
    return schoon


def bouw_mengsel_regex(zoekterm: str) -> Optional[re.Pattern]:
    """
    Bouwt een hoofdletterongevoelige regex op strikte woordgrenzen `(?<!\\w)...(?!\\w)`
    waarbij `/`, `:` en `-` (met optionele spaties) en optionele spatie vóór `alcohol` flexibel matchen.
    """
    if not zoekterm or (not isinstance(zoekterm, str) and pd.isna(zoekterm)):
        return None
    schoon = str(zoekterm).strip()
    if len(schoon) < 3:
        return None

    genorm = re.sub(r"(?<=[A-Za-z]{2})\s+alcohol\b", "alcohol", schoon, flags=re.IGNORECASE)
    delen = [d.strip() for d in re.split(r"\s*[/:\-–—]\s*", genorm) if d.strip()]
    if not delen:
        return None

    deel_patronen: list[str] = []
    for deel in delen:
        woorden = [w for w in re.split(r"\s+", deel) if w]
        woord_patronen: list[str] = []
        for woord in woorden:
            if re.search(r"^[A-Za-z]{2,}alcohol$", woord, flags=re.IGNORECASE):
                prefix = woord[:-7]
                woord_patronen.append(re.escape(prefix) + r"\s*alcohol")
            else:
                woord_patronen.append(re.escape(woord))
        deel_patronen.append(r"\s+".join(woord_patronen))

    patroon_kern = r"\s*[/:\-–—]\s*".join(deel_patronen)
    return re.compile(r"(?<!\w)" + patroon_kern + r"(?!\w)", re.IGNORECASE)


_SYNONIEM_SPLIT_REGEX = re.compile(r"[;\r\n]+|,\s+|(?<=\w{3}),(?=[A-Za-z]{2})")


def parse_synoniemen(tekst) -> list[str]:
    """
    Uniforme, achterwaarts compatibele synoniemen-parser:
    - Splitst altijd op `;`, regeleindes, komma gevolgd door spatie (`,\\s+`), of een komma
      tussen langere woorden (`(?<=\\w{3}),(?=[A-Za-z]{2})`), zodat gemengde strings met zowel
      `;` als `, ` correct splitsen én chemische namen met komma's zonder spatie
      (`1,3-propaandiol`, `N,N-dimethylformamide`, `RM,2-BUTOXYETHANOL`) heel blijven.
    - Stript spaties en losse komma's aan begin/einde, slaat lege waarden over en ontdubbelt
      hoofdletterongevoelig met behoud van volgorde.
    """
    if tekst is None or (not isinstance(tekst, (str, list, tuple, set)) and pd.isna(tekst)):
        return []

    ruw: list[str] = []
    if isinstance(tekst, (list, tuple, set)):
        for item in tekst:
            if item is None or (not isinstance(item, str) and pd.isna(item)):
                continue
            ruw.extend(_SYNONIEM_SPLIT_REGEX.split(str(item)))
    else:
        tekst_str = str(tekst)
        if not tekst_str.strip() or tekst_str.strip().lower() == "nan":
            return []
        ruw = _SYNONIEM_SPLIT_REGEX.split(tekst_str)

    resultaat: list[str] = []
    gezien: set[str] = set()
    for item in ruw:
        schoon = item.strip().strip(",").strip()
        if not schoon:
            continue
        sleutel = schoon.lower()
        if sleutel not in gezien:
            gezien.add(sleutel)
            resultaat.append(schoon)
    return resultaat


def formatteer_synoniemen(lijst) -> str:
    """Formatteert een lijst of string met synoniemen als nette puntkomma-gescheiden string (`; `)."""
    return "; ".join(parse_synoniemen(lijst))


def format_synoniemen(lijst) -> str:
    """Alias voor `formatteer_synoniemen` (achterwaartse compatibiliteit)."""
    return formatteer_synoniemen(lijst)


def _parse_componenten_json(waarde) -> list[dict]:
    if waarde is None or (not isinstance(waarde, (str, list, tuple)) and pd.isna(waarde)):
        return []
    if isinstance(waarde, str):
        tekst = waarde.strip()
        if not tekst:
            return []
        try:
            geladen = json.loads(tekst)
        except (ValueError, TypeError):
            return []
        waarde = geladen
    if not isinstance(waarde, list):
        return []

    componenten: list[dict] = []
    for item in waarde:
        if isinstance(item, SdsComponent):
            componenten.append(item.model_dump())
        elif isinstance(item, dict):
            pct_val = float(item.get("concentratie_max_pct", item.get("concentratie_pct", 100.0)))
            comp_dict = {
                "naam": str(item.get("naam") or "").strip(),
                "cas_nummer": schoon_cas_nummer(item.get("cas_nummer")) or None,
                "concentratie_tekst": (
                    str(item["concentratie_tekst"]).strip()
                    if item.get("concentratie_tekst") is not None
                    else None
                ),
                "concentratie_pct": pct_val,
                "h_zinnen": normaliseer_h_zinnen(item.get("h_zinnen")),
            }
            if "concentratie_max_pct" in item and item.get("concentratie_max_pct") is not None:
                comp_dict["concentratie_max_pct"] = pct_val
            if item.get("is_cmr") is not None:
                comp_dict["is_cmr"] = bool(item.get("is_cmr"))
            if item.get("is_zzs") is not None:
                comp_dict["is_zzs"] = bool(item.get("is_zzs"))
            if item.get("bron_mengsel"):
                comp_dict["bron_mengsel"] = str(item.get("bron_mengsel")).strip()
            if item.get("sds_originele_naam"):
                comp_dict["sds_originele_naam"] = str(item.get("sds_originele_naam")).strip()
            componenten.append(comp_dict)
    return componenten


def sds_rij_naar_analyse_resultaat(rij: dict) -> SdsAnalyseResultaat:
    """Converteert een opgeslagen rij uit `msds_gegevens` naar een `SdsAnalyseResultaat` voor het controlescherm."""
    componenten = [
        SdsComponent(
            naam=str(c.get("naam") or "").strip(),
            cas_nummer=c.get("cas_nummer"),
            concentratie_tekst=c.get("concentratie_tekst"),
            concentratie_pct=float(c.get("concentratie_max_pct", c.get("concentratie_pct", 100.0))),
            h_zinnen=normaliseer_h_zinnen(c.get("h_zinnen")),
            is_cmr=bool(c.get("is_cmr", False)),
            is_zzs=bool(c.get("is_zzs", False)),
            bron_mengsel=c.get("bron_mengsel"),
            sds_originele_naam=c.get("sds_originele_naam"),
        )
        for c in _parse_componenten_json(rij.get("componenten_json"))
    ]
    type_product = rij.get("type_product") or "mengsel"
    if type_product not in {"zuivere_stof", "mengsel"}:
        type_product = "mengsel"

    return SdsAnalyseResultaat(
        productnaam=str(rij.get("productnaam") or "").strip(),
        type_product=type_product,
        cas_nummer=schoon_cas_nummer(rij.get("cas_nummer")) or None,
        h_zinnen=normaliseer_h_zinnen(rij.get("h_zinnen_sds")),
        h_zinnen_afgeleid_uit_tekst=bool(rij.get("h_zinnen_afgeleid_uit_tekst", False)),
        is_vast=bool(rij.get("is_vast", False)),
        dampspanning_hpa=(
            float(rij["dampspanning_hpa"])
            if rij.get("dampspanning_hpa") is not None
            else None
        ),
        vlampunt_c=(
            float(rij["vlampunt_c"])
            if rij.get("vlampunt_c") is not None
            else None
        ),
        oel_mg_m3=(
            float(rij["oel_mg_m3"])
            if rij.get("oel_mg_m3") is not None
            else None
        ),
        leverancier=rij.get("leverancier"),
        catalogusnummer=rij.get("catalogusnummer"),
        revisiedatum=rij.get("revisiedatum"),
        voorgestelde_synoniemen=parse_synoniemen(rij.get("synoniemen")),
        componenten=componenten,
    )


def _normaliseer_bibliotheek_rij(rij: dict) -> dict:
    genorm = dict(rij)
    genorm["componenten_json"] = _parse_componenten_json(rij.get("componenten_json"))
    genorm["synoniemen"] = format_synoniemen(rij.get("synoniemen"))
    cas_raw = rij.get("cas_nummer")
    genorm["cas_nummer"] = schoon_cas_nummer(cas_raw) if cas_raw is not None else None
    if genorm["cas_nummer"] == "":
        genorm["cas_nummer"] = None
    return genorm


@st.cache_data(ttl=60)
def _laad_msds_rijen_cached(_supabase, client_id: int) -> list[dict]:
    if not _supabase:
        return []
    alle_rijen: list[dict] = []
    offset = 0
    limit = 1000
    try:
        while True:
            resp = (
                _supabase.table(MSDS_TABEL)
                .select("*")
                .range(offset, offset + limit - 1)
                .execute()
            )
            data = getattr(resp, "data", None) or []
            if not data:
                break
            alle_rijen.extend(data)
            if len(data) < limit:
                break
            offset += limit
    except Exception:
        return []
    return alle_rijen


def wis_msds_bibliotheek_cache():
    """Leegt de gecachte SDS-bibliotheekgegevens."""
    _laad_msds_rijen_cached.clear()


def sorteer_mengsel_kandidaten(kandidaten: list[dict]) -> list[dict]:
    """
    Sorteert mengsel-kandidaten voor dezelfde zoekterm op hoogste datakwaliteit eerst:
    1) Aantal ingevulde fysische velden (`dampspanning_hpa` + `vlampunt_c`, hoogst eerst)
    2) Officiële CLP H-zinnen boven afgeleide US OSHA-zinnen (`not h_zinnen_afgeleid_uit_tekst`)
    3) Nieuwste `revisiedatum` (desc)
    4) Nieuwste `bijgewerkt_op` (desc) als tie-breaker
    """
    uniek: list[dict] = []
    gezien: set[str] = set()
    for rij in kandidaten or []:
        if not isinstance(rij, dict):
            continue
        sleutel = str(rij.get("sleutel") or id(rij))
        if sleutel not in gezien:
            gezien.add(sleutel)
            uniek.append(rij)

    uniek.sort(key=lambda r: str(r.get("sleutel") or "").lower())
    uniek.sort(
        key=lambda r: (
            (1 if r.get("dampspanning_hpa") is not None else 0)
            + (1 if r.get("vlampunt_c") is not None else 0),
            0 if bool(r.get("h_zinnen_afgeleid_uit_tekst", False)) else 1,
            str(r.get("revisiedatum") or "").strip(),
            str(r.get("bijgewerkt_op") or "").strip(),
        ),
        reverse=True,
    )
    return uniek


def laad_msds_bibliotheek(supabase) -> dict:
    """
    Laadt alle rijen uit `msds_gegevens` en bouwt directe lookup-structuren:
    - `zuivere_stoffen`: dict op genormaliseerd CAS-nummer
    - `zuivere_synoniemen`: lijst van `(cas_nummer, synoniem)`-paren
    - `mengsels`: dict op `sleutel` (gesorteerd op productnaam)
    - `mengsels_op_naam_lijst`: dict op `normaliseer_mengsel_zoekterm(...)` -> gesorteerde lijst van alle matchende mengsels
    - `mengsels_op_naam`: lookup-dict op `normaliseer_mengsel_zoekterm(...)` -> best gerankte kandidaat
    """
    rijen = _laad_msds_rijen_cached(supabase, id(supabase)) if supabase else []

    zuivere_stoffen: dict[str, dict] = {}
    zuivere_synoniemen: list[tuple[str, str]] = []
    mengsels_ruw: list[dict] = []
    mengsels_op_naam_ruw: dict[str, list[dict]] = {}

    for ruwe_rij in rijen:
        rij = _normaliseer_bibliotheek_rij(ruwe_rij)
        type_product = rij.get("type_product")
        cas_clean = schoon_cas_nummer(rij.get("cas_nummer"))

        if type_product == "zuivere_stof" and is_geldig_cas(cas_clean):
            zuivere_stoffen[cas_clean] = rij
            for syn in parse_synoniemen(rij.get("synoniemen")):
                zuivere_synoniemen.append((cas_clean, syn))
        elif type_product == "mengsel" and rij.get("sleutel"):
            mengsels_ruw.append(rij)

    mengsels_ruw.sort(key=lambda r: str(r.get("productnaam") or "").strip().lower())
    mengsels: dict[str, dict] = {}
    for rij in mengsels_ruw:
        sleutel = str(rij["sleutel"])
        mengsels[sleutel] = rij

        productnaam = str(rij.get("productnaam") or "").strip()
        kandidaat_namen = [productnaam, strip_merk_prefix(productnaam)] + parse_synoniemen(
            rij.get("synoniemen")
        )
        gezien_termen: set[str] = set()
        for naam_variant in kandidaat_namen:
            norm_sleutel = normaliseer_mengsel_zoekterm(naam_variant)
            if norm_sleutel and norm_sleutel not in gezien_termen:
                gezien_termen.add(norm_sleutel)
                mengsels_op_naam_ruw.setdefault(norm_sleutel, []).append(rij)

    mengsels_op_naam_lijst: dict[str, list[dict]] = {}
    mengsels_op_naam: dict[str, dict] = {}
    for norm_sleutel, lijst in mengsels_op_naam_ruw.items():
        gesorteerd = sorteer_mengsel_kandidaten(lijst)
        if gesorteerd:
            mengsels_op_naam_lijst[norm_sleutel] = gesorteerd
            mengsels_op_naam[norm_sleutel] = gesorteerd[0]

    return {
        "zuivere_stoffen": zuivere_stoffen,
        "zuivere_synoniemen": zuivere_synoniemen,
        "mengsels": mengsels,
        "mengsels_op_naam_lijst": mengsels_op_naam_lijst,
        "mengsels_op_naam": mengsels_op_naam,
    }


laad_msds_bibliotheek.clear = wis_msds_bibliotheek_cache


def vind_synoniem_conflicten(
    bibliotheek: Optional[dict],
    productnaam: str,
    synoniemen_lijst,
    eigen_sleutel: Optional[str] = None,
) -> list[dict]:
    """
    Geeft een lijst terug van andere leveranciers-records in `bibliotheek` die al dezelfde
    merkvrije naam of een van de opgegeven synoniemen gebruiken. Negeert `eigen_sleutel`.
    """
    if not bibliotheek:
        return []

    eigen_clean = str(eigen_sleutel).strip() if eigen_sleutel else None
    product_str = str(productnaam or "").strip()
    merkvrij = strip_merk_prefix(product_str)
    te_checken = [product_str, merkvrij] + parse_synoniemen(synoniemen_lijst)

    termen_op_norm: dict[str, str] = {}
    for term in te_checken:
        schoon = str(term or "").strip()
        if not schoon:
            continue
        norm = normaliseer_mengsel_zoekterm(schoon)
        if norm and norm not in termen_op_norm:
            termen_op_norm[norm] = schoon

    if not termen_op_norm:
        return []

    mengsels_op_naam_lijst = bibliotheek.get("mengsels_op_naam_lijst")
    if mengsels_op_naam_lijst is None:
        # Fallback als een aanroeper alleen `mengsels` in de dict heeft gevuld
        mengsels_op_naam_lijst = {}
        for rij in (bibliotheek.get("mengsels") or {}).values():
            r_naam = str(rij.get("productnaam") or "").strip()
            for v in [r_naam, strip_merk_prefix(r_naam)] + parse_synoniemen(rij.get("synoniemen")):
                n = normaliseer_mengsel_zoekterm(v)
                if n:
                    mengsels_op_naam_lijst.setdefault(n, []).append(rij)

    conflicten_per_sleutel: dict[str, dict] = {}
    for norm_term, display_term in termen_op_norm.items():
        for rij in mengsels_op_naam_lijst.get(norm_term) or []:
            andere_sleutel = str(rij.get("sleutel") or "").strip()
            if eigen_clean and andere_sleutel == eigen_clean:
                continue
            if andere_sleutel not in conflicten_per_sleutel:
                conflicten_per_sleutel[andere_sleutel] = {
                    "sleutel": andere_sleutel,
                    "productnaam": str(rij.get("productnaam") or "").strip(),
                    "leverancier": str(rij.get("leverancier") or "Onbekende leverancier").strip(),
                    "revisiedatum": rij.get("revisiedatum"),
                    "gedeelde_termen": [],
                    "rij": rij,
                }
            if display_term not in conflicten_per_sleutel[andere_sleutel]["gedeelde_termen"]:
                conflicten_per_sleutel[andere_sleutel]["gedeelde_termen"].append(display_term)

    return list(conflicten_per_sleutel.values())


def zoek_bibliotheek_match_voor_stof(
    bibliotheek: Optional[dict],
    stof_rij,
    stofnaam: str,
    cas_nummer: Optional[str] = None,
) -> Optional[dict]:
    """
    Zoekt de opgeslagen bibliotheek-SDS voor een stof in Tab 2:
    1) Exacte match op `sleutel` (`msds_sleutel` / `sleutel`)
    2) Exacte match op volledige `productnaam`
    3) Genormaliseerde mengselnaam of synoniem (`mengsels_op_naam`, best gerankte kandidaat)
    4) Alleen bij geldig CAS en GEEN SOFOS-kit/-mengsel op `zuivere_stoffen[cas]`
    """
    if not bibliotheek:
        return None

    mengsels = bibliotheek.get("mengsels") or {}

    # 1) Exacte match op sleutel indien bekend op de stof-rij
    if stof_rij is not None and hasattr(stof_rij, "get"):
        for key_col in ("msds_sleutel", "sleutel"):
            rij_sleutel = stof_rij.get(key_col)
            if rij_sleutel and str(rij_sleutel) in mengsels:
                return mengsels[str(rij_sleutel)]

    # 2) Exacte match op volledige productnaam (voorrang boven gedeelde synoniemen)
    stofnaam_clean = str(stofnaam or "").strip().lower()
    if stofnaam_clean and mengsels:
        exacte_matches = [
            rij
            for rij in mengsels.values()
            if str(rij.get("productnaam") or "").strip().lower() == stofnaam_clean
        ]
        if exacte_matches:
            return sorteer_mengsel_kandidaten(exacte_matches)[0]

    # 3) Genormaliseerde naam / synoniem (best gerankte kandidaat)
    mengsels_op_naam = bibliotheek.get("mengsels_op_naam") or {}
    for variant in (stofnaam, strip_merk_prefix(stofnaam)):
        norm_key = normaliseer_mengsel_zoekterm(variant)
        if norm_key and norm_key in mengsels_op_naam:
            return mengsels_op_naam[norm_key]

    # 4) Zuivere stof op geldig CAS (met SOFOS-kit-beveiliging)
    if cas_nummer is None and stof_rij is not None and hasattr(stof_rij, "get"):
        cas_nummer = stof_rij.get("CAS-NUMMER", "")
    cas_clean = schoon_cas_nummer(cas_nummer)

    if is_geldig_cas(cas_clean) and not is_sofos_mengsel_of_kit(stof_rij, stofnaam):
        return (bibliotheek.get("zuivere_stoffen") or {}).get(cas_clean)

    return None


@st.cache_data(ttl=300)
def _download_msds_pdf_cached(_supabase, client_id: int, pdf_pad: str) -> bytes:
    if not _supabase or not pdf_pad:
        raise RuntimeError("Supabase-client of pdf_pad ontbreekt.")
    try:
        data = _supabase.storage.from_(MSDS_BUCKET).download(pdf_pad)
    except Exception as exc:
        raise RuntimeError(f"Kon SDS-PDF '{pdf_pad}' niet ophalen uit opslag: {exc}") from exc
    if not data:
        raise RuntimeError(f"SDS-PDF '{pdf_pad}' uit opslag is leeg.")
    return bytes(data)


def wis_msds_pdf_cache():
    """Leegt de gecachte SDS-PDF downloads."""
    _download_msds_pdf_cached.clear()


def download_msds_pdf(supabase, pdf_pad: Optional[str]) -> Optional[bytes]:
    """Haalt PDF-bytes rechtstreeks op uit privé bucket `msds-pdfs` met duidelijke foutafhandeling."""
    if not supabase or not pdf_pad:
        return None
    try:
        data = supabase.storage.from_(MSDS_BUCKET).download(pdf_pad)
    except Exception as exc:
        raise RuntimeError(f"Kon SDS-PDF '{pdf_pad}' niet ophalen uit opslag: {exc}") from exc
    if not data:
        raise RuntimeError(f"SDS-PDF '{pdf_pad}' uit opslag is leeg.")
    return bytes(data)


def download_msds_pdf_cached(supabase, pdf_pad: Optional[str]) -> Optional[bytes]:
    """Luie, gecachte PDF-download die pas bij expliciete gebruikersactie wordt aangeroepen."""
    if not supabase or not pdf_pad:
        return None
    return _download_msds_pdf_cached(supabase, id(supabase), pdf_pad)


def sla_msds_op(
    supabase,
    sleutel: str,
    gegevens_dict: dict,
    pdf_bytes: Optional[bytes] = None,
) -> dict:
    """
    Slaat gecontroleerde SDS-gegevens op in `msds_gegevens` (upsert op `sleutel`)
    en uploadt eventuele PDF-bytes naar privé Storage-bucket `msds-pdfs`.
    """
    if not supabase:
        raise ValueError("Geen Supabase-verbinding beschikbaar voor opslag in de SDS-bibliotheek.")
    if not sleutel or not str(sleutel).strip():
        raise ValueError("SDS-sleutel ontbreekt.")

    sleutel_clean = str(sleutel).strip()
    type_product = gegevens_dict.get("type_product") or (
        "zuivere_stof" if sleutel_clean.startswith("cas:") else "mengsel"
    )
    if type_product not in {"zuivere_stof", "mengsel"}:
        raise ValueError(f"Ongeldig type_product: {type_product}")

    cas_clean = schoon_cas_nummer(gegevens_dict.get("cas_nummer"))
    if type_product == "zuivere_stof":
        if not is_geldig_cas(cas_clean):
            raise ValueError("Zuivere stof kan niet worden opgeslagen zonder geldig CAS-nummer.")
        verwachte_sleutel = maak_zuivere_stof_sleutel(cas_clean)
        if sleutel_clean != verwachte_sleutel:
            raise ValueError("Sleutel van een zuivere stof moet exact overeenkomen met `cas:<cas_nummer>`.")
    else:
        if not sleutel_clean.startswith("mengsel:"):
            raise ValueError("Een mengsel moet worden opgeslagen onder een `mengsel:`-sleutel.")
        cas_clean = cas_clean if is_geldig_cas(cas_clean) else None

    h_codes = normaliseer_h_zinnen(gegevens_dict.get("h_zinnen_sds"))
    h_tekst = ", ".join(h_codes) if h_codes else "Geen"
    is_cmr = bool(
        gegevens_dict.get("is_cmr_sds")
        if gegevens_dict.get("is_cmr_sds") is not None
        else check_cmr_status(h_codes, "")
    )
    componenten = _parse_componenten_json(gegevens_dict.get("componenten_json"))

    record = {
        "sleutel": sleutel_clean,
        "cas_nummer": cas_clean if cas_clean else None,
        "productnaam": str(gegevens_dict.get("productnaam") or "").strip(),
        "catalogusnummer": (
            str(gegevens_dict["catalogusnummer"]).strip()
            if gegevens_dict.get("catalogusnummer")
            else None
        ),
        "type_product": type_product,
        "dampspanning_hpa": (
            float(gegevens_dict["dampspanning_hpa"])
            if gegevens_dict.get("dampspanning_hpa") is not None
            else None
        ),
        "is_vast": bool(gegevens_dict.get("is_vast", False)),
        "vlampunt_c": (
            float(gegevens_dict["vlampunt_c"])
            if gegevens_dict.get("vlampunt_c") is not None
            else None
        ),
        "oel_mg_m3": (
            float(gegevens_dict["oel_mg_m3"])
            if gegevens_dict.get("oel_mg_m3") is not None
            else None
        ),
        "h_zinnen_sds": h_tekst,
        "is_cmr_sds": is_cmr,
        "h_zinnen_afgeleid_uit_tekst": bool(gegevens_dict.get("h_zinnen_afgeleid_uit_tekst", False)),
        "componenten_json": componenten,
        "leverancier": (
            str(gegevens_dict["leverancier"]).strip()
            if gegevens_dict.get("leverancier")
            else None
        ),
        "revisiedatum": (
            str(gegevens_dict["revisiedatum"]).strip()
            if gegevens_dict.get("revisiedatum")
            else None
        ),
        "synoniemen": format_synoniemen(gegevens_dict.get("synoniemen")),
        "bijgewerkt_op": datetime.now(timezone.utc).isoformat(),
    }

    if gegevens_dict.get("pdf_pad"):
        record["pdf_pad"] = str(gegevens_dict["pdf_pad"]).strip()

    if pdf_bytes:
        pdf_pad = record.get("pdf_pad") or maak_pdf_pad(sleutel_clean)
        supabase.storage.from_(MSDS_BUCKET).upload(
            pdf_pad,
            bytes(pdf_bytes),
            file_options={"content-type": "application/pdf", "upsert": "true"},
        )
        record["pdf_pad"] = pdf_pad

    payload = {k: v for k, v in record.items() if k in _MSDS_TABEL_KOLOMMEN}
    supabase.table(MSDS_TABEL).upsert(payload, on_conflict="sleutel").execute()
    wis_msds_bibliotheek_cache()
    wis_msds_pdf_cache()
    return payload


def werk_synoniemen_bij(supabase, sleutel: str, synoniemen_tekst) -> str:
    """
    Werkt uitsluitend `synoniemen` en `bijgewerkt_op` bij voor een bestaande rij in `msds_gegevens`,
    zonder PDF, dampdruk of `componenten_json` te wissen.
    """
    if not supabase:
        raise ValueError("Geen Supabase-verbinding beschikbaar.")
    if not sleutel or not str(sleutel).strip():
        raise ValueError("SDS-sleutel ontbreekt.")

    geformatteerd = formatteer_synoniemen(synoniemen_tekst)
    supabase.table(MSDS_TABEL).update(
        {
            "synoniemen": geformatteerd,
            "bijgewerkt_op": datetime.now(timezone.utc).isoformat(),
        }
    ).eq("sleutel", str(sleutel).strip()).execute()
    wis_msds_bibliotheek_cache()
    return geformatteerd


def werk_msds_componenten_bij(supabase, sleutel: str, componenten_json: list[dict]) -> list[dict]:
    """
    Werkt uitsluitend `componenten_json` en `bijgewerkt_op` bij voor een bestaande rij in
    `msds_gegevens`, zonder `pdf_pad`, `synoniemen`, `dampspanning_hpa`, `vlampunt_c` of
    andere velden te overschrijven.
    """
    if not supabase:
        raise ValueError("Geen Supabase-verbinding beschikbaar.")
    if not sleutel or not str(sleutel).strip():
        raise ValueError("SDS-sleutel ontbreekt.")

    opgeschoond = _parse_componenten_json(componenten_json)
    supabase.table(MSDS_TABEL).update(
        {
            "componenten_json": opgeschoond,
            "bijgewerkt_op": datetime.now(timezone.utc).isoformat(),
        }
    ).eq("sleutel", str(sleutel).strip()).execute()
    wis_msds_bibliotheek_cache()
    return opgeschoond
