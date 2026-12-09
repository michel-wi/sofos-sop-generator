import streamlit as st

from modules.berekeningen import check_cmr_status
from modules.database import sla_handmatige_stof_op
from modules.nlp import extract_text_from_pdf, vind_stoffen_in_tekst


def render_tab_protocol(df_stoffen, supabase_client, weergave_dict, db_stoffen_lijst, complete_stoffen_lijst):
    st.header("Document of Protocol Analyseren / Analyze Document")
    upload_file = st.file_uploader("Upload PDF of TXT bestand / Upload file", type=['pdf', 'txt'])
    plak_tekst = st.text_area("Of plak hier direct de tekst (NL / EN):", height=150)

    geanalyseerde_tekst = ""
    if upload_file:
        if upload_file.name.endswith('.pdf'):
            geanalyseerde_tekst = extract_text_from_pdf(upload_file)
        elif upload_file.name.endswith('.txt'):
            geanalyseerde_tekst = upload_file.read().decode('utf-8')
    elif plak_tekst:
        geanalyseerde_tekst = plak_tekst

    if geanalyseerde_tekst:
        st.session_state['protocol_tekst'] = geanalyseerde_tekst
        if st.button("Analyseer Tekst / Analyze Text", type="primary"):
            gevonden = vind_stoffen_in_tekst(
                geanalyseerde_tekst,
                df_stoffen,
                st.session_state['handmatige_stoffen_data'],
            )
            if gevonden:
                st.success(f"Gevonden stoffen / Found substances: {', '.join(gevonden)}")
                st.session_state['gevonden_stoffen'] = gevonden
                st.info("Stoffen zijn hieronder geselecteerd. / Substances are selected below.")
            else:
                st.warning("Geen bekende stoffen gevonden. / No known substances found.")

    st.markdown("---")
    st.subheader("Stoffen Beheren & Selecteren / Manage & Select Substances")

    standaard_stoffen = st.session_state.get('gevonden_stoffen', [])

    gekozen_stoffen = st.multiselect(
        "Stoffen voor dit protocol (Zoek op naam of CAS-nummer) / Substances for this protocol:",
        complete_stoffen_lijst,
        default=[s for s in standaard_stoffen if s in complete_stoffen_lijst],
        format_func=lambda x: weergave_dict.get(x, x),
    )

    with st.expander("➕ Stof ontbreekt? Voeg handmatig toe / Substance missing? Add manually"):
        st.info("Let op: Raadpleeg altijd het SDS van de leverancier.")

        new_naam = st.text_input("Stofnaam / Afkorting (Substance name)")
        is_synoniem = st.checkbox("Other name (Vink aan als dit een synoniem of afkorting is)")

        final_orig = ""
        final_cas = ""
        final_h = ""
        final_cmr = "Uitgevinkt"

        if is_synoniem:
            koppel_keuze = st.selectbox(
                "Koppel aan bestaande stof (Zoek op original name of CAS):",
                ["-- Handmatig invoeren --"] + sorted(db_stoffen_lijst),
                format_func=lambda x: weergave_dict.get(x, x),
            )

            if koppel_keuze != "-- Handmatig invoeren --":
                match_row = df_stoffen[df_stoffen['SORTEERNAAM NL'] == koppel_keuze].iloc[0]

                final_orig = koppel_keuze
                final_cas = str(match_row.get('CAS-NUMMER', ''))
                final_h = str(match_row.get('H-ZINNEN (TEKST)', ''))
                is_cmr_calc = check_cmr_status(final_h, match_row.get('CMR', ''))
                final_cmr = "Aangevinkt" if is_cmr_calc else "Uitgevinkt"

                st.text_input("Original name (Oorspronkelijke naam)", value=final_orig, disabled=True)
                st.text_input("CAS-nummer", value=final_cas, disabled=True)
                st.text_input("H-zinnen", value=final_h, disabled=True)
                st.checkbox("Is dit een CMR-stof?", value=is_cmr_calc, disabled=True)
            else:
                final_orig = st.text_input("Original name (Oorspronkelijke naam)")
                final_cas = st.text_input("CAS-nummer / CAS number")
                final_h = st.text_input("H-zinnen (bijv. H225, H319) / H-statements")
                user_cmr = st.checkbox("Is dit een CMR-stof? / Is this a CMR substance?")
                final_cmr = "Aangevinkt" if user_cmr else "Uitgevinkt"
        else:
            final_cas = st.text_input("CAS-nummer / CAS number")
            final_h = st.text_input("H-zinnen (bijv. H225, H319) / H-statements")
            user_cmr = st.checkbox("Is dit een CMR-stof? / Is this a CMR substance?")
            final_cmr = "Aangevinkt" if user_cmr else "Uitgevinkt"

        if st.button("Toevoegen aan database / Add to database"):
            if new_naam:
                st.session_state['handmatige_stoffen_data'][new_naam] = {
                    'CAS-NUMMER': final_cas,
                    'H-ZINNEN (TEKST)': final_h,
                    'CMR': final_cmr,
                    'is_handmatig': True,
                    'original_name': final_orig,
                }
                if supabase_client:
                    try:
                        sla_handmatige_stof_op(
                            supabase_client,
                            new_naam,
                            final_cas,
                            final_h,
                            final_cmr,
                            final_orig,
                        )
                        st.success(f"{new_naam} is succesvol opgeslagen in de database!")
                    except Exception:
                        st.warning(
                            "Let op: Tabel 'handmatige_chemicalien' mist mogelijk nog de kolom 'original_name'. Stof is lokaal toegevoegd."
                        )
                st.rerun()

    return gekozen_stoffen
