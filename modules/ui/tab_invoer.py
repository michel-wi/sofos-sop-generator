import pandas as pd
import streamlit as st

from modules.afval import (
    AFVAL_CATEGORIEEN,
    CAT_7,
    bepaal_afvalcategorie,
    bepaal_mengsel_afvalcategorie,
    is_anorganisch_fosfaatzout,
    schoon_cas_nummer,
)
from modules.berekeningen import (
    check_cmr_status,
    check_szw_cmr,
    combineer_h_zinnen_unie,
    formatteer_szw_cmr_bron,
    heeft_szw_cmr_boven_drempel,
    verrijk_mengsel_h_zinnen_voor_geheel,
)
from modules.database import (
    formatteer_stof_weergavenaam,
    laad_szw_cmr_lijst,
    schoon_stofnaam,
)
from modules.msds_bibliotheek import (
    download_msds_pdf_cached,
    formatteer_synoniemen,
    is_geldig_cas,
    is_sofos_mengsel_of_kit,
    laad_msds_bibliotheek,
    maak_mengsel_sleutel,
    maak_pdf_pad,
    maak_zuivere_stof_sleutel,
    sla_msds_op,
    zoek_bibliotheek_match_voor_stof,
)
from modules.msds_reader import (
    analyseer_sds_pdf,
    merge_sofos_met_sds,
    zoek_component_in_sds,
)


STANDAARD_SUBSTITUTIE_CMR = (
    "Essentieel voor onderzoek, alternatief niet mogelijk / "
    "Essential for research, alternative not possible."
)
STANDAARD_SUBSTITUTIE_NIET_CMR = "NVT / NA"
DAMPDRUK_HELP_VAST = (
    "Vaste stof: de blootstellingsberekening gebruikt de stoffigheidsfactor "
    "(Ei = 0,01) in plaats van de dampdruk."
)
DAMPDRUK_HELP_VLOEISTOF = (
    "Vul de dampdruk in volgens SDS rubriek 9 of GESTIS. "
    "(Fill in vapor pressure from SDS section 9)."
)


def bepaal_standaard_substitutie(is_cmr: bool) -> str:
    return STANDAARD_SUBSTITUTIE_CMR if is_cmr else STANDAARD_SUBSTITUTIE_NIET_CMR


def werk_substitutie_bij_na_sds(huidige_waarde: str | None, is_cmr: bool) -> str:
    waarde = "" if huidige_waarde is None else str(huidige_waarde)
    if is_cmr and waarde.strip() in ("", STANDAARD_SUBSTITUTIE_NIET_CMR):
        return STANDAARD_SUBSTITUTIE_CMR
    return waarde


def _format_behouden_sofos_tekst(merge_info: dict) -> str:
    delen = []
    if merge_info.get("alleen_in_sofos_h_zinnen"):
        delen.append(f"H-zinnen: {', '.join(merge_info['alleen_in_sofos_h_zinnen'])}")
    if merge_info.get("cmr_alleen_in_sofos"):
        delen.append("CMR-markering")
    return " | ".join(delen)


def _markeer_handmatig_aangepast(stof: str, veld: str):
    aangepast = st.session_state.setdefault("sds_handmatig_aangepast", {})
    velden = aangepast.setdefault(stof, set())
    velden.add(veld)


def _format_bib_infobalk(bib_sds: dict) -> str:
    meta = []
    if bib_sds.get("leverancier"):
        meta.append(str(bib_sds["leverancier"]).strip())
    if bib_sds.get("revisiedatum"):
        meta.append(str(bib_sds["revisiedatum"]).strip())
    meta_txt = f" ({' / '.join(meta)})" if meta else ""
    return f"📚 **Opgeslagen SDS gevonden{meta_txt}** — gegevens automatisch ingevuld"


def vul_lege_sds_defaults_aan(
    session_state: dict,
    stof: str,
    bib_sds: dict | None,
    pending: dict | None = None,
) -> bool:
    """
    Vangnet binnen dezelfde sessie: werkt lege/default widget-keys voor Dampdruk (0.0 / None)
    en Vlampunt (None) bij zodra er tussentijds een opgeslagen SDS beschikbaar is, zonder ooit
    een door de gebruiker handmatig ingevulde niet-default waarde (!= 0.0 / != None) te overschrijven.
    """
    if not bib_sds:
        return False

    gewijzigd = False

    if bib_sds.get("dampspanning_hpa") is not None and (
        not pending or pending.get("dampspanning_hpa") is None
    ):
        nieuwe_damp = float(max(0.0, bib_sds["dampspanning_hpa"]))
        huidige_damp = session_state.get(f"damp_{stof}")
        try:
            is_leeg_of_nul = huidige_damp is None or float(huidige_damp) == 0.0
        except (TypeError, ValueError):
            is_leeg_of_nul = True
        if is_leeg_of_nul and nieuwe_damp > 0.0:
            session_state[f"damp_{stof}"] = nieuwe_damp
            gewijzigd = True

    if bib_sds.get("vlampunt_c") is not None and (
        not pending or pending.get("vlampunt_c") is None
    ):
        huidig_vlampunt = session_state.get(f"vlampunt_{stof}")
        if huidig_vlampunt is None:
            session_state[f"vlampunt_{stof}"] = float(bib_sds["vlampunt_c"])
            gewijzigd = True

    return gewijzigd


def render_tab_invoer(gekozen_stoffen, df_stoffen, supabase_client=None, szw_index=None):
    st.session_state.setdefault("sds_prefill_pending", {})
    st.session_state.setdefault("sds_sessie_overrides", {})
    st.session_state.setdefault("sds_bib_toegepast", {})
    st.session_state.setdefault("sds_handmatig_aangepast", {})

    bibliotheek = laad_msds_bibliotheek(supabase_client)
    if szw_index is None and supabase_client is not None:
        szw_index = laad_szw_cmr_lijst(supabase_client)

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

        naam_en = schoon_stofnaam(stof_data.get('SORTEERNAAM EN', '')) if hasattr(stof_data, 'get') else ''
        basis_display_naam = formatteer_stof_weergavenaam(stof, naam_en) or stof
        orig_name = stof_data.get('original_name', '') if hasattr(stof_data, 'get') else ''
        if pd.isna(orig_name) or str(orig_name).strip() == '' or str(orig_name).strip().lower() == 'nan':
            display_naam = basis_display_naam
        else:
            display_naam = f"{basis_display_naam} ({str(orig_name).strip()})"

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
        bib_sds = zoek_bibliotheek_match_voor_stof(bibliotheek, stof_data, stof, cas_clean)

        # Pas eventuele vooraf ingevulde SDS-waarden uit Tab 1 / Tab 2 toe vóór widget-creatie.
        pending = st.session_state["sds_prefill_pending"].pop(stof, None)
        handmatig_aangepast = st.session_state["sds_handmatig_aangepast"].get(stof, set())

        if pending:
            if pending.get("is_vast") is not None:
                st.session_state[f"vast_{stof}"] = bool(pending["is_vast"])
            if pending.get("dampspanning_hpa") is not None:
                st.session_state[f"damp_{stof}"] = float(max(0.0, pending["dampspanning_hpa"]))
            if pending.get("concentratie_pct") is not None:
                nieuwe_conc = float(max(0.0, min(100.0, pending["concentratie_pct"])))
                if pending.get("behoud_hoogste_concentratie") and f"conc_{stof}" in st.session_state:
                    bestaande_conc = float(st.session_state[f"conc_{stof}"])
                    st.session_state[f"conc_{stof}"] = max(bestaande_conc, nieuwe_conc)
                else:
                    st.session_state[f"conc_{stof}"] = nieuwe_conc
            if "vlampunt_c" in pending:
                if pending["vlampunt_c"] is not None:
                    st.session_state[f"vlampunt_{stof}"] = float(pending["vlampunt_c"])
                elif not pending.get("behoud_hoogste_concentratie"):
                    st.session_state.pop(f"vlampunt_{stof}", None)
            if pending.get("h_zinnen_afgeleid_uit_tekst") is not None:
                st.session_state[f"sds_osha_flag_{stof}"] = bool(pending["h_zinnen_afgeleid_uit_tekst"])

        # Automatisch invullen vanuit centrale SDS-bibliotheek (met kit-beveiliging & zonder concentratie-overschrijving)
        bib_sleutel = bib_sds.get("sleutel") if bib_sds else None
        bib_nieuw_toegepast = False
        if bib_sds and st.session_state["sds_bib_toegepast"].get(stof) != bib_sleutel:
            bestaande_override = st.session_state["sds_sessie_overrides"].get(stof)
            basis_h = (
                bestaande_override["h_zinnen_tekst"]
                if bestaande_override and bestaande_override.get("h_zinnen_tekst")
                else h_zinnen_db
            )
            basis_cmr = bool(
                sofos_is_cmr or (bestaande_override.get("is_cmr", False) if bestaande_override else False)
            )
            merge_vs_sofos = merge_sofos_met_sds(h_zinnen_db, sofos_is_cmr, bib_sds.get("h_zinnen_sds"))
            nieuwe_override = merge_sofos_met_sds(basis_h, basis_cmr, bib_sds.get("h_zinnen_sds"))
            nieuwe_override["alleen_in_sofos_h_zinnen"] = merge_vs_sofos["alleen_in_sofos_h_zinnen"]
            nieuwe_override["cmr_alleen_in_sofos"] = merge_vs_sofos["cmr_alleen_in_sofos"]
            nieuwe_override["heeft_sofos_behouden_melding"] = merge_vs_sofos["heeft_sofos_behouden_melding"]
            st.session_state["sds_sessie_overrides"][stof] = nieuwe_override

            if "vast" not in handmatig_aangepast and bib_sds.get("is_vast") is not None:
                if not pending or pending.get("is_vast") is None:
                    st.session_state[f"vast_{stof}"] = bool(bib_sds["is_vast"])
            if "damp" not in handmatig_aangepast and bib_sds.get("dampspanning_hpa") is not None:
                if not pending or pending.get("dampspanning_hpa") is None:
                    st.session_state[f"damp_{stof}"] = float(max(0.0, bib_sds["dampspanning_hpa"]))
            if "vlampunt" not in handmatig_aangepast and bib_sds.get("vlampunt_c") is not None:
                if not pending or pending.get("vlampunt_c") is None:
                    st.session_state[f"vlampunt_{stof}"] = float(bib_sds["vlampunt_c"])

            if bib_sds.get("h_zinnen_afgeleid_uit_tekst"):
                st.session_state[f"sds_osha_flag_{stof}"] = True

            st.session_state["sds_bib_toegepast"][stof] = bib_sleutel
            bib_nieuw_toegepast = True

        # Klein vangnet voor tussentijds opgeslagen SDS in dezelfde sessie: vul lege defaults (0.0 / None) aan
        if bib_sds and vul_lege_sds_defaults_aan(st.session_state, stof, bib_sds, pending=pending):
            bib_nieuw_toegepast = True

        override = st.session_state["sds_sessie_overrides"].get(stof)
        effectieve_h_zinnen = (
            override["h_zinnen_tekst"]
            if override and override.get("h_zinnen_tekst")
            else h_zinnen_db
        )

        componenten_lijst = (
            (stof_data.get("componenten_json") if hasattr(stof_data, "get") else None)
            or (bib_sds.get("componenten_json") if bib_sds and bib_sds.get("type_product") == "mengsel" else None)
            or []
        )

        # Waarborg altijd de unie van SOFOS ∪ zuivere_stof-SDS ∪ component-H-zinnen (nooit strippen)
        if bib_sds and bib_sds.get("type_product") == "zuivere_stof" and bib_sds.get("h_zinnen_sds"):
            unie_h = combineer_h_zinnen_unie(h_zinnen_db, effectieve_h_zinnen, bib_sds.get("h_zinnen_sds"))
            if unie_h:
                effectieve_h_zinnen = ", ".join(unie_h)
        elif componenten_lijst:
            mengsel_pdf_pad = (
                (stof_data.get("pdf_pad") if hasattr(stof_data, "get") else None)
                or (bib_sds.get("pdf_pad") if bib_sds else None)
            )
            if not mengsel_pdf_pad:
                vp_voor_verrijk = st.session_state.get(f"vlampunt_{stof}")
                verrijkt_geheel_h = verrijk_mengsel_h_zinnen_voor_geheel(
                    effectieve_h_zinnen,
                    componenten_lijst,
                    bibliotheek,
                    pdf_pad=None,
                    vlampunt_c=vp_voor_verrijk,
                )
                if verrijkt_geheel_h:
                    effectieve_h_zinnen = ", ".join(verrijkt_geheel_h)
        extra_component_cas = [
            c.get("cas_nummer")
            for c in componenten_lijst
            if isinstance(c, dict) and c.get("cas_nummer")
        ]
        if componenten_lijst:
            szw_match = heeft_szw_cmr_boven_drempel(componenten_lijst, szw_index, drempel_pct=0.1)
            if not szw_match["is_szw_cmr"] and cas_clean:
                szw_match = check_szw_cmr(cas_clean, stof, szw_index)
        else:
            szw_match = check_szw_cmr(
                cas_clean,
                stof,
                szw_index,
                extra_cas_nummers=extra_component_cas,
            )
        sds_override_cmr = bool(override.get("is_cmr", False) if override else False)
        effectieve_is_cmr = check_cmr_status(
            effectieve_h_zinnen,
            sofos_is_cmr,
            is_cmr_sds=sds_override_cmr,
            is_szw_cmr=szw_match["is_szw_cmr"],
        )

        # Voorgestelde afvalcategorie bij pending of verse bibliotheek-prefill zetten
        if pending or bib_nieuw_toegepast:
            vp_voor_afval = st.session_state.get(f"vlampunt_{stof}")
            if componenten_lijst:
                voorgestelde_afval_prefill, _ = bepaal_mengsel_afvalcategorie(
                    stof,
                    effectieve_h_zinnen,
                    componenten_lijst,
                    vlampunt_c=vp_voor_afval,
                )
            else:
                voorgestelde_afval_prefill = bepaal_afvalcategorie(
                    stof,
                    effectieve_h_zinnen,
                    cas_clean,
                    vlampunt_c=vp_voor_afval,
                )
            if "afval" not in handmatig_aangepast or pending:
                st.session_state[f"afval_{stof}"] = voorgestelde_afval_prefill

        sub_key = f"sub_{stof}"
        if sub_key not in st.session_state:
            st.session_state[sub_key] = bepaal_standaard_substitutie(effectieve_is_cmr)
        elif pending or bib_nieuw_toegepast or szw_match["is_szw_cmr"]:
            st.session_state[sub_key] = werk_substitutie_bij_na_sds(
                st.session_state.get(sub_key),
                effectieve_is_cmr,
            )

        st.markdown(f"### ⚙️ {display_naam}")
        if is_handmatig:
            st.caption("*(Handmatig toegevoegde stof / Manually added substance)*")
        if effectieve_is_cmr:
            cmr_melding = "⚠️ **Let op / Notice:** Deze stof is herkend als **CMR-stof / CMR Substance**!"
            if szw_match["is_szw_cmr"]:
                cmr_melding += f"\n\n📋 **{formatteer_szw_cmr_bron(szw_match)}**"
            st.error(cmr_melding)
        st.info(f"**CAS:** {cas_nummer} | **H-zinnen / H-statements:** {effectieve_h_zinnen}")

        osha_afgeleid = bool(
            st.session_state.get(f"sds_osha_flag_{stof}")
            or (stof_data.get("h_zinnen_afgeleid_uit_tekst") if hasattr(stof_data, "get") else False)
            or (bib_sds.get("h_zinnen_afgeleid_uit_tekst") if bib_sds else False)
        )
        if osha_afgeleid:
            st.caption("ℹ️ *H-zinnen afgeleid uit US OSHA/GHS-gevarenzinnen — controleer a.u.b.*")

        if override and override.get("heeft_sofos_behouden_melding"):
            behouden_txt = _format_behouden_sofos_tekst(override)
            st.info(f"ℹ️ **Aanwezig in SOFOS, niet op SDS — blijft behouden** ({behouden_txt})")

        if bib_sds:
            st.info(_format_bib_infobalk(bib_sds))
            if bib_sds.get("pdf_pad") and supabase_client:
                pdf_pad = str(bib_sds["pdf_pad"])
                opgehaald_key = f"tab2_bib_pdf_bytes_{stof}"
                if st.button("📄 SDS-PDF ophalen", key=f"tab2_bib_fetch_pdf_{stof}"):
                    try:
                        st.session_state[opgehaald_key] = download_msds_pdf_cached(supabase_client, pdf_pad)
                        st.session_state[f"tab2_bib_pdf_pad_{stof}"] = pdf_pad
                    except Exception as exc:
                        st.error(f"Kon SDS-PDF niet downloaden: {exc}")

                if st.session_state.get(f"tab2_bib_pdf_pad_{stof}") == pdf_pad and st.session_state.get(opgehaald_key):
                    bestandsnaam = pdf_pad.split("/")[-1] or maak_pdf_pad(bib_sleutel or stof)
                    st.download_button(
                        "⬇️ Download opgeslagen SDS-PDF",
                        data=st.session_state[opgehaald_key],
                        file_name=bestandsnaam,
                        mime="application/pdf",
                        key=f"tab2_bib_dl_pdf_{stof}",
                    )
            elif not bib_sds.get("pdf_pad"):
                st.caption("ℹ️ *Eigen labbuffer / recept — geen leveranciers-SDS.*")

        conc_beveiliging_pct = (st.session_state.get("sds_concentratie_beveiliging_info") or {}).get(stof)
        if conc_beveiliging_pct is not None:
            st.info(
                f"ℹ️ **Komt zowel los als uit mengsel voor** — hoogste concentratie ({float(conc_beveiliging_pct):g}%) "
                "aangehouden; gebruik de strengste handeling/ventilatie en opgetelde tijdsduur."
            )

        if st.session_state.pop(f"tab2_sds_applied_{stof}", False):
            st.success("SDS-waarden overgenomen in de huidige sessie (SOFOS-database blijft ongewijzigd).")
        bib_saved_msg = st.session_state.pop(f"tab2_sds_bib_saved_{stof}", None)
        if bib_saved_msg:
            st.success(bib_saved_msg)

        expander_titel = (
            "📄 Aanvullen of vervangen via SDS (PDF)"
            if bib_sds
            else "📄 Aanvullen vanuit SDS (PDF) / Enrich from SDS (PDF)"
        )
        with st.expander(expander_titel):
            sds_upload = st.file_uploader(
                "Upload leveranciers-SDS (PDF) voor deze stof",
                type=["pdf"],
                key=f"tab2_sds_upload_{stof}",
            )
            if st.button("Analyseer SDS (PDF)", key=f"tab2_sds_analyse_{stof}", disabled=sds_upload is None):
                with st.spinner("SDS-PDF analyseren met Gemini..."):
                    try:
                        pdf_raw = sds_upload.getvalue()
                        st.session_state[f"tab2_sds_result_{stof}"] = analyseer_sds_pdf(pdf_raw)
                        st.session_state[f"tab2_sds_pdf_bytes_{stof}"] = pdf_raw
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

                syn_standaard_tab2 = formatteer_synoniemen(
                    (bib_sds or {}).get("synoniemen") or sds_res.voorgestelde_synoniemen
                )
                synoniemen_tab2 = st.text_input(
                    "Synoniemen / labnamen (optioneel, gescheiden door ;)",
                    value=syn_standaard_tab2,
                    placeholder="bijv. EtOH; MeOH; 1,3-propaandiol",
                    key=f"tab2_sds_syn_{stof}",
                )

                cas_voor_opslag = schoon_cas_nummer(sds_res.cas_nummer or cas_clean)
                is_kit_of_mengsel_rij = is_sofos_mengsel_of_kit(stof_data, stof)
                is_opgeslagen_mengsel_rij = bool(
                    (hasattr(stof_data, "get") and stof_data.get("is_mengsel"))
                    or (bib_sds and bib_sds.get("type_product") == "mengsel")
                )

                if sds_res.type_product == "zuivere_stof":
                    kan_opslaan_bib = bool(supabase_client) and is_geldig_cas(cas_voor_opslag) and (not is_kit_of_mengsel_rij)
                    standaard_opslaan_bib = kan_opslaan_bib
                else:
                    kan_opslaan_bib = bool(supabase_client) and is_opgeslagen_mengsel_rij
                    standaard_opslaan_bib = kan_opslaan_bib

                opt_save_bib_tab2 = st.checkbox(
                    "Gecontroleerde waarden + SDS-PDF opslaan in centrale SDS-bibliotheek",
                    value=standaard_opslaan_bib,
                    disabled=not kan_opslaan_bib,
                    key=f"tab2_sds_save_bib_{stof}",
                )
                if not kan_opslaan_bib:
                    if not supabase_client:
                        st.caption("ℹ️ *Opslag in centrale SDS-bibliotheek niet beschikbaar zonder databaseverbinding.*")
                    elif is_kit_of_mengsel_rij:
                        st.caption("ℹ️ *SOFOS-kit/-mengsel — opslag onder een los CAS-nummer is uitgeschakeld.*")
                    elif sds_res.type_product == "zuivere_stof" and not is_geldig_cas(cas_voor_opslag):
                        st.caption("ℹ️ *Geen geldig CAS-nummer — opslag in centrale SDS-bibliotheek is uitgeschakeld.*")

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
                        "h_zinnen_afgeleid_uit_tekst": bool(sds_res.h_zinnen_afgeleid_uit_tekst),
                    }
                    aangepast_set = st.session_state["sds_handmatig_aangepast"].setdefault(stof, set())
                    aangepast_set.discard("vast")
                    aangepast_set.discard("damp")
                    aangepast_set.discard("vlampunt")
                    aangepast_set.discard("afval")

                    if opt_save_bib_tab2:
                        pdf_raw = st.session_state.get(f"tab2_sds_pdf_bytes_{stof}")
                        try:
                            if sds_res.type_product == "zuivere_stof":
                                sleutel_opslag = maak_zuivere_stof_sleutel(cas_voor_opslag)
                                sla_msds_op(
                                    supabase_client,
                                    sleutel_opslag,
                                    {
                                        "cas_nummer": cas_voor_opslag,
                                        "productnaam": (sds_res.productnaam or stof).strip(),
                                        "catalogusnummer": sds_res.catalogusnummer,
                                        "type_product": "zuivere_stof",
                                        "dampspanning_hpa": sds_res.dampspanning_hpa,
                                        "is_vast": bool(sds_res.is_vast),
                                        "vlampunt_c": sds_res.vlampunt_c,
                                        "oel_mg_m3": sds_res.oel_mg_m3,
                                        "h_zinnen_sds": sds_res.h_zinnen,
                                        "is_cmr_sds": check_cmr_status(sds_res.h_zinnen, ""),
                                        "h_zinnen_afgeleid_uit_tekst": bool(sds_res.h_zinnen_afgeleid_uit_tekst),
                                        "componenten_json": [],
                                        "leverancier": sds_res.leverancier,
                                        "revisiedatum": sds_res.revisiedatum,
                                        "synoniemen": synoniemen_tab2,
                                    },
                                    pdf_bytes=pdf_raw,
                                )
                            else:
                                sleutel_opslag = (
                                    str(bib_sds["sleutel"])
                                    if bib_sds and bib_sds.get("sleutel")
                                    else maak_mengsel_sleutel(
                                        sds_res.productnaam, sds_res.leverancier, sds_res.catalogusnummer
                                    )
                                )
                                sla_msds_op(
                                    supabase_client,
                                    sleutel_opslag,
                                    {
                                        "cas_nummer": None,
                                        "productnaam": (sds_res.productnaam or stof).strip(),
                                        "catalogusnummer": sds_res.catalogusnummer,
                                        "type_product": "mengsel",
                                        "dampspanning_hpa": sds_res.dampspanning_hpa,
                                        "is_vast": bool(sds_res.is_vast),
                                        "vlampunt_c": sds_res.vlampunt_c,
                                        "oel_mg_m3": sds_res.oel_mg_m3,
                                        "h_zinnen_sds": sds_res.h_zinnen,
                                        "is_cmr_sds": check_cmr_status(sds_res.h_zinnen, ""),
                                        "h_zinnen_afgeleid_uit_tekst": bool(sds_res.h_zinnen_afgeleid_uit_tekst),
                                        "componenten_json": [c.model_dump() for c in sds_res.componenten],
                                        "leverancier": sds_res.leverancier,
                                        "revisiedatum": sds_res.revisiedatum,
                                        "synoniemen": synoniemen_tab2,
                                    },
                                    pdf_bytes=pdf_raw,
                                )
                            st.session_state["sds_bib_toegepast"][stof] = sleutel_opslag
                            st.session_state[f"tab2_sds_bib_saved_{stof}"] = (
                                "Gegevens + SDS-PDF opgeslagen in centrale SDS-bibliotheek."
                            )
                        except Exception as exc:
                            st.error(f"Kon SDS niet opslaan in bibliotheek: {exc}")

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
                on_change=_markeer_handmatig_aangepast,
                args=(stof, "vast"),
            )
            st.caption(DAMPDRUK_HELP_VAST if is_vast else DAMPDRUK_HELP_VLOEISTOF)
            dampspanning = st.number_input(
                "Dampdruk / Vapor pressure (hPa)",
                min_value=0.0,
                disabled=is_vast,
                key=f"damp_{stof}",
                on_change=_markeer_handmatig_aangepast,
                args=(stof, "damp"),
            )
            concentratie = st.number_input(
                "Concentratie / Concentration (%)",
                min_value=0.0,
                max_value=100.0,
                step=1.0,
                key=f"conc_{stof}",
                on_change=_markeer_handmatig_aangepast,
                args=(stof, "conc"),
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
                    on_change=_markeer_handmatig_aangepast,
                    args=(stof, "vlampunt"),
                )
            else:
                vlampunt_c = st.number_input(
                    "Vlampunt / Flash point (°C)",
                    value=None,
                    step=1.0,
                    format="%.1f",
                    placeholder="Onbekend / N.v.t.",
                    key=vlampunt_key,
                    on_change=_markeer_handmatig_aangepast,
                    args=(stof, "vlampunt"),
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
            key=sub_key,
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
        extra_opmerkingen = st.text_area(
            "Extra opmerkingen / Extra remarks:",
            value="",
            height=80,
            placeholder=(
                "Optioneel — bijv. opslaglocatie/vervoer (plofkast, karretje) of "
                "bereidingsinstructie (bijv. verwarmen tot 65 °C bij kristalvorming)."
            ),
            key=f"extra_opm_{stof}",
        )

        if componenten_lijst:
            voorgestelde_afval, afval_reden = bepaal_mengsel_afvalcategorie(
                stof,
                effectieve_h_zinnen,
                componenten_lijst,
                vlampunt_c=vlampunt_c,
            )
        else:
            voorgestelde_afval = bepaal_afvalcategorie(
                stof,
                effectieve_h_zinnen,
                cas_clean,
                vlampunt_c=vlampunt_c,
            )
            afval_reden = ""

        if voorgestelde_afval not in AFVAL_CATEGORIEEN:
            voorgestelde_afval = CAT_7
        afval_key = f"afval_{stof}"
        if afval_key not in st.session_state or st.session_state[afval_key] not in AFVAL_CATEGORIEEN:
            st.session_state[afval_key] = voorgestelde_afval

        afvalstroom = st.selectbox(
            "Afvalcategorie / Waste category",
            AFVAL_CATEGORIEEN,
            key=afval_key,
            on_change=_markeer_handmatig_aangepast,
            args=(stof, "afval"),
        )
        if afval_reden:
            st.caption(f"ℹ️ *Mengselregel: {afval_reden}*")
        if voorgestelde_afval == CAT_7 and is_anorganisch_fosfaatzout(cas_clean):
            st.caption("ℹ️ *Fosfaatoplossing: kies Cat 1 (pH ≤ 7) of Cat 2 (pH > 7) afhankelijk van de pH.*")

        st.divider()
        beoordelingen[stof] = {
            'display_naam': display_naam,
            'sorteernaam_en': naam_en,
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
            'sofos_is_cmr': sofos_is_cmr,
            'sds_is_cmr': sds_override_cmr,
            'szw_cmr': szw_match,
            'sub': substitutie,
            'tech': technisch,
            'org': organisatorisch,
            'pbm': pbm,
            'extra_opmerkingen': extra_opmerkingen,
            'afval': afvalstroom,
            'afval_reden': afval_reden,
            'is_handmatig': is_handmatig,
            'is_mengsel': bool(componenten_lijst),
        }

    return beoordelingen
