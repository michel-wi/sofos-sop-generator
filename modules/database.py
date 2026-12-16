import logging

import pandas as pd
import streamlit as st
from supabase import create_client

logger = logging.getLogger(__name__)

_LEGE_WAARDEN = {"", "nan", "none", "null", "-", "–", "—", "n.v.t.", "nvt", "onbekend", "unknown"}
_PLACEHOLDER_STOFNAMEN = {"", "nan", "none", "null", "-", "–", "—"}


def _schoon_tekstveld(waarde) -> str:
    if waarde is None or (not isinstance(waarde, str) and pd.isna(waarde)):
        return ""
    tekst = str(waarde).strip()
    if tekst.lower() in _LEGE_WAARDEN:
        return ""
    return tekst


def schoon_stofnaam(waarde) -> str:
    """Schoont een stofnaam (NL of EN) op en negeert placeholder-waarden zoals '', '-', '–', 'nan' en 'None'."""
    if waarde is None or (not isinstance(waarde, str) and pd.isna(waarde)):
        return ""
    tekst = str(waarde).strip()
    if tekst.lower() in _PLACEHOLDER_STOFNAMEN:
        return ""
    return tekst


def formatteer_stof_weergavenaam(naam_nl, naam_en="") -> str:
    """
    Bouwt de centrale weergavenaam (zonder CAS) voor koppen en titels:
    - Bij gevulde EN-naam die (case-insensitive) verschilt van NL: `SORTEERNAAM NL / SORTEERNAAM EN`
    - Anders (leeg, placeholder of gelijk aan NL): `SORTEERNAAM NL`
    """
    nl_clean = schoon_stofnaam(naam_nl)
    en_clean = schoon_stofnaam(naam_en)
    if en_clean and en_clean.lower() != nl_clean.lower():
        return f"{nl_clean} / {en_clean}"
    return nl_clean


def formatteer_stof_weergavelabel(naam_nl, naam_en="", cas="Onbekend") -> str:
    """
    Bouwt het weergavelabel voor stofselectie/dropdowns:
    - Bij verschillende NL- en EN-naam: `SORTEERNAAM NL / SORTEERNAAM EN (CAS: ...)`
    - Als EN leeg is of (case-insensitive) gelijk aan NL: `SORTEERNAAM NL (CAS: ...)`
    """
    weergavenaam = formatteer_stof_weergavenaam(naam_nl, naam_en)
    cas_raw = "" if (cas is None or (not isinstance(cas, str) and pd.isna(cas))) else str(cas).strip()
    cas_clean = "Onbekend" if (not cas_raw or cas_raw.lower() in {"nan", "none", "null"}) else cas_raw
    return f"{weergavenaam} (CAS: {cas_clean})"


def bouw_szw_cmr_index(rijen) -> dict:
    """
    Bouwt snelle lookup-structuren uit rijen van `public.szw_cmr_lijst`:
    - `op_cas`: dict van gestript niet-leeg CAS-nummer -> genormaliseerde SZW-rij
    - `op_naam`: dict van lowercase gestripte naam of los synoniem (>= 2 tekens) -> SZW-rij
    Rijen met leeg/ongeldig CAS-nummer worden defensief genegeerd.
    """
    op_cas: dict[str, dict] = {}
    op_naam: dict[str, dict] = {}
    aantal_geldig = 0

    for ruwe_rij in rijen or []:
        if not isinstance(ruwe_rij, dict):
            continue
        cas_clean = _schoon_tekstveld(ruwe_rij.get("cas_nummer"))
        if not cas_clean:
            continue

        naam_clean = _schoon_tekstveld(ruwe_rij.get("naam"))
        syn_ruw = ruwe_rij.get("synoniemen")
        syn_tekst = "" if (syn_ruw is None or (not isinstance(syn_ruw, str) and pd.isna(syn_ruw))) else str(syn_ruw).strip()
        if syn_tekst.lower() in _LEGE_WAARDEN:
            syn_tekst = ""

        record = {
            "cas_nummer": cas_clean,
            "naam": naam_clean,
            "synoniemen": syn_tekst,
            "cmr_categorie": _schoon_tekstveld(ruwe_rij.get("cmr_categorie")),
            "is_carcinogeen": bool(ruwe_rij.get("is_carcinogeen", False)),
            "is_mutageen": bool(ruwe_rij.get("is_mutageen", False)),
            "is_reprotoxisch": bool(ruwe_rij.get("is_reprotoxisch", False)),
            "repro_vruchtbaarheid": _schoon_tekstveld(ruwe_rij.get("repro_vruchtbaarheid")),
            "repro_ontwikkeling": _schoon_tekstveld(ruwe_rij.get("repro_ontwikkeling")),
            "repro_borstvoeding": bool(ruwe_rij.get("repro_borstvoeding", False)),
            "lijst_versie": _schoon_tekstveld(ruwe_rij.get("lijst_versie")),
        }

        op_cas[cas_clean] = record
        aantal_geldig += 1

        if len(naam_clean) >= 2:
            op_naam.setdefault(naam_clean.lower(), record)

        if syn_tekst:
            for token in syn_tekst.split(";"):
                syn_clean = _schoon_tekstveld(token)
                if len(syn_clean) >= 2:
                    op_naam.setdefault(syn_clean.lower(), record)

    return {
        "op_cas": op_cas,
        "op_naam": op_naam,
        "aantal_rijen": aantal_geldig,
    }


@st.cache_data(ttl=3600)
def laad_szw_cmr_lijst(_client) -> dict:
    """
    Laadt alle rijen uit `public.szw_cmr_lijst` met paginering (blokken van 1000)
    en geeft de opgebouwde SZW-CMR lookup-index terug. Faalt veilig met lege index.
    """
    if not _client:
        return bouw_szw_cmr_index([])

    alle_rijen: list[dict] = []
    offset = 0
    limit = 1000
    try:
        while True:
            response = (
                _client.table("szw_cmr_lijst")
                .select("*")
                .range(offset, offset + limit - 1)
                .execute()
            )
            data = getattr(response, "data", None) or []
            if not data:
                break
            alle_rijen.extend(data)
            if len(data) < limit:
                break
            offset += limit
    except Exception as exc:
        logger.warning("Kon szw_cmr_lijst niet laden uit Supabase: %s", exc)
        return bouw_szw_cmr_index([])

    return bouw_szw_cmr_index(alle_rijen)


@st.cache_resource
def init_connection():
    url = st.secrets["SUPABASE_URL"]
    key = st.secrets["SUPABASE_KEY"]
    return create_client(url, key)


@st.cache_data(ttl=60)
def laad_chemicalien(_client):
    all_data = []
    offset = 0
    limit = 1000
    try:
        while True:
            response = _client.table('chemicalien').select("*").range(offset, offset + limit - 1).execute()
            data = response.data
            if not data:
                break
            for row in data:
                row['is_handmatig'] = False
            all_data.extend(data)
            if len(data) < limit:
                break
            offset += limit
    except Exception:
        pass

    try:
        response_handmatig = _client.table('handmatige_chemicalien').select("*").execute()
        data_handmatig = response_handmatig.data
        if data_handmatig:
            for row in data_handmatig:
                row['is_handmatig'] = True
                row.setdefault('SORTEERNAAM EN', '')
            all_data.extend(data_handmatig)
    except Exception:
        pass

    df = pd.DataFrame(all_data)
    if df.empty:
        return df

    if "SORTEERNAAM EN" not in df.columns:
        df["SORTEERNAAM EN"] = ""
    else:
        df["SORTEERNAAM EN"] = df["SORTEERNAAM EN"].apply(schoon_stofnaam)

    if "SORTEERNAAM NL" in df.columns:
        df["SORTEERNAAM NL"] = df["SORTEERNAAM NL"].apply(schoon_stofnaam)

    return df


def sla_handmatige_stof_op(client, naam, cas, h_zinnen, cmr, original_name):
    if not client:
        return False
    client.table('handmatige_chemicalien').insert({
        "SORTEERNAAM NL": naam,
        "CAS-NUMMER": cas,
        "H-ZINNEN (TEKST)": h_zinnen,
        "CMR": cmr,
        "original_name": original_name,
    }).execute()
    laad_chemicalien.clear()
    return True


def bouw_stoffen_overzicht(df_stoffen, handmatige_stoffen_data):
    weergave_dict = {"-- Handmatig invoeren --": "-- Handmatig invoeren --"}
    db_stoffen_lijst = []

    if df_stoffen is not None and not df_stoffen.empty and "SORTEERNAAM NL" in df_stoffen.columns:
        cas_col_global = next((col for col in df_stoffen.columns if 'cas' in col.lower()), 'CAS-NUMMER')
        heeft_en_col = "SORTEERNAAM EN" in df_stoffen.columns

        gezien_nl: dict[str, tuple[str, str]] = {}
        for _, row in df_stoffen.iterrows():
            naam = schoon_stofnaam(row.get('SORTEERNAAM NL', ''))
            if not naam:
                continue
            naam_en = schoon_stofnaam(row.get('SORTEERNAAM EN', '')) if heeft_en_col else ""
            cas = str(row.get(cas_col_global, 'Onbekend')).strip()
            if cas.lower() in {'nan', 'none', 'null'} or not cas:
                cas = 'Onbekend'

            if naam not in gezien_nl:
                gezien_nl[naam] = (naam_en, cas)
                db_stoffen_lijst.append(naam)
            else:
                bestaande_en, bestaande_cas = gezien_nl[naam]
                nieuwe_en = bestaande_en or naam_en
                nieuwe_cas = bestaande_cas if bestaande_cas != 'Onbekend' else cas
                gezien_nl[naam] = (nieuwe_en, nieuwe_cas)

        for naam, (naam_en, cas) in gezien_nl.items():
            weergave_dict[naam] = formatteer_stof_weergavelabel(naam, naam_en, cas)

    for naam, data in (handmatige_stoffen_data or {}).items():
        naam_clean = schoon_stofnaam(naam)
        if not naam_clean:
            continue
        data_dict = data if isinstance(data, dict) else {}
        naam_en = schoon_stofnaam(data_dict.get('SORTEERNAAM EN', ''))
        cas = str(data_dict.get('CAS-NUMMER', 'Onbekend')).strip()
        if cas.lower() in {'nan', 'none', 'null'} or not cas:
            cas = 'Onbekend'
        weergave_dict[naam_clean] = formatteer_stof_weergavelabel(naam_clean, naam_en, cas)

    handmatige_namen = [schoon_stofnaam(k) for k in (handmatige_stoffen_data or {}).keys()]
    handmatige_namen = [k for k in handmatige_namen if k]
    complete_stoffen_lijst = sorted(list(set(db_stoffen_lijst + handmatige_namen)))
    return weergave_dict, db_stoffen_lijst, complete_stoffen_lijst
