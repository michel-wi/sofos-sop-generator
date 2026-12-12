import pandas as pd
import streamlit as st

from modules.afval import (
    AFVAL_CATEGORIEEN,
    CAT_7,
    bepaal_afvalcategorie,
    is_anorganisch_fosfaatzout,
    schoon_cas_nummer,
)
from modules.berekeningen import check_cmr_status


def render_tab_invoer(gekozen_stoffen, df_stoffen):
    st.header("Stap 1-3: Basisgegevens & STOP-strategie / Basic Data & STOP Strategy")

    beoordelingen = {}

    if not gekozen_stoffen:
        st.info("Ga naar Tab 1 om stoffen te analyseren of handmatig te selecteren.")

    for stof in gekozen_stoffen:
        if stof in st.session_state['handmatige_stoffen_data']:
            stof_data = st.session_state['handmatige_stoffen_data'][stof]
            is_handmatig = True
        else:
            match_row = df_stoffen[df_stoffen['SORTEERNAAM NL'] == stof]
            if not match_row.empty:
                stof_data = match_row.iloc[0]
                is_handmatig = stof_data.get('is_handmatig', False)
            else:
                stof_data = {}
                is_handmatig = False

        orig_name = stof_data.get('original_name', '')
        if pd.isna(orig_name) or str(orig_name).strip() == '' or str(orig_name).strip().lower() == 'nan':
            display_naam = stof
        else:
            display_naam = f"{stof} ({str(orig_name).strip()})"

        h_zinnen_db = stof_data.get('H-ZINNEN (TEKST', None) if hasattr(stof_data, 'get') else None
        if h_zinnen_db is None or pd.isna(h_zinnen_db) or str(h_zinnen_db).strip() in ('', 'Geen'):
            h_zinnen_db = stof_data.get('H-ZINNEN (TEKST)', 'Geen') if hasattr(stof_data, 'get') else 'Geen'
        if h_zinnen_db is None or pd.isna(h_zinnen_db) or str(h_zinnen_db).strip() == '':
            h_zinnen_db = 'Geen'

        raw_cas = stof_data.get('CAS-NUMMER', '') if hasattr(stof_data, 'get') else ''
        cas_clean = schoon_cas_nummer(raw_cas)
        cas_nummer = cas_clean if cas_clean else 'Onbekend'
        db_cmr = stof_data.get('CMR', '') if hasattr(stof_data, 'get') else ''

        is_cmr = check_cmr_status(h_zinnen_db, db_cmr)

        voorgestelde_afval = bepaal_afvalcategorie(stof, h_zinnen_db, cas_clean)
        try:
            default_afval_idx = AFVAL_CATEGORIEEN.index(voorgestelde_afval)
        except ValueError:
            default_afval_idx = AFVAL_CATEGORIEEN.index(CAT_7)

        st.markdown(f"### ⚙️ {display_naam}")
        if is_handmatig:
            st.caption("*(Handmatig toegevoegde stof / Manually added substance)*")
        if is_cmr:
            st.error("⚠️ **Let op / Notice:** Deze stof is herkend als **CMR-stof / CMR Substance**!")
        st.info(f"**CAS:** {cas_nummer} | **H-zinnen / H-statements:** {h_zinnen_db}")

        c1, c2 = st.columns(2)
        with c1:
            is_vast = st.checkbox("Vaste stof (Firm granules) / Solid substance", value=False, key=f"vast_{stof}")
            st.caption("Vul de dampdruk in volgens SDS rubriek 9 of GESTIS. (Fill in vapor pressure from SDS section 9).")
            dampspanning = st.number_input("Dampdruk / Vapor pressure (hPa)", value=0.0, key=f"damp_{stof}")
            concentratie = st.number_input(
                "Concentratie / Concentration (%)",
                min_value=0.0,
                max_value=100.0,
                value=100.0,
                step=1.0,
                key=f"conc_{stof}",
            )
            st.caption("Vul het percentage uit SDS rubriek 3 in (standaard 100% voor pure stof).")
        with c2:
            h = st.selectbox(
                "Hoeveelheid / Quantity",
                [
                    ("1. Closed system / Gesloten systeem", 0.0),
                    ("2. Very small quantities (1 g or ml), pipetting, weighing / Zeer klein, pipetteren, wegen", 0.03),
                    ("3. Small quantities (10 g or ml), pipette, weigh / Klein (max 10 g/ml), pipetteren, wegen", 0.1),
                    ("4. Cleaning of small objects / Reinigen kleine objecten (max 100 g/ml)", 0.3),
                    ("5. Stir, pour over, immerse / Roeren, overgieten, dompelen (max 1 kg/liter)", 1.0),
                    ("6. Application, removal, coating, brushing / Aanbrengen, coaten (meer dan 1 kg/liter)", 3.0),
                    ("7. Frothing, mixing / Schuimen, mengen (max 1 kg/liter)", 3.0),
                    ("8. Mist / Nevel (meer dan 1 kg/liter)", 10.0),
                ],
                index=1,
                key=f"h_{stof}",
            )

            v = st.selectbox(
                "Ventilatie / Ventilation",
                [
                    ("1. Work in a fume hood / Werk in een zuurkast", 0.03),
                    ("2. Work with point extraction / Werk met puntafzuiging", 0.3),
                    ("3. Work on the table / Werk op tafel", 1.0),
                ],
                index=0,
                key=f"v_{stof}",
            )

            d = st.selectbox(
                "Tijdsduur / Duration",
                [
                    ("a. 1 to 30 minutes at a time / 1 tot 30 minuten per keer", 0.06),
                    ("b. 0.5 to 2 hours at a time / 0.5 tot 2 uur per keer", 0.25),
                    ("c. 2 to 4 hours at a time / 2 tot 4 uur per keer", 0.5),
                    ("d. 4 to 8 hours at a time / 4 tot 8 uur per keer", 1.0),
                ],
                index=0,
                key=f"d_{stof}",
            )

            f = st.selectbox(
                "Frequentie / Frequency",
                [
                    ("a. Once a year / Een keer per jaar", 0.01),
                    ("b. Once a month / Een keer per maand", 0.05),
                    ("c. Once every 2 weeks / Een keer per twee weken", 0.1),
                    ("d. Once a week / Een keer per week", 0.2),
                    ("e. 2 - 3 times a week / 2 tot 3 keer per week", 0.6),
                    ("f. 4 - 5 times a week / 4 tot 5 keer per week", 1.0),
                ],
                index=3,
                key=f"f_{stof}",
            )

        substitutie = st.text_input(
            "Substitutie motivatie (Verplicht bij CMR) / Substitution motivation (Mandatory for CMR):",
            value="Essentieel voor onderzoek, alternatief niet mogelijk / Essential for research, alternative not possible.",
            key=f"sub_{stof}",
        )
        technisch = st.text_input(
            "Technisch / Technical:",
            value="Werken in zuurkast / Work in fume hood.",
            key=f"tech_{stof}",
        )
        organisatorisch = st.text_input(
            "Organisatorisch / Organizational:",
            value="Beperkte tijd / Limited time.",
            key=f"org_{stof}",
        )
        pbm = st.text_input(
            "PBM / PPE:",
            value="Labjas, bril, handschoenen / Lab coat, goggles, gloves.",
            key=f"pbm_{stof}",
        )

        afvalstroom = st.selectbox(
            "Afvalcategorie / Waste category",
            AFVAL_CATEGORIEEN,
            index=default_afval_idx,
            key=f"afval_{stof}",
        )
        if voorgestelde_afval == CAT_7 and is_anorganisch_fosfaatzout(cas_clean):
            st.caption("ℹ️ *Fosfaatoplossing: kies Cat 1 (pH ≤ 7) of Cat 2 (pH > 7) afhankelijk van de pH.*")

        st.divider()
        beoordelingen[stof] = {
            'display_naam': display_naam,
            'cas': cas_nummer,
            'h_zinnen': h_zinnen_db,
            'damp': dampspanning,
            'concentratie': concentratie,
            'vast': is_vast,
            'h_val': h,
            'v_val': v,
            'd_val': d,
            'f_val': f,
            'is_cmr': is_cmr,
            'sub': substitutie,
            'tech': technisch,
            'org': organisatorisch,
            'pbm': pbm,
            'afval': afvalstroom,
            'is_handmatig': is_handmatig,
        }

    return beoordelingen
