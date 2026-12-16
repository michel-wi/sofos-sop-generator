import logging

import pandas as pd
import streamlit as st
from supabase import create_client

logger = logging.getLogger(__name__)

_LEGE_WAARDEN = {"", "nan", "none", "null", "-", "–", "—", "n.v.t.", "nvt", "onbekend", "unknown"}


def _schoon_tekstveld(waarde) -> str:
    if waarde is None or (not isinstance(waarde, str) and pd.isna(waarde)):
        return ""
    tekst = str(waarde).strip()
    if tekst.lower() in _LEGE_WAARDEN:
        return ""
    return tekst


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
            all_data.extend(data_handmatig)
    except Exception:
        pass

    return pd.DataFrame(all_data)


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
    cas_col_global = next((col for col in df_stoffen.columns if 'cas' in col.lower()), 'CAS-NUMMER')
    db_stoffen_lijst = []

    for _, row in df_stoffen.drop_duplicates(subset=['SORTEERNAAM NL']).iterrows():
        naam = str(row.get('SORTEERNAAM NL', ''))
        if pd.notnull(naam) and naam.strip() and naam.strip().lower() != 'nan':
            naam = naam.strip()
            db_stoffen_lijst.append(naam)
            cas = str(row.get(cas_col_global, 'Onbekend')).strip()
            if cas.lower() == 'nan' or not cas:
                cas = 'Onbekend'
            weergave_dict[naam] = f"{naam} (CAS: {cas})"

    for naam, data in handmatige_stoffen_data.items():
        cas = str(data.get('CAS-NUMMER', 'Onbekend')).strip()
        if cas.lower() == 'nan' or not cas:
            cas = 'Onbekend'
        weergave_dict[naam] = f"{naam} (CAS: {cas})"

    complete_stoffen_lijst = sorted(list(set(db_stoffen_lijst + list(handmatige_stoffen_data.keys()))))
    return weergave_dict, db_stoffen_lijst, complete_stoffen_lijst
