import pandas as pd
import streamlit as st
from supabase import create_client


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
