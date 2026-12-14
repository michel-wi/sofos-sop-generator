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
from modules.msds_reader import (
    analyseer_sds_pdf,
    merge_sofos_met_sds,
    zoek_component_in_sds,
)


def _format_behouden_sofos_tekst(merge_info: dict) -> str:
    delen = []
    if merge_info.get("alleen_in_sofos_h_zinnen"):
        delen.append(f"H-zinnen: {', '.join(merge_info['alleen_in_sofos_h_zinnen'])}")
    if merge_info.get("cmr_alleen_in_sofos"):
        delen.append("CMR-markering")
    return " | ".join(delen)


def render_tab_invoer(gekozen_stoffen, df_stoffen):
    st.session_state.setdefault("sds_prefill_pending", {})
    st.session_state.setdefault("sds_sessie_overrides", {})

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

        orig_name = stof_data.get('original_name', '') if hasattr(stof_data, 'get') else ''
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

        sofos_is_cmr = check_cmr_status(h_zinnen_db, db_cmr)
        override = st.session_state["sds_sessie_overrides"].get(stof)
        effectieve_h_zinnen = (
            override["h_zinnen_tekst"]
            if override and override.get("h_zinnen_tekst")
            else h_zinnen_db
        )
        effectieve_is_cmr = bool(sofos_is_cmr or (override.get("is_cmr", False) if override else False))

        # Pas eventuele vooraf ingevulde SDS-waarden toe vóór het aanmaken van de widgets.
        pending = st.session_state["sds_prefill_pending"].pop(stof, None)
        if pending:
            if pending.get("is_vast") is not None:
                st.session_state[f"vast_{stof}"] = bool(pending["is_vast"])
            if pending.get("dampspanning_hpa") is not None:
                st.session_state[f"damp_{stof}"] = float(max(0.0, pending["dampspanning_hpa"]))
            if pending.get("concentratie_pct") is not None:
                st.session_state[f"conc_{stof}"] = float(max(0.0, min(100.0, pending["concentratie_pct"])))
            if "vlampunt_c" in pending:
                if pending["vlampunt_c"] is not None:
                    st.session_state[f"vlampunt_{stof}"] = float(pending["vlampunt_c"])
                else:
                    st.session_state.pop(f"vlampunt_{stof}", None)
            voorgestelde_afval_prefill = bepaal_afvalcategorie(
                stof,
                effectieve_h_zinnen,
                cas_clean,
                vlampunt_c=pending.get("vlampunt_c"),
            )
            st.session_state[f"afval_{stof}"] = voorgestelde_afval_prefill

        st.markdown(f"### ⚙️ {display_naam}")
        if is_handmatig:
            st.caption("*(Handmatig toegevoegde stof / Manually added substance)*")
        if effectieve_is_cmr:
            st.error("⚠️ **Let op / Notice:** Deze stof is herkend als **CMR-stof / CMR Substance**!")
        st.info(f"**CAS:** {cas_nummer} | **H-zinnen / H-statements:** {effectieve_h_zinnen}")

        if override and override.get("heeft_sofos_behouden_melding"):
            behouden_txt = _format_behouden_sofos_tekst(override)
            st.info(f"ℹ️ **Aanwezig in SOFOS, niet op SDS — blijft behouden** ({behouden_txt})")

        if st.session_state.pop(f"tab2_sds_applied_{stof}", False):
            st.success("SDS-waarden overgenomen in de huidige sessie (SOFOS-database blijft ongewijzigd).")

        with st.expander("📄 Aanvullen vanuit SDS (PDF) / Enrich from SDS (PDF)"):
            sds_upload = st.file_uploader(
                "Upload leveranciers-SDS (PDF) voor deze stof",
                type=["pdf"],
                key=f"tab2_sds_upload_{stof}",
            )
            if st.button("Analyseer SDS (PDF)", key=f"tab2_sds_analyse_{stof}", disabled=sds_upload is None):
                with st.spinner("SDS-PDF analyseren met Gemini..."):
                    try:
                        st.session_state[f"tab2_sds_result_{stof}"] = analyseer_sds_pdf(sds_upload.getvalue())
                    except Exception as exc:
                        st.error(f"Kon SDS niet analyseren: {exc}")

            sds_res = st.session_state.get(f"tab2_sds_result_{stof}")
            if sds_res is not None:
                if sds_res.type_product == "mengsel":
                    comp_match = zoek_component_in_sds(sds_res, stof, cas_clean)
                    if comp_match:
                        preview_conc = float(comp_match.concentratie_pct)
                        preview_sds_h = comp_match.h_zinnen
                        st.caption(
                            f"Mengsel-SDS gedetecteerd (`{sds_res.productnaam}`): component gematcht als "
                            f"**{comp_match.naam}** ({comp_match.concentratie_tekst or f'{preview_conc:g}%'})."
                        )
                    else:
                        preview_conc = 100.0
                        preview_sds_h = sds_res.h_zinnen
                        st.warning(
                            f"Mengsel-SDS `{sds_res.productnaam}` bevat geen directe CAS/naam-match voor `{stof}` "
                            "in Rubriek 3; algemene waarden uit Rubriek 2/9 worden getoond."
                        )
                else:
                    preview_conc = (
                        float(sds_res.componenten[0].concentratie_pct)
                        if sds_res.componenten
                        else 100.0
                    )
                    preview_sds_h = sds_res.h_zinnen

                merge_vs_sofos = merge_sofos_met_sds(h_zinnen_db, sofos_is_cmr, preview_sds_h)

                p1, p2, p3, p4 = st.columns(4)
                p1.metric(
                    "Dampdruk (hPa)",
                    f"{sds_res.dampspanning_hpa:g}" if sds_res.dampspanning_hpa is not None else "Niet vermeld",
                )
                p2.metric("Aggregatietoestand", "Vaste stof" if sds_res.is_vast else "Vloeistof")
                p3.metric("Concentratie (%)", f"{preview_conc:g}%")
                p4.metric(
                    "Vlampunt (°C)",
                    f"{sds_res.vlampunt_c:g}" if sds_res.vlampunt_c is not None else "Niet vermeld",
                )

                nieuwe_h_txt = (
                    ", ".join(merge_vs_sofos["toegevoegde_h_zinnen"])
                    if merge_vs_sofos["toegevoegde_h_zinnen"]
                    else "Geen nieuwe H-zinnen"
                )
                if merge_vs_sofos["cmr_nieuw_door_sds"]:
                    cmr_impact_txt = "CMR wordt AANGEZET door SDS ⚠️"
                elif merge_vs_sofos["is_cmr"]:
                    cmr_impact_txt = "CMR blijft AAN"
                else:
                    cmr_impact_txt = "Geen CMR"

                st.write(f"**Nieuwe H-zinnen vanuit SDS:** {nieuwe_h_txt} | **CMR-impact:** {cmr_impact_txt}")
                if sds_res.h_zinnen_afgeleid_uit_tekst:
                    st.caption("ℹ️ *H-zinnen afgeleid uit US OSHA/GHS-gevarenzinnen — controleer a.u.b.*")

                if merge_vs_sofos["heeft_sofos_behouden_melding"]:
                    behouden_txt = _format_behouden_sofos_tekst(merge_vs_sofos)
                    st.info(f"ℹ️ **Aanwezig in SOFOS, niet op SDS — blijft behouden** ({behouden_txt})")

                if st.button("Waarden overnemen", type="primary", key=f"tab2_sds_apply_{stof}"):
                    basis_h = effectieve_h_zinnen if override else h_zinnen_db
                    basis_cmr = effectieve_is_cmr if override else sofos_is_cmr
                    nieuwe_override = merge_sofos_met_sds(basis_h, basis_cmr, preview_sds_h)
                    nieuwe_override["alleen_in_sofos_h_zinnen"] = merge_vs_sofos["alleen_in_sofos_h_zinnen"]
                    nieuwe_override["cmr_alleen_in_sofos"] = merge_vs_sofos["cmr_alleen_in_sofos"]
                    nieuwe_override["heeft_sofos_behouden_melding"] = merge_vs_sofos["heeft_sofos_behouden_melding"]

                    st.session_state["sds_sessie_overrides"][stof] = nieuwe_override
                    st.session_state["sds_prefill_pending"][stof] = {
                        "is_vast": bool(sds_res.is_vast),
                        "dampspanning_hpa": sds_res.dampspanning_hpa,
                        "concentratie_pct": preview_conc,
                        "vlampunt_c": sds_res.vlampunt_c,
                    }
                    st.session_state[f"tab2_sds_applied_{stof}"] = True
                    st.rerun()

        st.session_state.setdefault(f"vast_{stof}", False)
        st.session_state.setdefault(f"damp_{stof}", 0.0)
        st.session_state.setdefault(f"conc_{stof}", 100.0)

        c1, c2 = st.columns(2)
        with c1:
            is_vast = st.checkbox(
                "Vaste stof (Firm granules) / Solid substance",
                key=f"vast_{stof}",
            )
            st.caption("Vul de dampdruk in volgens SDS rubriek 9 of GESTIS. (Fill in vapor pressure from SDS section 9).")
            dampspanning = st.number_input(
                "Dampdruk / Vapor pressure (hPa)",
                min_value=0.0,
                key=f"damp_{stof}",
            )
            concentratie = st.number_input(
                "Concentratie / Concentration (%)",
                min_value=0.0,
                max_value=100.0,
                step=1.0,
                key=f"conc_{stof}",
            )
            st.caption("Vul het percentage uit SDS rubriek 3 in (standaard 100% voor pure stof).")
            vlampunt_key = f"vlampunt_{stof}"
            if vlampunt_key in st.session_state:
                vlampunt_c = st.number_input(
                    "Vlampunt / Flash point (°C)",
                    step=1.0,
                    format="%.1f",
                    placeholder="Onbekend / N.v.t.",
                    key=vlampunt_key,
                )
            else:
                vlampunt_c = st.number_input(
                    "Vlampunt / Flash point (°C)",
                    value=None,
                    step=1.0,
                    format="%.1f",
                    placeholder="Onbekend / N.v.t.",
                    key=vlampunt_key,
                )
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

        voorgestelde_afval = bepaal_afvalcategorie(
            stof,
            effectieve_h_zinnen,
            cas_clean,
            vlampunt_c=vlampunt_c,
        )
        if voorgestelde_afval not in AFVAL_CATEGORIEEN:
            voorgestelde_afval = CAT_7
        afval_key = f"afval_{stof}"
        if afval_key not in st.session_state or st.session_state[afval_key] not in AFVAL_CATEGORIEEN:
            st.session_state[afval_key] = voorgestelde_afval

        afvalstroom = st.selectbox(
            "Afvalcategorie / Waste category",
            AFVAL_CATEGORIEEN,
            key=afval_key,
        )
        if voorgestelde_afval == CAT_7 and is_anorganisch_fosfaatzout(cas_clean):
            st.caption("ℹ️ *Fosfaatoplossing: kies Cat 1 (pH ≤ 7) of Cat 2 (pH > 7) afhankelijk van de pH.*")

        st.divider()
        beoordelingen[stof] = {
            'display_naam': display_naam,
            'cas': cas_nummer,
            'h_zinnen': effectieve_h_zinnen,
            'damp': dampspanning,
            'concentratie': concentratie,
            'vlampunt_c': vlampunt_c,
            'vast': is_vast,
            'h_val': h,
            'v_val': v,
            'd_val': d,
            'f_val': f,
            'is_cmr': effectieve_is_cmr,
            'sub': substitutie,
            'tech': technisch,
            'org': organisatorisch,
            'pbm': pbm,
            'afval': afvalstroom,
            'is_handmatig': is_handmatig,
        }

    return beoordelingen
