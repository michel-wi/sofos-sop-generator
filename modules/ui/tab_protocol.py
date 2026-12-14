import streamlit as st

from modules.berekeningen import check_cmr_status
from modules.database import sla_handmatige_stof_op
from modules.msds_reader import (
    SdsAnalyseResultaat,
    analyseer_sds_pdf,
    koppel_component_aan_database,
    merge_sofos_met_sds,
    normaliseer_h_zinnen,
)
from modules.nlp import extract_text_from_pdf, vind_stoffen_in_tekst


def _voeg_toe_aan_pending_selectie(stofnaam: str):
    pending = st.session_state.setdefault("pending_selectie_stoffen", [])
    if stofnaam and stofnaam not in pending:
        pending.append(stofnaam)


def _verwijder_uit_pending_selectie(stofnaam: str):
    if not stofnaam:
        return
    verwijder = st.session_state.setdefault("pending_verwijder_stoffen", [])
    if stofnaam not in verwijder:
        verwijder.append(stofnaam)
    pending = st.session_state.setdefault("pending_selectie_stoffen", [])
    if stofnaam in pending:
        pending.remove(stofnaam)


def _format_kandidaat_label(kandidaat: dict) -> str:
    naam = kandidaat["sorteernaam"]
    if kandidaat.get("is_mengsel"):
        return f"{naam} [mengsel]"
    return naam


def _sla_stof_optioneel_op(supabase_client, naam: str, cas: str, h_tekst: str, cmr_str: str, orig: str = "") -> bool:
    if not supabase_client:
        return False
    try:
        sla_handmatige_stof_op(supabase_client, naam, cas, h_tekst, cmr_str, orig)
        return True
    except Exception:
        return False


def _render_sds_controlescherm(
    resultaat: SdsAnalyseResultaat,
    bestandsnaam: str,
    run_id: int,
    df_stoffen,
    supabase_client,
):
    st.markdown("---")
    top_col1, top_col2 = st.columns([4, 1])
    with top_col1:
        type_label = "Zuivere stof / Pure substance" if resultaat.type_product == "zuivere_stof" else "Mengsel / Mixture"
        st.subheader(f"Controlescherm SDS: {resultaat.productnaam}")
        st.caption(f"Bestand: `{bestandsnaam}` | Type (Rubriek 3): **{type_label}**")
    with top_col2:
        if st.button("Wissen / Clear", key=f"tab1_sds_clear_{run_id}"):
            st.session_state.pop("tab1_sds_result", None)
            st.session_state.pop("tab1_sds_filename", None)
            st.rerun()

    h_zinnen_top = ", ".join(resultaat.h_zinnen) if resultaat.h_zinnen else "Geen"
    agg_label = "Vaste stof / Solid" if resultaat.is_vast else "Vloeistof / Liquid"
    damp_label = f"{resultaat.dampspanning_hpa:g} hPa" if resultaat.dampspanning_hpa is not None else "Niet vermeld"
    vlampunt_label = f"{resultaat.vlampunt_c:g} °C" if resultaat.vlampunt_c is not None else "Niet vermeld"

    if resultaat.type_product == "zuivere_stof":
        zuiver_conc = 100.0
        if resultaat.componenten:
            zuiver_conc = resultaat.componenten[0].concentratie_pct
        is_cmr_sds = check_cmr_status(resultaat.h_zinnen, "")

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("CAS-nummer", resultaat.cas_nummer or "Onbekend")
        m2.metric("Aggregatietoestand", agg_label)
        m3.metric("Dampdruk (20-25 °C)", damp_label)
        m4.metric("Vlampunt", vlampunt_label)

        st.write(
            f"**H-zinnen (Rubriek 2):** {h_zinnen_top} | "
            f"**CMR (SDS):** {'Ja ⚠️' if is_cmr_sds else 'Nee'} | "
            f"**Concentratie:** {zuiver_conc:g}%"
            + (f" | **OEL:** {resultaat.oel_mg_m3:g} mg/m³" if resultaat.oel_mg_m3 is not None else "")
        )
        if resultaat.h_zinnen_afgeleid_uit_tekst:
            st.caption("ℹ️ *H-zinnen afgeleid uit US OSHA/GHS-gevarenzinnen — controleer a.u.b.*")

        db_match = koppel_component_aan_database(resultaat.cas_nummer, resultaat.productnaam, df_stoffen)
        if db_match:
            kandidaten = db_match.get("kandidaten", [db_match])
            if len(kandidaten) > 1:
                gekozen_idx = st.selectbox(
                    f"SOFOS-match ({len(kandidaten)} kandidaten op CAS — best gerankte voorgeselecteerd):",
                    options=list(range(len(kandidaten))),
                    index=0,
                    format_func=lambda i: _format_kandidaat_label(kandidaten[i]),
                    key=f"tab1_sds_pure_match_{run_id}",
                )
                db_match = kandidaten[gekozen_idx]

            st.success(
                f"✅ **SOFOS-match: {db_match['sorteernaam']}** "
                f"(via {db_match['match_type'].upper()}, CAS: {db_match['cas_nummer'] or 'Onbekend'})"
            )
            merge_info = merge_sofos_met_sds(db_match["h_zinnen"], db_match["cmr"], resultaat.h_zinnen)
            st.write(
                f"**SOFOS H-zinnen:** {db_match['h_zinnen']} | "
                f"**Samengevoegde H-zinnen (additief):** {merge_info['h_zinnen_tekst']} | "
                f"**CMR-status:** {'Ja ⚠️' if merge_info['is_cmr'] else 'Nee'}"
            )
            if merge_info["heeft_sofos_behouden_melding"]:
                behouden_delen = []
                if merge_info["alleen_in_sofos_h_zinnen"]:
                    behouden_delen.append(f"H-zinnen: {', '.join(merge_info['alleen_in_sofos_h_zinnen'])}")
                if merge_info["cmr_alleen_in_sofos"]:
                    behouden_delen.append("CMR-markering")
                st.info(
                    "ℹ️ **Aanwezig in SOFOS, niet op SDS — blijft behouden:** "
                    + " | ".join(behouden_delen)
                )

            if st.button(
                "✅ Toevoegen aan selectie & vooraf invullen voor Tab 2",
                type="primary",
                key=f"tab1_sds_add_sofos_{run_id}",
            ):
                doel_naam = db_match["sorteernaam"]
                _voeg_toe_aan_pending_selectie(doel_naam)
                st.session_state["sds_sessie_overrides"][doel_naam] = merge_info
                st.session_state["sds_prefill_pending"][doel_naam] = {
                    "is_vast": bool(resultaat.is_vast),
                    "dampspanning_hpa": resultaat.dampspanning_hpa,
                    "concentratie_pct": float(zuiver_conc),
                    "vlampunt_c": resultaat.vlampunt_c,
                }
                st.session_state["tab1_sds_feedback"] = f"'{doel_naam}' toegevoegd aan selectie en vooraf ingevuld voor Tab 2."
                st.rerun()
        else:
            st.info("🆕 **Nieuwe stof (niet gevonden in SOFOS):** controleer de velden hieronder voordat je toevoegt.")
            c_n1, c_n2 = st.columns(2)
            with c_n1:
                edit_naam = st.text_input(
                    "SORTEERNAAM NL / Stofnaam",
                    value=resultaat.productnaam,
                    key=f"tab1_sds_new_naam_{run_id}",
                )
                edit_cas = st.text_input(
                    "CAS-NUMMER",
                    value=resultaat.cas_nummer or "",
                    key=f"tab1_sds_new_cas_{run_id}",
                )
            with c_n2:
                edit_h = st.text_input(
                    "H-ZINNEN (TEKST)",
                    value=", ".join(resultaat.h_zinnen),
                    key=f"tab1_sds_new_h_{run_id}",
                )
                edit_cmr = st.checkbox(
                    "CMR-stof (automatisch o.b.v. H340/H341/H350/H351/H360/H361/H362)",
                    value=check_cmr_status(edit_h, ""),
                    key=f"tab1_sds_new_cmr_{run_id}",
                )

            btn_c1, btn_c2 = st.columns(2)
            with btn_c1:
                if st.button(
                    "💾 Opslaan in handmatige_chemicalien & toevoegen aan selectie",
                    type="primary",
                    key=f"tab1_sds_save_new_{run_id}",
                ):
                    naam_clean = edit_naam.strip()
                    if not naam_clean:
                        st.warning("Vul een stofnaam in.")
                    else:
                        h_norm = ", ".join(normaliseer_h_zinnen(edit_h)) or (edit_h.strip() or "Geen")
                        cmr_bool = bool(edit_cmr or check_cmr_status(h_norm, ""))
                        cmr_str = "Aangevinkt" if cmr_bool else "Uitgevinkt"
                        st.session_state["handmatige_stoffen_data"][naam_clean] = {
                            "CAS-NUMMER": edit_cas.strip(),
                            "H-ZINNEN (TEKST)": h_norm,
                            "CMR": cmr_str,
                            "is_handmatig": True,
                            "original_name": "",
                        }
                        opgeslagen = _sla_stof_optioneel_op(
                            supabase_client, naam_clean, edit_cas.strip(), h_norm, cmr_str, ""
                        )
                        _voeg_toe_aan_pending_selectie(naam_clean)
                        st.session_state["sds_prefill_pending"][naam_clean] = {
                            "is_vast": bool(resultaat.is_vast),
                            "dampspanning_hpa": resultaat.dampspanning_hpa,
                            "concentratie_pct": float(zuiver_conc),
                            "vlampunt_c": resultaat.vlampunt_c,
                        }
                        if opgeslagen:
                            st.session_state["tab1_sds_feedback"] = (
                                f"'{naam_clean}' opgeslagen in handmatige_chemicalien en toegevoegd aan selectie."
                            )
                        else:
                            st.session_state["tab1_sds_feedback"] = (
                                f"'{naam_clean}' lokaal toegevoegd aan selectie (Supabase-opslag niet beschikbaar/mislukt)."
                            )
                        st.rerun()
            with btn_c2:
                if st.button(
                    "➕ Alleen voor deze sessie toevoegen aan selectie",
                    key=f"tab1_sds_session_new_{run_id}",
                ):
                    naam_clean = edit_naam.strip()
                    if not naam_clean:
                        st.warning("Vul een stofnaam in.")
                    else:
                        h_norm = ", ".join(normaliseer_h_zinnen(edit_h)) or (edit_h.strip() or "Geen")
                        cmr_bool = bool(edit_cmr or check_cmr_status(h_norm, ""))
                        cmr_str = "Aangevinkt" if cmr_bool else "Uitgevinkt"
                        st.session_state["handmatige_stoffen_data"][naam_clean] = {
                            "CAS-NUMMER": edit_cas.strip(),
                            "H-ZINNEN (TEKST)": h_norm,
                            "CMR": cmr_str,
                            "is_handmatig": True,
                            "original_name": "",
                        }
                        _voeg_toe_aan_pending_selectie(naam_clean)
                        st.session_state["sds_prefill_pending"][naam_clean] = {
                            "is_vast": bool(resultaat.is_vast),
                            "dampspanning_hpa": resultaat.dampspanning_hpa,
                            "concentratie_pct": float(zuiver_conc),
                            "vlampunt_c": resultaat.vlampunt_c,
                        }
                        st.session_state["tab1_sds_feedback"] = (
                            f"'{naam_clean}' voor deze sessie toegevoegd aan selectie."
                        )
                        st.rerun()
        return

    # Mengsel-controlescherm
    is_cmr_mengsel = check_cmr_status(resultaat.h_zinnen, "")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Product (Rubriek 1)", resultaat.productnaam)
    m2.metric("Aggregatietoestand", agg_label)
    m3.metric("Dampdruk (20-25 °C)", damp_label)
    m4.metric("Vlampunt", vlampunt_label)
    st.write(
        f"**Mengsel H-zinnen (Rubriek 2):** {h_zinnen_top} | "
        f"**CMR (Rubriek 2):** {'Ja ⚠️' if is_cmr_mengsel else 'Nee'}"
    )
    if resultaat.h_zinnen_afgeleid_uit_tekst:
        st.caption("ℹ️ *H-zinnen afgeleid uit US OSHA/GHS-gevarenzinnen — controleer a.u.b.*")

    st.markdown("#### Componenten uit Rubriek 3 (Samenstelling)")
    component_keuzes = []
    if not resultaat.componenten:
        st.warning("Geen afzonderlijke componenten gevonden in Rubriek 3. Je kunt het mengsel als één geheel opnemen.")
    else:
        for idx, comp in enumerate(resultaat.componenten):
            db_match = koppel_component_aan_database(comp.cas_nummer, comp.naam, df_stoffen)
            kandidaten = db_match.get("kandidaten", [db_match]) if db_match else []
            comp_h_tekst = ", ".join(comp.h_zinnen) if comp.h_zinnen else "Geen"
            comp_cmr = check_cmr_status(comp.h_zinnen, "")

            row_cols = st.columns([0.5, 2.0, 1.2, 2.1, 2.2])
            with row_cols[0]:
                gekozen = st.checkbox(
                    "Selecteer",
                    value=True,
                    key=f"tab1_sds_comp_chk_{run_id}_{idx}",
                    label_visibility="collapsed",
                )
            with row_cols[1]:
                st.markdown(f"**{comp.naam}**")
                st.caption(f"CAS: {comp.cas_nummer or 'Onbekend'} | Bereik: `{comp.concentratie_tekst or '-'}`")
            with row_cols[2]:
                pct = st.number_input(
                    "Reken-%",
                    min_value=0.0,
                    max_value=100.0,
                    value=float(comp.concentratie_pct),
                    step=1.0,
                    key=f"tab1_sds_comp_pct_{run_id}_{idx}",
                )
            with row_cols[3]:
                if len(kandidaten) > 1:
                    st.caption(f"SOFOS-match ({len(kandidaten)} opties op CAS):")
                    gekozen_kand_idx = st.selectbox(
                        "SOFOS-match",
                        options=list(range(len(kandidaten))),
                        index=0,
                        format_func=lambda i, k_list=kandidaten: _format_kandidaat_label(k_list[i]),
                        key=f"tab1_sds_comp_match_{run_id}_{idx}",
                        label_visibility="collapsed",
                    )
                    gekozen_match = kandidaten[gekozen_kand_idx]
                    st.caption(f"Gekozen: **{gekozen_match['sorteernaam']}**")
                elif len(kandidaten) == 1:
                    gekozen_match = kandidaten[0]
                    st.success(f"SOFOS-match: {gekozen_match['sorteernaam']}")
                else:
                    gekozen_match = None
                    st.info("Nieuw")
                    st.caption("Niet in SOFOS")
            with row_cols[4]:
                st.caption(f"**SDS H:** {comp_h_tekst}" + (" | **CMR ⚠️**" if comp_cmr else ""))
                if gekozen_match:
                    merge_preview = merge_sofos_met_sds(
                        gekozen_match["h_zinnen"], gekozen_match["cmr"], comp.h_zinnen
                    )
                    if merge_preview["heeft_sofos_behouden_melding"]:
                        st.caption("ℹ️ *SOFOS heeft extra gevaren/CMR — blijft behouden.*")

            component_keuzes.append((gekozen, comp, pct, gekozen_match))

    opt_save_new = st.checkbox(
        "Nieuwe (niet-SOFOS) componenten / mengsel ook opslaan in `handmatige_chemicalien`",
        value=False,
        key=f"tab1_sds_save_mix_db_{run_id}",
    )

    act_col1, act_col2 = st.columns(2)
    with act_col1:
        if st.button(
            "Uitsplitsen naar losse componenten (aanbevolen)",
            type="primary",
            disabled=not bool(resultaat.componenten),
            key=f"tab1_sds_split_mix_{run_id}",
        ):
            toegevoegd = []
            for gekozen, comp, pct, db_match in component_keuzes:
                if not gekozen:
                    continue
                if db_match:
                    doel_naam = db_match["sorteernaam"]
                    merge_info = merge_sofos_met_sds(db_match["h_zinnen"], db_match["cmr"], comp.h_zinnen)
                    st.session_state["sds_sessie_overrides"][doel_naam] = merge_info
                else:
                    doel_naam = comp.naam.strip()
                    if not doel_naam:
                        continue
                    h_tekst = ", ".join(comp.h_zinnen) if comp.h_zinnen else "Geen"
                    cmr_str = "Aangevinkt" if check_cmr_status(comp.h_zinnen, "") else "Uitgevinkt"
                    st.session_state["handmatige_stoffen_data"][doel_naam] = {
                        "CAS-NUMMER": comp.cas_nummer or "",
                        "H-ZINNEN (TEKST)": h_tekst,
                        "CMR": cmr_str,
                        "is_handmatig": True,
                        "original_name": "",
                    }
                    if opt_save_new:
                        _sla_stof_optioneel_op(
                            supabase_client,
                            doel_naam,
                            comp.cas_nummer or "",
                            h_tekst,
                            cmr_str,
                            "",
                        )

                _voeg_toe_aan_pending_selectie(doel_naam)
                st.session_state["sds_prefill_pending"][doel_naam] = {
                    "is_vast": bool(resultaat.is_vast),
                    "dampspanning_hpa": resultaat.dampspanning_hpa,
                    "concentratie_pct": float(pct),
                    "vlampunt_c": resultaat.vlampunt_c,
                }
                toegevoegd.append(doel_naam)

            if toegevoegd:
                mengsel_naam = resultaat.productnaam.strip()
                if mengsel_naam and mengsel_naam not in toegevoegd:
                    _verwijder_uit_pending_selectie(mengsel_naam)
                st.session_state["tab1_sds_feedback"] = (
                    f"Mengsel uitgesplitst en {len(toegevoegd)} component(en) toegevoegd: {', '.join(toegevoegd)}."
                )
                st.rerun()
            else:
                st.warning("Vink minimaal één component aan om uit te splitsen.")

    with act_col2:
        if st.button(
            "Als één geheel mengsel opnemen",
            key=f"tab1_sds_whole_mix_{run_id}",
        ):
            mengsel_naam = resultaat.productnaam.strip()
            h_tekst = ", ".join(resultaat.h_zinnen) if resultaat.h_zinnen else "Geen"
            cmr_str = "Aangevinkt" if check_cmr_status(resultaat.h_zinnen, "") else "Uitgevinkt"
            st.session_state["handmatige_stoffen_data"][mengsel_naam] = {
                "CAS-NUMMER": resultaat.cas_nummer or "",
                "H-ZINNEN (TEKST)": h_tekst,
                "CMR": cmr_str,
                "is_handmatig": True,
                "original_name": "",
            }
            if opt_save_new:
                _sla_stof_optioneel_op(
                    supabase_client,
                    mengsel_naam,
                    resultaat.cas_nummer or "",
                    h_tekst,
                    cmr_str,
                    "",
                )
            _voeg_toe_aan_pending_selectie(mengsel_naam)
            st.session_state["sds_prefill_pending"][mengsel_naam] = {
                "is_vast": bool(resultaat.is_vast),
                "dampspanning_hpa": resultaat.dampspanning_hpa,
                "concentratie_pct": 100.0,
                "vlampunt_c": resultaat.vlampunt_c,
            }
            st.session_state["tab1_sds_feedback"] = f"Mengsel '{mengsel_naam}' als één geheel toegevoegd."
            st.rerun()


def render_tab_protocol(df_stoffen, supabase_client, weergave_dict, db_stoffen_lijst, complete_stoffen_lijst):
    st.session_state.setdefault("sds_prefill_pending", {})
    st.session_state.setdefault("sds_sessie_overrides", {})
    st.session_state.setdefault("pending_selectie_stoffen", [])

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

    nlp_melding = st.session_state.pop("nlp_gevonden_melding", None)
    if nlp_melding:
        st.success(nlp_melding)

    if geanalyseerde_tekst:
        st.session_state['protocol_tekst'] = geanalyseerde_tekst
        if st.button("Analyseer Tekst / Analyze Text", type="primary"):
            gevonden = vind_stoffen_in_tekst(
                geanalyseerde_tekst,
                df_stoffen,
                st.session_state['handmatige_stoffen_data'],
            )
            if gevonden:
                st.session_state['gevonden_stoffen'] = gevonden
                for s in gevonden:
                    _voeg_toe_aan_pending_selectie(s)
                st.session_state['nlp_gevonden_melding'] = (
                    f"Gevonden stoffen / Found substances: {', '.join(gevonden)}"
                )
                st.rerun()
            else:
                st.warning("Geen bekende stoffen gevonden. / No known substances found.")

    with st.expander("📄 Stof of mengsel inlezen via SDS (PDF) / Import via SDS (PDF)"):
        sds_feedback = st.session_state.pop("tab1_sds_feedback", None)
        if sds_feedback:
            st.success(sds_feedback)

        sds_pdf = st.file_uploader(
            "Upload één leveranciers-SDS (PDF) / Upload one supplier SDS (PDF)",
            type=["pdf"],
            key="tab1_sds_uploader",
        )
        if st.button("Analyseer SDS (PDF)", key="tab1_sds_analyse_btn", disabled=sds_pdf is None):
            with st.spinner("SDS-PDF analyseren met Gemini..."):
                try:
                    res = analyseer_sds_pdf(sds_pdf.getvalue())
                    st.session_state["tab1_sds_result"] = res
                    st.session_state["tab1_sds_filename"] = sds_pdf.name
                    st.session_state["tab1_sds_run_id"] = st.session_state.get("tab1_sds_run_id", 0) + 1
                except Exception as exc:
                    st.error(f"Kon SDS niet analyseren: {exc}")

        if "tab1_sds_result" in st.session_state:
            _render_sds_controlescherm(
                st.session_state["tab1_sds_result"],
                st.session_state.get("tab1_sds_filename", "SDS.pdf"),
                st.session_state.get("tab1_sds_run_id", 0),
                df_stoffen,
                supabase_client,
            )

    st.markdown("---")
    st.subheader("Stoffen Beheren & Selecteren / Manage & Select Substances")

    if "gekozen_stoffen_select" not in st.session_state:
        st.session_state["gekozen_stoffen_select"] = [
            s for s in st.session_state.get("gevonden_stoffen", []) if s in complete_stoffen_lijst
        ]
    else:
        st.session_state["gekozen_stoffen_select"] = [
            s for s in st.session_state["gekozen_stoffen_select"] if s in complete_stoffen_lijst
        ]

    for s in st.session_state.pop("pending_verwijder_stoffen", []):
        if s in st.session_state["gekozen_stoffen_select"]:
            st.session_state["gekozen_stoffen_select"].remove(s)

    for s in st.session_state.pop("pending_selectie_stoffen", []):
        if s in complete_stoffen_lijst and s not in st.session_state["gekozen_stoffen_select"]:
            st.session_state["gekozen_stoffen_select"].append(s)

    gekozen_stoffen = st.multiselect(
        "Stoffen voor dit protocol (Zoek op naam of CAS-nummer) / Substances for this protocol:",
        complete_stoffen_lijst,
        key="gekozen_stoffen_select",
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
