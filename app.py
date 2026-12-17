import streamlit as st

from modules.auth import check_password
from modules.database import (
    bouw_stoffen_overzicht,
    init_connection,
    laad_chemicalien,
    laad_szw_cmr_lijst,
)
from modules.ui.inactiviteit import injecteer_inactiviteit_timer
from modules.ui.tab_invoer import render_tab_invoer
from modules.ui.tab_protocol import render_tab_protocol
from modules.ui.tab_sop import render_tab_sop

st.set_page_config(page_title="WI SOP Generator", layout="wide")
injecteer_inactiviteit_timer()

st.markdown("""
    <style>
    @media print {
        [data-testid="stSidebar"] { display: none !important; }
    }
    </style>
""", unsafe_allow_html=True)

if 'handmatige_stoffen_data' not in st.session_state:
    st.session_state['handmatige_stoffen_data'] = {}
st.session_state.setdefault('sds_prefill_pending', {})
st.session_state.setdefault('sds_sessie_overrides', {})
st.session_state.setdefault('pending_selectie_stoffen', [])
st.session_state.setdefault('protocol_sds_synoniemen', {})

if not check_password():
    st.stop()

supabase_client = init_connection()
df_stoffen = laad_chemicalien(supabase_client)
szw_index = laad_szw_cmr_lijst(supabase_client)

if df_stoffen.empty:
    st.error("Databasefout. Controleer je Secrets en verbinding.")
    st.stop()

weergave_dict, db_stoffen_lijst, complete_stoffen_lijst = bouw_stoffen_overzicht(
    df_stoffen,
    st.session_state['handmatige_stoffen_data'],
)

tab1, tab2, tab3 = st.tabs(["📄 NLP Protocol Upload", "📝 Stap 1-3: Invoer / Input", "🖨️ Stap 4: SOP Document"])

with tab1:
    gekozen_stoffen = render_tab_protocol(
        df_stoffen,
        supabase_client,
        weergave_dict,
        db_stoffen_lijst,
        complete_stoffen_lijst,
        szw_index=szw_index,
    )

with tab2:
    beoordelingen = render_tab_invoer(
        gekozen_stoffen,
        df_stoffen,
        supabase_client=supabase_client,
        szw_index=szw_index,
    )

with tab3:
    render_tab_sop(
        gekozen_stoffen,
        beoordelingen,
        supabase_client=supabase_client,
        szw_index=szw_index,
        df_stoffen=df_stoffen,
    )
