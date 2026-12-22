import pandas as pd
import streamlit as st

from modules.afval import bepaal_mengsel_afvalcategorie, schoon_cas_nummer
from modules.berekeningen import (
    bereken_coshh_klasse,
    bereken_mengsel_h_zinnen_met_drempels,
    check_cmr_status,
    check_szw_cmr,
    combineer_h_zinnen_unie,
    formatteer_szw_cmr_bron,
    heeft_szw_cmr_boven_drempel,
    is_zzs_waarde,
    verrijk_componenten_met_msds_h_zinnen,
    verrijk_mengsel_h_zinnen_voor_geheel,
    vouw_mengsel_componenten_uit,
)
from modules.database import laad_szw_cmr_lijst, sla_handmatige_stof_op
from modules.msds_bibliotheek import (
    download_msds_pdf_cached,
    formatteer_synoniemen,
    is_geldig_cas,
    laad_msds_bibliotheek,
    maak_mengsel_sleutel,
    maak_pdf_pad,
    maak_zuivere_stof_sleutel,
    parse_synoniemen,
    sds_rij_naar_analyse_resultaat,
    sla_msds_op,
    strip_merk_prefix,
    vind_synoniem_conflicten,
    werk_msds_componenten_bij,
    werk_synoniemen_bij,
)
from modules.msds_reader import (
    SdsAnalyseResultaat,
    SdsComponent,
    analyseer_sds_pdf,
    koppel_component_aan_database,
    merge_sofos_met_sds,
    normaliseer_h_zinnen,
    schoon_componentnaam_op,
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


def bepaal_veilige_uitsplits_concentratie(
    doel_naam: str,
    mengsel_pct: float,
    session_state: dict,
) -> tuple[float, bool]:
    """
    Concentratie-beveiliging bij uitsplitsen: als `doel_naam` al in de huidige protocolselectie
    staat (bijv. als losse stof op 100%), mag een lagere mengselconcentratie (bijv. 48%)
    de hogere bestaande concentratie nooit naar beneden overschrijven.
    Geeft `(veilige_concentratie_pct, is_hogere_bestaande_behouden)` terug.
    """
    mengsel_val = max(0.0, min(100.0, float(mengsel_pct)))
    gekozen = set(session_state.get("gekozen_stoffen_select") or [])
    pending_sel = set(session_state.get("pending_selectie_stoffen") or [])
    pending_prefill = (session_state.get("sds_prefill_pending") or {}).get(doel_naam) or {}
    conc_key = f"conc_{doel_naam}"

    al_aanwezig = (
        doel_naam in gekozen
        or doel_naam in pending_sel
        or conc_key in session_state
        or "concentratie_pct" in pending_prefill
    )
    if not al_aanwezig:
        return mengsel_val, False

    if conc_key in session_state and session_state[conc_key] is not None:
        bestaand = float(session_state[conc_key])
    elif "concentratie_pct" in pending_prefill and pending_prefill["concentratie_pct"] is not None:
        bestaand = float(pending_prefill["concentratie_pct"])
    else:
        bestaand = 100.0

    bestaand = max(0.0, min(100.0, bestaand))
    veilig = max(bestaand, mengsel_val)
    return veilig, bestaand > mengsel_val


def is_component_standaard_aangevinkt_bij_uitsplitsen(
    comp_dict: dict,
    actieve_component_namen: set[str],
    is_szw_cmr: bool = False,
) -> bool:
    """
    Bepaalt of een mengselcomponent standaard aangevinkt staat bij *uitsplitsen*:
    - Standaard AAN bij >= 1 actieve H-zin boven CLP-drempel, of bij ZZS/CMR >= 0,1%.
    - Standaard UIT wanneer alle H-zinnen onder de CLP-drempel vallen en geen CMR/ZZS >= 0,1%.
    """
    naam = str(comp_dict.get("naam") or "").strip()
    pct_raw = comp_dict.get("concentratie_max_pct", comp_dict.get("concentratie_pct", 0.0))
    try:
        pct = float(pct_raw) if pct_raw is not None else 0.0
    except (TypeError, ValueError):
        pct = 0.0

    if naam in actieve_component_namen:
        return True
    if is_zzs_waarde(comp_dict.get("is_zzs", False)) and pct >= 0.1:
        return True
    if (bool(comp_dict.get("is_cmr", False)) or bool(is_szw_cmr)) and pct >= 0.1:
        return True
    return False


def _verzamel_sds_synoniemen(productnaam: str, synoniemen_tekst: str, bib_rij: dict | None = None, incl_productnaam: bool = True) -> list[str]:
    kandidaten: list[str] = []
    product_clean = str(productnaam or "").strip()
    if incl_productnaam and product_clean:
        kandidaten.append(product_clean)
        merkvrij = strip_merk_prefix(product_clean)
        if merkvrij and merkvrij.lower() != product_clean.lower():
            kandidaten.append(merkvrij)
    kandidaten.extend(parse_synoniemen(synoniemen_tekst))
    if bib_rij:
        kandidaten.extend(parse_synoniemen(bib_rij.get("synoniemen")))

    resultaat: list[str] = []
    gezien: set[str] = set()
    for term in kandidaten:
        schoon = str(term or "").strip()
        if len(schoon) < 3:
            continue
        sleutel = schoon.lower()
        if sleutel not in gezien:
            gezien.add(sleutel)
            resultaat.append(schoon)
    return resultaat


def _registreer_protocol_sds_synoniemen(
    sleutel: str,
    modus: str,
    productnaam: str,
    synoniemen: list[str],
    doel_stoffen: list[str],
):
    if not sleutel or not synoniemen or not doel_stoffen:
        return
    mapping = st.session_state.setdefault("protocol_sds_synoniemen", {})
    mapping[sleutel] = {
        "modus": modus,
        "productnaam": str(productnaam or "").strip(),
        "synoniemen": list(synoniemen),
        "doel_stoffen": list(doel_stoffen),
    }


def _format_kandidaat_label(kandidaat: dict) -> str:
    naam = str(kandidaat.get("sorteernaam") or "").strip()
    naam_en = str(kandidaat.get("sorteernaam_en") or "").strip()
    label = f"{naam} / {naam_en}" if (naam_en and naam_en.lower() != naam.lower()) else naam
    if kandidaat.get("is_mengsel"):
        return f"{label} [mengsel]"
    return label


def _format_mengsel_optie_label(rij: dict) -> str:
    naam = str(rij.get("productnaam") or "Onbekend mengsel").strip()
    lev = str(rij.get("leverancier") or "").strip()
    rev = str(rij.get("revisiedatum") or "").strip()
    syns = formatteer_synoniemen(rij.get("synoniemen"))

    label = naam
    if lev:
        label += f" — {lev}"
    if rev:
        label += f" ({rev})"
    if syns:
        label += f" ({syns})"
    return label


def _format_leverancier_kandidaat_label(rij: dict) -> str:
    lev = str(rij.get("leverancier") or "Onbekende leverancier").strip()
    naam = str(rij.get("productnaam") or "").strip()
    details = []
    if rij.get("revisiedatum"):
        details.append(f"rev. {str(rij['revisiedatum']).strip()}")
    if rij.get("vlampunt_c") is not None:
        details.append(f"vlampunt {float(rij['vlampunt_c']):g} °C")
    if rij.get("dampspanning_hpa") is not None:
        details.append(f"dampdruk {float(rij['dampspanning_hpa']):g} hPa")
    if rij.get("h_zinnen_afgeleid_uit_tekst"):
        details.append("US OSHA")
    detail_txt = f" ({', '.join(details)})" if details else ""
    return f"{lev} — {naam}{detail_txt}" if naam else f"{lev}{detail_txt}"


def bouw_som_rekenpercentages_melding(aangevinkte_percentages) -> str | None:
    """
    Geeft een rustige uitlegmelding terug wanneer de som van aangevinkte
    rekenpercentages uit Rubriek 3 strikt groter is dan 100.0%, anders None.
    """
    som = sum(float(p) for p in (aangevinkte_percentages or []) if p is not None)
    if som <= 100.0 + 1e-9:
        return None
    som_afgerond = round(som, 2)
    if som_afgerond.is_integer():
        som_str = str(int(som_afgerond))
    else:
        som_str = f"{som_afgerond:g}".replace(".", ",")
    return (
        f"Som van aangevinkte rekenpercentages: {som_str}% (worst-case bovengrenzen uit Rubriek 3). "
        "Voor losse blootstellingsberekeningen per stof is dit veilig; pas handmatig aan als de exacte verhouding bekend is."
    )


def _sla_stof_optioneel_op(supabase_client, naam: str, cas: str, h_tekst: str, cmr_str: str, orig: str = "") -> bool:
    if not supabase_client:
        return False
    try:
        sla_handmatige_stof_op(supabase_client, naam, cas, h_tekst, cmr_str, orig)
        return True
    except Exception:
        return False


def _laad_mengsel_uit_bibliotheek_in_controlescherm(rij: dict):
    resultaat = sds_rij_naar_analyse_resultaat(rij)
    st.session_state["tab1_sds_result"] = resultaat
    st.session_state["tab1_sds_filename"] = rij.get("pdf_pad") or f"{resultaat.productnaam} (SDS-bibliotheek)"
    st.session_state["tab1_sds_pdf_bytes"] = None
    st.session_state["tab1_sds_bron"] = "bibliotheek"
    st.session_state["tab1_sds_bibliotheek_rij"] = rij
    st.session_state["tab1_sds_expander_open"] = True
    st.session_state["tab1_sds_run_id"] = st.session_state.get("tab1_sds_run_id", 0) + 1
    st.session_state.pop("tab1_sds_pdf_opgehaald_pad", None)


def _bouw_vooringevulde_synoniemen(resultaat: SdsAnalyseResultaat, bibliotheek: dict, bib_rij: dict | None) -> str:
    if bib_rij is not None:
        return formatteer_synoniemen(bib_rij.get("synoniemen"))

    kandidaten: list[str] = []
    if resultaat.type_product == "mengsel":
        merkvrij = strip_merk_prefix(resultaat.productnaam)
        if merkvrij and merkvrij.lower() != resultaat.productnaam.strip().lower():
            kandidaten.append(merkvrij)
        kandidaten.extend(resultaat.voorgestelde_synoniemen or [])
    else:
        cas_clean = (resultaat.cas_nummer or "").strip()
        bestaande = (bibliotheek.get("zuivere_stoffen") or {}).get(cas_clean) if is_geldig_cas(cas_clean) else None
        if bestaande:
            kandidaten.extend(parse_synoniemen(bestaande.get("synoniemen")))
        kandidaten.extend(resultaat.voorgestelde_synoniemen or [])

    return formatteer_synoniemen(kandidaten)


def _sla_zuivere_stof_in_bibliotheek_op(
    supabase_client,
    resultaat: SdsAnalyseResultaat,
    cas_voor_opslag: str,
    synoniemen_tekst: str,
    pdf_bytes: bytes | None,
    productnaam_override: str | None = None,
) -> tuple[bool, str | None]:
    if not supabase_client:
        return False, "Geen Supabase-verbinding beschikbaar."
    if not is_geldig_cas(cas_voor_opslag):
        return False, "Geen geldig CAS-nummer voor opslag in de centrale SDS-bibliotheek."
    sleutel = maak_zuivere_stof_sleutel(cas_voor_opslag)
    try:
        sla_msds_op(
            supabase_client,
            sleutel,
            {
                "cas_nummer": cas_voor_opslag,
                "productnaam": (productnaam_override or resultaat.productnaam).strip(),
                "catalogusnummer": resultaat.catalogusnummer,
                "type_product": "zuivere_stof",
                "dampspanning_hpa": resultaat.dampspanning_hpa,
                "is_vast": bool(resultaat.is_vast),
                "vlampunt_c": resultaat.vlampunt_c,
                "oel_mg_m3": resultaat.oel_mg_m3,
                "h_zinnen_sds": resultaat.h_zinnen,
                "is_cmr_sds": check_cmr_status(resultaat.h_zinnen, ""),
                "h_zinnen_afgeleid_uit_tekst": bool(resultaat.h_zinnen_afgeleid_uit_tekst),
                "componenten_json": [],
                "leverancier": resultaat.leverancier,
                "revisiedatum": resultaat.revisiedatum,
                "synoniemen": synoniemen_tekst,
            },
            pdf_bytes=pdf_bytes,
        )
        return True, None
    except Exception as exc:
        return False, str(exc)


def _sla_mengsel_in_bibliotheek_op(
    supabase_client,
    resultaat: SdsAnalyseResultaat,
    componenten_payload: list[dict],
    synoniemen_tekst: str,
    pdf_bytes: bytes | None,
    bestaande_rij: dict | None = None,
) -> tuple[bool, str | None]:
    if not supabase_client:
        return False, "Geen Supabase-verbinding beschikbaar."
    sleutel = (
        str(bestaande_rij["sleutel"])
        if bestaande_rij and bestaande_rij.get("sleutel")
        else maak_mengsel_sleutel(resultaat.productnaam, resultaat.leverancier, resultaat.catalogusnummer)
    )
    try:
        sla_msds_op(
            supabase_client,
            sleutel,
            {
                "cas_nummer": None,
                "productnaam": resultaat.productnaam.strip(),
                "catalogusnummer": resultaat.catalogusnummer,
                "type_product": "mengsel",
                "dampspanning_hpa": resultaat.dampspanning_hpa,
                "is_vast": bool(resultaat.is_vast),
                "vlampunt_c": resultaat.vlampunt_c,
                "oel_mg_m3": resultaat.oel_mg_m3,
                "h_zinnen_sds": resultaat.h_zinnen,
                "is_cmr_sds": check_cmr_status(resultaat.h_zinnen, ""),
                "h_zinnen_afgeleid_uit_tekst": bool(resultaat.h_zinnen_afgeleid_uit_tekst),
                "componenten_json": componenten_payload,
                "leverancier": resultaat.leverancier,
                "revisiedatum": resultaat.revisiedatum,
                "pdf_pad": (bestaande_rij or {}).get("pdf_pad"),
                "synoniemen": synoniemen_tekst,
            },
            pdf_bytes=pdf_bytes,
        )
        return True, None
    except Exception as exc:
        return False, str(exc)


def _render_opgeslagen_pdf_download(supabase_client, bib_rij: dict | None, run_id: int):
    if not bib_rij or not bib_rij.get("pdf_pad") or not supabase_client:
        return
    pdf_pad = str(bib_rij["pdf_pad"])
    opgehaald_key = f"tab1_sds_pdf_bytes_cached_{run_id}"
    if st.button("📄 Opgeslagen SDS-PDF ophalen", key=f"tab1_sds_fetch_pdf_{run_id}"):
        try:
            st.session_state[opgehaald_key] = download_msds_pdf_cached(supabase_client, pdf_pad)
        except Exception as exc:
            st.error(f"Kon SDS-PDF niet downloaden: {exc}")

    opgehaalde_bytes = st.session_state.get(opgehaald_key)
    if opgehaalde_bytes:
        bestandsnaam = pdf_pad.split("/")[-1] or maak_pdf_pad(bib_rij.get("sleutel", "sds"))
        st.download_button(
            "⬇️ Download opgeslagen SDS-PDF",
            data=opgehaalde_bytes,
            file_name=bestandsnaam,
            mime="application/pdf",
            key=f"tab1_sds_dl_pdf_{run_id}",
        )


def _render_sds_controlescherm(
    resultaat: SdsAnalyseResultaat,
    bestandsnaam: str,
    run_id: int,
    df_stoffen,
    supabase_client,
    bibliotheek: dict,
    szw_index: dict | None = None,
    weergave_dict: dict | None = None,
    complete_stoffen_lijst: list[str] | None = None,
):
    bron = st.session_state.get("tab1_sds_bron", "upload")
    bib_rij = st.session_state.get("tab1_sds_bibliotheek_rij")
    pdf_bytes = st.session_state.get("tab1_sds_pdf_bytes")

    st.markdown("---")
    top_col1, top_col2 = st.columns([4, 1])
    with top_col1:
        type_label = "Zuivere stof / Pure substance" if resultaat.type_product == "zuivere_stof" else "Mengsel / Mixture"
        st.subheader(f"Controlescherm SDS: {resultaat.productnaam}")
        meta_parts = [f"Bestand: `{bestandsnaam}`", f"Type (Rubriek 3): **{type_label}**"]
        if resultaat.leverancier:
            meta_parts.append(f"Leverancier: **{resultaat.leverancier}**")
        if resultaat.catalogusnummer:
            meta_parts.append(f"Cat.nr.: `{resultaat.catalogusnummer}`")
        if resultaat.revisiedatum:
            meta_parts.append(f"Revisie: **{resultaat.revisiedatum}**")
        st.caption(" | ".join(meta_parts))
    with top_col2:
        if st.button("Sluiten / Close", key=f"tab1_sds_clear_{run_id}"):
            for sleutel in (
                "tab1_sds_result",
                "tab1_sds_filename",
                "tab1_sds_pdf_bytes",
                "tab1_sds_bron",
                "tab1_sds_bibliotheek_rij",
                "tab1_sds_pdf_opgehaald_pad",
                "tab1_sds_vorige_mengsel_select",
                "tab1_sds_expander_open",
            ):
                st.session_state.pop(sleutel, None)
            st.rerun()

    if bron == "bibliotheek" and bib_rij:
        if bib_rij.get("pdf_pad"):
            _render_opgeslagen_pdf_download(supabase_client, bib_rij, run_id)
        else:
            st.info("ℹ️ **Eigen labbuffer / recept** — geen leveranciers-SDS.")

    h_zinnen_top = ", ".join(resultaat.h_zinnen) if resultaat.h_zinnen else "Geen"
    agg_label = "Vaste stof / Solid" if resultaat.is_vast else "Vloeistof / Liquid"
    damp_label = f"{resultaat.dampspanning_hpa:g} hPa" if resultaat.dampspanning_hpa is not None else "Niet vermeld"
    vlampunt_label = f"{resultaat.vlampunt_c:g} °C" if resultaat.vlampunt_c is not None else "Niet vermeld"

    if resultaat.type_product == "zuivere_stof":
        zuiver_conc = 100.0
        if resultaat.componenten:
            zuiver_conc = resultaat.componenten[0].concentratie_pct
        szw_zuiver = check_szw_cmr(resultaat.cas_nummer, resultaat.productnaam, szw_index)
        is_cmr_sds = check_cmr_status(resultaat.h_zinnen, "", is_szw_cmr=szw_zuiver["is_szw_cmr"])

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("CAS-nummer", resultaat.cas_nummer or "Onbekend")
        m2.metric("Aggregatietoestand", agg_label)
        m3.metric("Dampdruk (20-25 °C)", damp_label)
        m4.metric("Vlampunt", vlampunt_label)

        st.write(
            f"**H-zinnen (Rubriek 2):** {h_zinnen_top} | "
            f"**CMR (SDS / SZW):** {'Ja ⚠️' if is_cmr_sds else 'Nee'} | "
            f"**Concentratie:** {zuiver_conc:g}%"
            + (f" | **OEL:** {resultaat.oel_mg_m3:g} mg/m³" if resultaat.oel_mg_m3 is not None else "")
        )
        if szw_zuiver["is_szw_cmr"]:
            st.warning(f"📋 **{formatteer_szw_cmr_bron(szw_zuiver)}**")
        if resultaat.h_zinnen_afgeleid_uit_tekst:
            st.caption("ℹ️ *H-zinnen afgeleid uit US OSHA/GHS-gevarenzinnen — controleer a.u.b.*")

        syn_standaard = _bouw_vooringevulde_synoniemen(resultaat, bibliotheek, bib_rij)
        synoniemen_tekst = st.text_input(
            "Synoniemen / labnamen (gescheiden door ; — bijv. EtOH; MeOH; 1,3-propaandiol)",
            value=syn_standaard,
            placeholder="bijv. EtOH; MeOH; 1,3-propaandiol",
            key=f"tab1_sds_syn_pure_{run_id}",
        )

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
            gecombineerde_cmr_pure = check_cmr_status(
                merge_info["h_zinnen_tekst"],
                merge_info["is_cmr"],
                is_szw_cmr=szw_zuiver["is_szw_cmr"],
            )
            st.write(
                f"**SOFOS H-zinnen:** {db_match['h_zinnen']} | "
                f"**Samengevoegde H-zinnen (additief):** {merge_info['h_zinnen_tekst']} | "
                f"**CMR-status:** {'Ja ⚠️' if gecombineerde_cmr_pure else 'Nee'}"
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

            cas_opslag = (resultaat.cas_nummer or db_match.get("cas_nummer") or "").strip()
            kan_opslaan_bib = bool(supabase_client) and is_geldig_cas(cas_opslag)
            opt_save_bib = st.checkbox(
                "Gecontroleerde gegevens + SDS-PDF opslaan in centrale SDS-bibliotheek",
                value=kan_opslaan_bib,
                disabled=not kan_opslaan_bib,
                key=f"tab1_sds_save_bib_pure_{run_id}",
            )
            if not is_geldig_cas(cas_opslag):
                st.caption("ℹ️ *Geen geldig CAS-nummer — opslaan in centrale SDS-bibliotheek is uitgeschakeld.*")

            if st.button(
                "✅ Toevoegen aan selectie & vooraf invullen voor Tab 2",
                type="primary",
                key=f"tab1_sds_add_sofos_{run_id}",
            ):
                doel_naam = db_match["sorteernaam"]
                _voeg_toe_aan_pending_selectie(doel_naam)
                zuiver_syns = _verzamel_sds_synoniemen(
                    resultaat.productnaam, synoniemen_tekst, bib_rij, incl_productnaam=False
                )
                _registreer_protocol_sds_synoniemen(
                    f"zuiver:{doel_naam.lower()}",
                    "zuiver",
                    doel_naam,
                    zuiver_syns,
                    [doel_naam],
                )
                st.session_state["sds_sessie_overrides"][doel_naam] = merge_info
                st.session_state["sds_prefill_pending"][doel_naam] = {
                    "is_vast": bool(resultaat.is_vast),
                    "dampspanning_hpa": resultaat.dampspanning_hpa,
                    "concentratie_pct": float(zuiver_conc),
                    "vlampunt_c": resultaat.vlampunt_c,
                    "h_zinnen_afgeleid_uit_tekst": bool(resultaat.h_zinnen_afgeleid_uit_tekst),
                }
                bib_msg = ""
                if opt_save_bib:
                    ok_bib, err_bib = _sla_zuivere_stof_in_bibliotheek_op(
                        supabase_client,
                        resultaat,
                        cas_opslag,
                        synoniemen_tekst,
                        pdf_bytes,
                        productnaam_override=resultaat.productnaam or doel_naam,
                    )
                    bib_msg = (
                        " Gegevens + SDS-PDF opgeslagen in centrale SDS-bibliotheek."
                        if ok_bib
                        else f" (Opslag in centrale SDS-bibliotheek mislukt: {err_bib})"
                    )
                st.session_state["tab1_sds_feedback"] = (
                    f"'{doel_naam}' toegevoegd aan selectie en vooraf ingevuld voor Tab 2.{bib_msg}"
                )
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
                    "CMR-stof (automatisch o.b.v. H340/H341/H350/H351/H360/H361/H362 of SZW-lijst)",
                    value=check_cmr_status(edit_h, "", is_szw_cmr=szw_zuiver["is_szw_cmr"]),
                    key=f"tab1_sds_new_cmr_{run_id}",
                )

            kan_opslaan_bib = bool(supabase_client) and is_geldig_cas(edit_cas.strip())
            opt_save_bib = st.checkbox(
                "Gecontroleerde gegevens + SDS-PDF opslaan in centrale SDS-bibliotheek",
                value=kan_opslaan_bib,
                disabled=not kan_opslaan_bib,
                key=f"tab1_sds_save_bib_new_{run_id}",
            )
            if not is_geldig_cas(edit_cas.strip()):
                st.caption("ℹ️ *Geen geldig CAS-nummer — opslaan in centrale SDS-bibliotheek is uitgeschakeld.*")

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
                            "h_zinnen_afgeleid_uit_tekst": bool(resultaat.h_zinnen_afgeleid_uit_tekst),
                        }
                        opgeslagen = _sla_stof_optioneel_op(
                            supabase_client, naam_clean, edit_cas.strip(), h_norm, cmr_str, ""
                        )
                        _voeg_toe_aan_pending_selectie(naam_clean)
                        zuiver_syns = _verzamel_sds_synoniemen(
                            naam_clean, synoniemen_tekst, bib_rij, incl_productnaam=False
                        )
                        _registreer_protocol_sds_synoniemen(
                            f"zuiver:{naam_clean.lower()}",
                            "zuiver",
                            naam_clean,
                            zuiver_syns,
                            [naam_clean],
                        )
                        st.session_state["sds_prefill_pending"][naam_clean] = {
                            "is_vast": bool(resultaat.is_vast),
                            "dampspanning_hpa": resultaat.dampspanning_hpa,
                            "concentratie_pct": float(zuiver_conc),
                            "vlampunt_c": resultaat.vlampunt_c,
                            "h_zinnen_afgeleid_uit_tekst": bool(resultaat.h_zinnen_afgeleid_uit_tekst),
                        }
                        bib_msg = ""
                        if opt_save_bib:
                            aangepast_res = resultaat.model_copy(
                                update={"h_zinnen": normaliseer_h_zinnen(h_norm)}
                            )
                            ok_bib, err_bib = _sla_zuivere_stof_in_bibliotheek_op(
                                supabase_client,
                                aangepast_res,
                                edit_cas.strip(),
                                synoniemen_tekst,
                                pdf_bytes,
                                productnaam_override=naam_clean,
                            )
                            bib_msg = (
                                " Ook opgeslagen in centrale SDS-bibliotheek."
                                if ok_bib
                                else f" (Centrale SDS-bibliotheek mislukt: {err_bib})"
                            )
                        if opgeslagen:
                            st.session_state["tab1_sds_feedback"] = (
                                f"'{naam_clean}' opgeslagen in handmatige_chemicalien en toegevoegd aan selectie.{bib_msg}"
                            )
                        else:
                            st.session_state["tab1_sds_feedback"] = (
                                f"'{naam_clean}' lokaal toegevoegd aan selectie (Supabase-opslag niet beschikbaar/mislukt).{bib_msg}"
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
                            "h_zinnen_afgeleid_uit_tekst": bool(resultaat.h_zinnen_afgeleid_uit_tekst),
                        }
                        _voeg_toe_aan_pending_selectie(naam_clean)
                        zuiver_syns = _verzamel_sds_synoniemen(
                            naam_clean, synoniemen_tekst, bib_rij, incl_productnaam=False
                        )
                        _registreer_protocol_sds_synoniemen(
                            f"zuiver:{naam_clean.lower()}",
                            "zuiver",
                            naam_clean,
                            zuiver_syns,
                            [naam_clean],
                        )
                        st.session_state["sds_prefill_pending"][naam_clean] = {
                            "is_vast": bool(resultaat.is_vast),
                            "dampspanning_hpa": resultaat.dampspanning_hpa,
                            "concentratie_pct": float(zuiver_conc),
                            "vlampunt_c": resultaat.vlampunt_c,
                            "h_zinnen_afgeleid_uit_tekst": bool(resultaat.h_zinnen_afgeleid_uit_tekst),
                        }
                        bib_msg = ""
                        if opt_save_bib:
                            aangepast_res = resultaat.model_copy(
                                update={"h_zinnen": normaliseer_h_zinnen(h_norm)}
                            )
                            ok_bib, err_bib = _sla_zuivere_stof_in_bibliotheek_op(
                                supabase_client,
                                aangepast_res,
                                edit_cas.strip(),
                                synoniemen_tekst,
                                pdf_bytes,
                                productnaam_override=naam_clean,
                            )
                            bib_msg = (
                                " Opgeslagen in centrale SDS-bibliotheek."
                                if ok_bib
                                else f" (Centrale SDS-bibliotheek mislukt: {err_bib})"
                            )
                        st.session_state["tab1_sds_feedback"] = (
                            f"'{naam_clean}' voor deze sessie toegevoegd aan selectie.{bib_msg}"
                        )
                        st.rerun()
        return

    # Mengsel-controlescherm
    szw_mengsel = heeft_szw_cmr_boven_drempel(resultaat.componenten, szw_index, drempel_pct=0.1)
    if not szw_mengsel["is_szw_cmr"] and resultaat.cas_nummer:
        szw_mengsel = check_szw_cmr(resultaat.cas_nummer, resultaat.productnaam, szw_index)
    is_cmr_mengsel = check_cmr_status(resultaat.h_zinnen, "", is_szw_cmr=szw_mengsel["is_szw_cmr"])
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Product (Rubriek 1)", resultaat.productnaam)
    m2.metric("Aggregatietoestand", agg_label)
    m3.metric("Dampdruk (20-25 °C)", damp_label)
    m4.metric("Vlampunt", vlampunt_label)
    st.write(
        f"**Mengsel H-zinnen (Rubriek 2):** {h_zinnen_top} | "
        f"**CMR (Rubriek 2 / SZW):** {'Ja ⚠️' if is_cmr_mengsel else 'Nee'}"
    )
    if szw_mengsel["is_szw_cmr"]:
        st.warning(f"📋 **{formatteer_szw_cmr_bron(szw_mengsel)}**")
    if resultaat.h_zinnen_afgeleid_uit_tekst:
        st.caption("ℹ️ *H-zinnen afgeleid uit US OSHA/GHS-gevarenzinnen — controleer a.u.b.*")

    st.markdown("#### Componenten uit Rubriek 3 (Samenstelling)")
    component_keuzes = []
    if not resultaat.componenten:
        st.warning("Geen afzonderlijke componenten gevonden in Rubriek 3. Je kunt het mengsel als één geheel opnemen.")
    else:
        # Bepaal per component vooraf of gevaren boven CLP-drempel liggen (voor slim standaard aan-/uitvinken)
        comp_dicts_preview = []
        comp_db_matches = []
        for comp in resultaat.componenten:
            db_match = koppel_component_aan_database(comp.cas_nummer, comp.naam, df_stoffen)
            comp_db_matches.append(db_match)
            sofos_zzs = False
            if db_match and df_stoffen is not None and not df_stoffen.empty and "ZZS" in df_stoffen.columns:
                zzs_rows = df_stoffen[df_stoffen["SORTEERNAAM NL"] == db_match["sorteernaam"]]
                if not zzs_rows.empty:
                    sofos_zzs = is_zzs_waarde(zzs_rows.iloc[0].get("ZZS", False))
            comp_dicts_preview.append(
                {
                    "naam": comp.naam,
                    "cas_nummer": comp.cas_nummer,
                    "concentratie_max_pct": float(comp.concentratie_pct),
                    "h_zinnen": comp.h_zinnen,
                    "is_cmr": bool(comp.is_cmr or check_cmr_status(comp.h_zinnen, "")),
                    "is_zzs": bool(comp.is_zzs or sofos_zzs),
                    "bron_mengsel": comp.bron_mengsel,
                }
            )
        comp_dicts_preview = verrijk_componenten_met_msds_h_zinnen(
            comp_dicts_preview,
            bibliotheek,
        )
        drempel_check_mix = bereken_mengsel_h_zinnen_met_drempels(
            comp_dicts_preview,
            vlampunt_c=resultaat.vlampunt_c,
        )
        actieve_comp_namen = drempel_check_mix["componenten_met_actieve_gevaren"]

        handmatige_koppelingen: dict[int, dict] = {}
        heeft_niet_gematchte = False
        koppel_opties = ["— Kies SOFOS-stof om te koppelen —"] + list(complete_stoffen_lijst or [])

        for idx, comp in enumerate(resultaat.componenten):
            db_match = comp_db_matches[idx]
            comp_meta = comp_dicts_preview[idx]
            kandidaten = db_match.get("kandidaten", [db_match]) if db_match else []
            comp_h_verrijkt = comp_meta.get("h_zinnen") or comp.h_zinnen
            comp_h_tekst = ", ".join(comp_h_verrijkt) if comp_h_verrijkt else "Geen"
            szw_comp = check_szw_cmr(comp.cas_nummer, comp.naam, szw_index)
            comp_cmr = check_cmr_status(comp_h_verrijkt, "", is_szw_cmr=szw_comp["is_szw_cmr"])
            standaard_aan = is_component_standaard_aangevinkt_bij_uitsplitsen(
                comp_meta,
                actieve_comp_namen,
                is_szw_cmr=szw_comp["is_szw_cmr"],
            )

            row_cols = st.columns([0.5, 2.0, 1.2, 2.1, 2.2])
            with row_cols[0]:
                gekozen = st.checkbox(
                    "Selecteer",
                    value=standaard_aan,
                    key=f"tab1_sds_comp_chk_{run_id}_{idx}",
                    label_visibility="collapsed",
                )
            with row_cols[1]:
                st.markdown(f"**{comp.naam}**")
                bron_txt = f" | via `{comp.bron_mengsel}`" if comp.bron_mengsel else ""
                orig_txt = f" | SDS: `{comp.sds_originele_naam}`" if comp.sds_originele_naam else ""
                st.caption(
                    f"CAS: {comp.cas_nummer or 'Onbekend'} | Bereik: `{comp.concentratie_tekst or '-'}`{bron_txt}{orig_txt}"
                )
                if not standaard_aan:
                    st.caption("ℹ️ *Onder CLP-drempel (optioneel aan te vinken)*")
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
                    heeft_niet_gematchte = True
                    gekozen_match = None
                    st.warning("Niet automatisch gekoppeld aan SOFOS")
                    handm_keuze = st.selectbox(
                        "Koppel aan SOFOS-stof",
                        options=koppel_opties,
                        index=0,
                        format_func=lambda x: (
                            x
                            if x == "— Kies SOFOS-stof om te koppelen —"
                            else (weergave_dict or {}).get(x, x)
                        ),
                        key=f"tab1_sds_comp_manual_link_{run_id}_{idx}",
                        label_visibility="collapsed",
                    )
                    if handm_keuze != "— Kies SOFOS-stof om te koppelen —":
                        gekozen_meta = _haal_stof_metadata_voor_buffer(
                            handm_keuze,
                            df_stoffen,
                            st.session_state.get("handmatige_stoffen_data") or {},
                            szw_index=szw_index,
                        )
                        gekozen_match = {
                            "sorteernaam": handm_keuze,
                            "cas_nummer": gekozen_meta.get("cas_nummer") or "",
                            "h_zinnen": ", ".join(gekozen_meta.get("h_zinnen") or []) or "Geen",
                            "cmr": "Aangevinkt" if gekozen_meta.get("is_cmr") else "Uitgevinkt",
                            "is_cmr": bool(gekozen_meta.get("is_cmr", False)),
                            "is_handmatig": handm_keuze in (st.session_state.get("handmatige_stoffen_data") or {}),
                            "is_mengsel": False,
                            "match_type": "handmatig",
                        }
                        handmatige_koppelingen[idx] = gekozen_match
            with row_cols[4]:
                szw_comp_tag = f" | **SZW: {szw_comp['cmr_categorie']}**" if szw_comp["is_szw_cmr"] else ""
                st.caption(f"**SDS H:** {comp_h_tekst}" + (" | **CMR ⚠️**" if comp_cmr else "") + szw_comp_tag)
                if gekozen_match:
                    merge_preview = merge_sofos_met_sds(
                        gekozen_match["h_zinnen"], gekozen_match["cmr"], comp.h_zinnen
                    )
                    if merge_preview["heeft_sofos_behouden_melding"]:
                        st.caption("ℹ️ *SOFOS heeft extra gevaren/CMR — blijft behouden.*")

            component_keuzes.append((gekozen, comp, pct, gekozen_match))

        if heeft_niet_gematchte:
            if st.button(
                "💾 Koppeling opslaan in SDS-bibliotheek",
                disabled=not bool(handmatige_koppelingen),
                key=f"tab1_sds_save_manual_links_{run_id}",
            ):
                nieuwe_componenten_payload: list[dict] = []
                nieuwe_sds_componenten: list[SdsComponent] = []
                for idx_c, (_gekozen, comp, pct, _match) in enumerate(component_keuzes):
                    gekoppelde = handmatige_koppelingen.get(idx_c)
                    if gekoppelde:
                        orig_naam = comp.sds_originele_naam or comp.naam.strip()
                        nieuwe_naam = gekoppelde["sorteernaam"]
                        nieuw_cas = gekoppelde.get("cas_nummer") or comp.cas_nummer
                    else:
                        orig_naam = comp.sds_originele_naam
                        nieuwe_naam = comp.naam.strip()
                        nieuw_cas = comp.cas_nummer

                    nieuwe_componenten_payload.append(
                        {
                            "naam": nieuwe_naam,
                            "cas_nummer": nieuw_cas,
                            "concentratie_tekst": comp.concentratie_tekst,
                            "concentratie_pct": float(pct),
                            "concentratie_max_pct": float(pct),
                            "h_zinnen": normaliseer_h_zinnen(comp.h_zinnen),
                            "is_cmr": bool(comp.is_cmr or check_cmr_status(comp.h_zinnen, "")),
                            "is_zzs": bool(comp.is_zzs),
                            "bron_mengsel": comp.bron_mengsel,
                            "sds_originele_naam": orig_naam,
                        }
                    )
                    nieuwe_sds_componenten.append(
                        comp.model_copy(
                            update={
                                "naam": nieuwe_naam,
                                "cas_nummer": nieuw_cas,
                                "concentratie_pct": float(pct),
                                "sds_originele_naam": orig_naam,
                            }
                        )
                    )

                if bron == "bibliotheek" and bib_rij and bib_rij.get("sleutel") and supabase_client:
                    try:
                        opgeschoond = werk_msds_componenten_bij(
                            supabase_client,
                            bib_rij["sleutel"],
                            nieuwe_componenten_payload,
                        )
                        bib_rij["componenten_json"] = opgeschoond
                        st.session_state["tab1_sds_bibliotheek_rij"] = bib_rij
                        st.session_state["tab1_sds_result"] = sds_rij_naar_analyse_resultaat(bib_rij)
                        st.session_state["tab1_sds_run_id"] = st.session_state.get("tab1_sds_run_id", 0) + 1
                        st.session_state["tab1_sds_feedback"] = (
                            f"{len(handmatige_koppelingen)} SOFOS-koppeling(en) opgeslagen in de SDS-bibliotheek."
                        )
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Kon SOFOS-koppeling niet opslaan in SDS-bibliotheek: {exc}")
                else:
                    st.session_state["tab1_sds_result"] = resultaat.model_copy(
                        update={"componenten": nieuwe_sds_componenten}
                    )
                    st.session_state["tab1_sds_run_id"] = st.session_state.get("tab1_sds_run_id", 0) + 1
                    st.session_state["tab1_sds_feedback"] = (
                        f"{len(handmatige_koppelingen)} SOFOS-koppeling(en) toegepast in het controlescherm "
                        "(wordt meegenomen bij opslaan of uitsplitsen)."
                    )
                    st.rerun()

    som_melding = bouw_som_rekenpercentages_melding(
        [pct for gekozen, _comp, pct, _match in component_keuzes if gekozen]
    )
    if som_melding:
        st.info(som_melding)

    # Synoniemen-veld (tussen de onderste component en de opslagvinkjes)
    syn_standaard = _bouw_vooringevulde_synoniemen(resultaat, bibliotheek, bib_rij)
    if bron == "bibliotheek" and bib_rij and bib_rij.get("sleutel"):
        syn_col1, syn_col2 = st.columns([3, 1])
        with syn_col1:
            synoniemen_tekst = st.text_input(
                "Synoniemen / labnamen (gescheiden door ; — bijv. WB1; Second Wash Buffer; 1,3-propaandiol)",
                value=syn_standaard,
                placeholder="bijv. WB1; Second Wash Buffer; 1,3-propaandiol",
                key=f"tab1_sds_syn_mix_{run_id}",
            )
        with syn_col2:
            st.markdown("<div style='height: 1.75rem;'></div>", unsafe_allow_html=True)
            if st.button(
                "Synoniemen bijwerken",
                key=f"tab1_sds_update_syn_{run_id}",
                disabled=not bool(supabase_client),
            ):
                try:
                    bijgewerkt = werk_synoniemen_bij(supabase_client, bib_rij["sleutel"], synoniemen_tekst)
                    bib_rij["synoniemen"] = bijgewerkt
                    st.session_state["tab1_sds_bibliotheek_rij"] = bib_rij
                    st.success(f"Synoniemen bijgewerkt: {bijgewerkt or '(leeg)'}")
                except Exception as exc:
                    st.error(f"Kon synoniemen niet bijwerken: {exc}")
    else:
        synoniemen_tekst = st.text_input(
            "Synoniemen / labnamen (gescheiden door ; — bijv. WB1; Second Wash Buffer; 1,3-propaandiol)",
            value=syn_standaard,
            placeholder="bijv. WB1; Second Wash Buffer; 1,3-propaandiol",
            key=f"tab1_sds_syn_mix_{run_id}",
        )

    eigen_sleutel_mix = (
        str(bib_rij["sleutel"])
        if bib_rij and bib_rij.get("sleutel")
        else maak_mengsel_sleutel(resultaat.productnaam, resultaat.leverancier, resultaat.catalogusnummer)
    )
    syn_conflicten = vind_synoniem_conflicten(
        bibliotheek,
        resultaat.productnaam,
        synoniemen_tekst,
        eigen_sleutel=eigen_sleutel_mix,
    )
    if syn_conflicten:
        conflict_regels = []
        for conf in syn_conflicten:
            termen_str = ", ".join(f"`{t}`" for t in conf["gedeelde_termen"])
            rev_str = f" ({conf['revisiedatum']})" if conf.get("revisiedatum") else ""
            conflict_regels.append(
                f"**{conf['leverancier']}**{rev_str} — *{conf['productnaam']}* via {termen_str}"
            )
        st.warning(
            "⚠️ **Gedeelde naam of synoniem met een andere leverancier in de SDS-bibliotheek:** "
            + "; ".join(conflict_regels)
            + ". Beide leveranciers blijven apart opgeslagen; bij een gedeelde zoekterm krijgt het meest complete SDS voorrang."
        )

    opt_save_bib_mix = False
    if bron != "bibliotheek":
        kan_opslaan_mix = bool(supabase_client)
        opt_save_bib_mix = st.checkbox(
            "Gecontroleerde gegevens + SDS-PDF opslaan in centrale SDS-bibliotheek",
            value=kan_opslaan_mix,
            disabled=not kan_opslaan_mix,
            key=f"tab1_sds_save_bib_mix_{run_id}",
        )

    opt_save_new = st.checkbox(
        "Nieuwe (niet-SOFOS) componenten / mengsel ook opslaan in `handmatige_chemicalien`",
        value=False,
        key=f"tab1_sds_save_mix_db_{run_id}",
    )

    st.caption(
        "Tip: ontbreekt de dampdruk van het mengsel als geheel in Rubriek 9, dan is uitsplitsen naar losse componenten "
        "meestal nodig voor een nauwkeurige blootstellingsberekening in Tab 2."
    )

    def _bouw_componenten_payload() -> list[dict]:
        return [
            {
                "naam": comp.naam.strip(),
                "cas_nummer": comp.cas_nummer,
                "concentratie_tekst": comp.concentratie_tekst,
                "concentratie_pct": float(pct),
                "concentratie_max_pct": float(pct),
                "h_zinnen": normaliseer_h_zinnen(comp.h_zinnen),
                "is_cmr": bool(comp.is_cmr or check_cmr_status(comp.h_zinnen, "")),
                "is_zzs": bool(comp.is_zzs),
                "bron_mengsel": comp.bron_mengsel,
                "sds_originele_naam": comp.sds_originele_naam,
            }
            for _gekozen, comp, pct, _db_match in component_keuzes
        ]

    act_col1, act_col2 = st.columns(2)
    with act_col1:
        if st.button(
            "Uitsplitsen naar losse componenten",
            disabled=not bool(resultaat.componenten),
            key=f"tab1_sds_split_mix_{run_id}",
        ):
            toegevoegd = []
            for idx_k, (gekozen, comp, pct, db_match) in enumerate(component_keuzes):
                if not gekozen:
                    continue
                verrijkte_comp_h = (
                    comp_dicts_preview[idx_k].get("h_zinnen")
                    if idx_k < len(comp_dicts_preview)
                    else comp.h_zinnen
                ) or []
                if db_match:
                    doel_naam = db_match["sorteernaam"]
                    bestaande_override = st.session_state["sds_sessie_overrides"].get(doel_naam)
                    basis_h_voor_merge = (
                        bestaande_override["h_zinnen_tekst"]
                        if bestaande_override and bestaande_override.get("h_zinnen_tekst")
                        else db_match["h_zinnen"]
                    )
                    basis_cmr_voor_merge = bool(
                        check_cmr_status(db_match["h_zinnen"], db_match["cmr"])
                        or (bestaande_override.get("is_cmr", False) if bestaande_override else False)
                    )
                    merge_vs_sofos = merge_sofos_met_sds(
                        db_match["h_zinnen"],
                        db_match["cmr"],
                        verrijkte_comp_h,
                    )
                    merge_info = merge_sofos_met_sds(
                        basis_h_voor_merge,
                        basis_cmr_voor_merge,
                        verrijkte_comp_h,
                    )
                    merge_info["alleen_in_sofos_h_zinnen"] = merge_vs_sofos["alleen_in_sofos_h_zinnen"]
                    merge_info["cmr_alleen_in_sofos"] = merge_vs_sofos["cmr_alleen_in_sofos"]
                    merge_info["heeft_sofos_behouden_melding"] = merge_vs_sofos["heeft_sofos_behouden_melding"]
                    st.session_state["sds_sessie_overrides"][doel_naam] = merge_info
                else:
                    doel_naam = comp.naam.strip()
                    if not doel_naam:
                        continue
                    bestaande_handm = (st.session_state["handmatige_stoffen_data"].get(doel_naam) or {}).get(
                        "H-ZINNEN (TEKST)", ""
                    )
                    gecomb_h = combineer_h_zinnen_unie(bestaande_handm, verrijkte_comp_h)
                    h_tekst = ", ".join(gecomb_h) if gecomb_h else "Geen"
                    cmr_str = "Aangevinkt" if check_cmr_status(gecomb_h, "") else "Uitgevinkt"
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

                veilige_conc, hogere_behouden = bepaal_veilige_uitsplits_concentratie(
                    doel_naam,
                    float(pct),
                    st.session_state,
                )
                if hogere_behouden:
                    st.session_state.setdefault("sds_concentratie_beveiliging_info", {})[doel_naam] = veilige_conc

                _voeg_toe_aan_pending_selectie(doel_naam)
                pending_entry = {
                    "is_vast": bool(resultaat.is_vast),
                    "concentratie_pct": float(veilige_conc),
                    "behoud_hoogste_concentratie": True,
                    "h_zinnen_afgeleid_uit_tekst": bool(resultaat.h_zinnen_afgeleid_uit_tekst),
                }
                if resultaat.dampspanning_hpa is not None:
                    pending_entry["dampspanning_hpa"] = resultaat.dampspanning_hpa
                if resultaat.vlampunt_c is not None:
                    pending_entry["vlampunt_c"] = resultaat.vlampunt_c
                st.session_state["sds_prefill_pending"][doel_naam] = pending_entry
                toegevoegd.append(doel_naam)

            if toegevoegd:
                bib_msg = ""
                if opt_save_bib_mix:
                    ok_bib, err_bib = _sla_mengsel_in_bibliotheek_op(
                        supabase_client,
                        resultaat,
                        _bouw_componenten_payload(),
                        synoniemen_tekst,
                        pdf_bytes,
                        bestaande_rij=bib_rij,
                    )
                    bib_msg = (
                        " Mengsel + SDS-PDF opgeslagen in centrale SDS-bibliotheek."
                        if ok_bib
                        else f" (Opslag in centrale SDS-bibliotheek mislukt: {err_bib})"
                    )
                mengsel_naam = resultaat.productnaam.strip()
                if mengsel_naam and mengsel_naam not in toegevoegd:
                    _verwijder_uit_pending_selectie(mengsel_naam)
                _registreer_protocol_sds_synoniemen(
                    eigen_sleutel_mix,
                    "uitgesplitst",
                    mengsel_naam,
                    _verzamel_sds_synoniemen(mengsel_naam, synoniemen_tekst, bib_rij, incl_productnaam=True),
                    toegevoegd,
                )
                st.session_state["tab1_sds_feedback"] = (
                    f"Mengsel uitgesplitst en {len(toegevoegd)} component(en) toegevoegd: {', '.join(toegevoegd)}.{bib_msg}"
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
            componenten_payload = _bouw_componenten_payload()
            geheel_pdf_pad = (bib_rij or {}).get("pdf_pad")
            geheel_h_lijst = verrijk_mengsel_h_zinnen_voor_geheel(
                resultaat.h_zinnen,
                componenten_payload,
                bibliotheek,
                pdf_pad=geheel_pdf_pad,
                vlampunt_c=resultaat.vlampunt_c,
            )
            h_tekst = ", ".join(geheel_h_lijst) if geheel_h_lijst else "Geen"
            cmr_str = "Aangevinkt" if check_cmr_status(geheel_h_lijst, "") else "Uitgevinkt"

            st.session_state["handmatige_stoffen_data"][mengsel_naam] = {
                "CAS-NUMMER": resultaat.cas_nummer or "",
                "H-ZINNEN (TEKST)": h_tekst,
                "CMR": cmr_str,
                "is_handmatig": True,
                "is_mengsel": True,
                "msds_sleutel": eigen_sleutel_mix,
                "original_name": "",
                "componenten_json": componenten_payload,
                "leverancier": resultaat.leverancier,
                "revisiedatum": resultaat.revisiedatum,
                "pdf_pad": (bib_rij or {}).get("pdf_pad"),
                "h_zinnen_afgeleid_uit_tekst": bool(resultaat.h_zinnen_afgeleid_uit_tekst),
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
            bib_msg = ""
            if opt_save_bib_mix:
                ok_bib, err_bib = _sla_mengsel_in_bibliotheek_op(
                    supabase_client,
                    resultaat,
                    componenten_payload,
                    synoniemen_tekst,
                    pdf_bytes,
                    bestaande_rij=bib_rij,
                )
                bib_msg = (
                    " Mengsel + SDS-PDF opgeslagen in centrale SDS-bibliotheek."
                    if ok_bib
                    else f" (Opslag in centrale SDS-bibliotheek mislukt: {err_bib})"
                )
            _voeg_toe_aan_pending_selectie(mengsel_naam)
            _registreer_protocol_sds_synoniemen(
                eigen_sleutel_mix,
                "geheel",
                mengsel_naam,
                _verzamel_sds_synoniemen(mengsel_naam, synoniemen_tekst, bib_rij, incl_productnaam=True),
                [mengsel_naam],
            )
            st.session_state["sds_prefill_pending"][mengsel_naam] = {
                "is_vast": bool(resultaat.is_vast),
                "dampspanning_hpa": resultaat.dampspanning_hpa,
                "concentratie_pct": 100.0,
                "vlampunt_c": resultaat.vlampunt_c,
                "componenten_json": componenten_payload,
                "h_zinnen_afgeleid_uit_tekst": bool(resultaat.h_zinnen_afgeleid_uit_tekst),
            }
            st.session_state["tab1_sds_feedback"] = (
                f"Mengsel '{mengsel_naam}' als één geheel toegevoegd.{bib_msg}"
            )
            st.rerun()


def render_tab_protocol(
    df_stoffen,
    supabase_client,
    weergave_dict,
    db_stoffen_lijst,
    complete_stoffen_lijst,
    szw_index=None,
):
    st.session_state.setdefault("sds_prefill_pending", {})
    st.session_state.setdefault("sds_sessie_overrides", {})
    st.session_state.setdefault("pending_selectie_stoffen", [])
    st.session_state.setdefault("protocol_sds_synoniemen", {})

    bibliotheek = laad_msds_bibliotheek(supabase_client)
    if szw_index is None and supabase_client is not None:
        szw_index = laad_szw_cmr_lijst(supabase_client)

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
            gevonden, herkende_mengsels = vind_stoffen_in_tekst(
                geanalyseerde_tekst,
                df_stoffen,
                st.session_state['handmatige_stoffen_data'],
                msds_bibliotheek=bibliotheek,
                return_mengsels=True,
            )
            st.session_state["tab1_herkende_mengsels"] = herkende_mengsels
            if gevonden or herkende_mengsels:
                st.session_state['gevonden_stoffen'] = gevonden
                for s in gevonden:
                    _voeg_toe_aan_pending_selectie(s)
                if gevonden:
                    st.session_state['nlp_gevonden_melding'] = (
                        f"Gevonden stoffen / Found substances: {', '.join(gevonden)}"
                    )
                else:
                    st.session_state['nlp_gevonden_melding'] = (
                        f"{len(herkende_mengsels)} opgeslagen mengsel(s) herkend in de protocoltekst."
                    )
                st.rerun()
            else:
                st.warning("Geen bekende stoffen gevonden. / No known substances found.")

    herkende_mengsels = st.session_state.get("tab1_herkende_mengsels") or []
    for idx, hm in enumerate(herkende_mengsels):
        kandidaten = hm.get("kandidaten") or ([hm["rij"]] if hm.get("rij") else [])
        if len(kandidaten) > 1:
            st.info(
                f"🧪 **Opgeslagen mengsel herkend** via `'{hm['gematchte_tekst']}'` "
                f"({len(kandidaten)} leveranciers beschikbaar — meest complete SDS staat bovenaan):"
            )
            hm_cols = st.columns([4, 1.3])
            with hm_cols[0]:
                gekozen_kand_idx = st.selectbox(
                    "Kies leverancier",
                    options=list(range(len(kandidaten))),
                    index=0,
                    format_func=lambda i, k_list=kandidaten: _format_leverancier_kandidaat_label(k_list[i]),
                    key=f"tab1_kies_herkend_mengsel_{idx}_{hm['sleutel']}",
                    label_visibility="collapsed",
                )
            with hm_cols[1]:
                if st.button(
                    "Open controlescherm",
                    key=f"tab1_open_herkend_mengsel_{idx}_{hm['sleutel']}",
                ):
                    _laad_mengsel_uit_bibliotheek_in_controlescherm(kandidaten[gekozen_kand_idx])
                    st.rerun()
        elif kandidaten:
            hm_cols = st.columns([4, 1.3])
            with hm_cols[0]:
                st.info(
                    f"🧪 **Opgeslagen mengsel herkend** via `'{hm['gematchte_tekst']}'`: "
                    f"**{hm['productnaam']}**"
                )
            with hm_cols[1]:
                if st.button(
                    "Open controlescherm",
                    key=f"tab1_open_herkend_mengsel_{idx}_{hm['sleutel']}",
                ):
                    _laad_mengsel_uit_bibliotheek_in_controlescherm(kandidaten[0])
                    st.rerun()

    expander_open = bool(
        st.session_state.get("tab1_sds_expander_open", False)
        or "tab1_sds_result" in st.session_state
    )
    with st.expander("📄 Stof of mengsel inlezen via SDS (PDF) / Import via SDS (PDF)", expanded=expander_open):
        sds_feedback = st.session_state.pop("tab1_sds_feedback", None)
        if sds_feedback:
            st.success(sds_feedback)

        opgeslagen_mengsels = bibliotheek.get("mengsels") or {}
        if opgeslagen_mengsels:
            mengsel_sleutels = [""] + list(opgeslagen_mengsels.keys())
            gekozen_sleutel = st.selectbox(
                "Of kies een eerder opgeslagen mengsel/kit uit de SDS-bibliotheek",
                options=mengsel_sleutels,
                format_func=lambda k: (
                    "-- Selecteer opgeslagen mengsel/kit --"
                    if not k
                    else _format_mengsel_optie_label(opgeslagen_mengsels[k])
                ),
                key="tab1_sds_bib_mengsel_select",
            )
            vorige_selectie = st.session_state.get("tab1_sds_vorige_mengsel_select", "")
            if gekozen_sleutel and gekozen_sleutel != vorige_selectie:
                st.session_state["tab1_sds_vorige_mengsel_select"] = gekozen_sleutel
                _laad_mengsel_uit_bibliotheek_in_controlescherm(opgeslagen_mengsels[gekozen_sleutel])
                st.rerun()
            elif not gekozen_sleutel and vorige_selectie:
                st.session_state["tab1_sds_vorige_mengsel_select"] = ""

        sds_pdf = st.file_uploader(
            "Upload één leveranciers-SDS (PDF) / Upload one supplier SDS (PDF)",
            type=["pdf"],
            key="tab1_sds_uploader",
        )
        if st.button("Analyseer SDS (PDF)", key="tab1_sds_analyse_btn", disabled=sds_pdf is None):
            with st.spinner("SDS-PDF analyseren met Gemini..."):
                try:
                    pdf_raw = sds_pdf.getvalue()
                    res = analyseer_sds_pdf(pdf_raw)
                    st.session_state["tab1_sds_result"] = res
                    st.session_state["tab1_sds_filename"] = sds_pdf.name
                    st.session_state["tab1_sds_pdf_bytes"] = pdf_raw
                    st.session_state["tab1_sds_bron"] = "upload"
                    st.session_state["tab1_sds_bibliotheek_rij"] = None
                    st.session_state["tab1_sds_expander_open"] = True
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
                bibliotheek,
                szw_index=szw_index,
                weergave_dict=weergave_dict,
                complete_stoffen_lijst=complete_stoffen_lijst,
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
        "Stoffen voor dit protocol (Zoek op NL/EN naam of CAS-nummer) / Substances for this protocol:",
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
                "Koppel aan bestaande stof (Zoek op NL/EN naam of CAS):",
                ["-- Handmatig invoeren --"] + sorted(db_stoffen_lijst),
                format_func=lambda x: weergave_dict.get(x, x),
            )

            if koppel_keuze != "-- Handmatig invoeren --":
                match_row = df_stoffen[df_stoffen['SORTEERNAAM NL'] == koppel_keuze].iloc[0]

                final_orig = koppel_keuze
                final_cas = str(match_row.get('CAS-NUMMER', ''))
                final_h = str(match_row.get('H-ZINNEN (TEKST)', ''))
                szw_handmatig = check_szw_cmr(final_cas, koppel_keuze, szw_index)
                is_cmr_calc = check_cmr_status(
                    final_h,
                    match_row.get('CMR', ''),
                    is_szw_cmr=szw_handmatig["is_szw_cmr"],
                )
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

    _render_eigen_buffer_samensteller(
        df_stoffen,
        supabase_client,
        bibliotheek,
        weergave_dict,
        complete_stoffen_lijst,
        szw_index=szw_index,
    )

    return gekozen_stoffen


def _haal_stof_metadata_voor_buffer(
    stofnaam: str,
    df_stoffen,
    handmatige_stoffen_data: dict,
    szw_index=None,
) -> dict:
    """Leest CAS, H-zinnen, CMR en ZZS voor een losse stof uit SOFOS of handmatige_stoffen_data."""
    rij = None
    if stofnaam in (handmatige_stoffen_data or {}):
        rij = handmatige_stoffen_data[stofnaam]
    elif df_stoffen is not None and not df_stoffen.empty and "SORTEERNAAM NL" in df_stoffen.columns:
        matches = df_stoffen[df_stoffen["SORTEERNAAM NL"] == stofnaam]
        if not matches.empty:
            rij = matches.iloc[0]

    if rij is None or not hasattr(rij, "get"):
        return {
            "naam": stofnaam,
            "cas_nummer": None,
            "h_zinnen": [],
            "is_cmr": False,
            "is_zzs": False,
        }

    cas_clean = schoon_cas_nummer(rij.get("CAS-NUMMER", ""))
    h_raw = rij.get("H-ZINNEN (TEKST", None)
    if h_raw is None or (not isinstance(h_raw, str) and pd.isna(h_raw)) or str(h_raw).strip() in ("", "Geen"):
        h_raw = rij.get("H-ZINNEN (TEKST)", "")
    h_lijst = normaliseer_h_zinnen(h_raw)
    szw = check_szw_cmr(cas_clean, stofnaam, szw_index) if szw_index else {"is_szw_cmr": False}
    is_cmr = check_cmr_status(h_lijst, rij.get("CMR", ""), is_szw_cmr=szw["is_szw_cmr"])
    is_zzs = is_zzs_waarde(rij.get("ZZS", False))

    return {
        "naam": stofnaam,
        "cas_nummer": cas_clean if is_geldig_cas(cas_clean) else None,
        "h_zinnen": h_lijst,
        "is_cmr": is_cmr,
        "is_zzs": is_zzs,
    }


def _render_eigen_buffer_samensteller(
    df_stoffen,
    supabase_client,
    bibliotheek: dict,
    weergave_dict: dict,
    complete_stoffen_lijst: list[str],
    szw_index=None,
):
    with st.expander("🧪 Eigen buffer / mengsel samenstellen (zonder SDS-PDF)"):
        st.caption(
            "Stel een zelfgemaakte labbuffer of oplossing samen uit losse SOFOS-stoffen en/of eerder "
            "opgeslagen mengsels (zoals GSS1). De app vouwt bronmengsels automatisch uit en past een "
            "transparante CLP-drempelcheck toe."
        )

        buffer_feedback = st.session_state.pop("tab1_eigen_buffer_feedback", None)
        if buffer_feedback:
            st.success(buffer_feedback)

        b_col1, b_col2 = st.columns(2)
        with b_col1:
            buffer_naam = st.text_input(
                "Naam van de buffer / oplossing",
                placeholder="bijv. GSS1, WB2, Binding buffer of Wash buffer 1",
                key="eigen_buf_naam",
            )
            buffer_synoniemen = st.text_input(
                "Optionele synoniemen (gescheiden door ; — bijv. WB1; Second Wash Buffer; 1,3-propaandiol)",
                placeholder="bijv. Guanidine thiocyanate buffer; WB1; 1,3-propaandiol",
                key="eigen_buf_synoniemen",
            )
        with b_col2:
            agg_keuze = st.radio(
                "Aggregatietoestand",
                options=["Vloeistof", "Vast"],
                horizontal=True,
                key="eigen_buf_agg",
            )
            is_vast_buf = agg_keuze == "Vast"
            d_col, v_col = st.columns(2)
            with d_col:
                damp_str = st.text_input(
                    "Geschatte dampdruk (hPa, optioneel)",
                    placeholder="bijv. 23.0",
                    disabled=is_vast_buf,
                    key="eigen_buf_damp",
                )
            with v_col:
                vlampunt_str = st.text_input(
                    "Vlampunt (°C, optioneel)",
                    placeholder="bijv. 24.0 (nooit automatisch gekopieerd)",
                    key="eigen_buf_vlampunt",
                )

        notitie_buf = st.text_input(
            "Korte notitie / bereiding (optioneel)",
            placeholder="bijv. pH 7,5 in water; mengvolgorde of mengwaarschuwing",
            key="eigen_buf_notitie",
        )
        extreme_ph = st.checkbox(
            "pH <= 2 of pH >= 11,5 (extreem zuur/basisch)",
            value=False,
            key="eigen_buf_extreme_ph",
        )
        if extreme_ph:
            st.warning(
                "⚠️ **Extreme pH (<= 2 of >= 11,5):** Overweeg om `H314` / `H318` als voorzorg "
                "via het veld *Optioneel extra H-zinnen toevoegen* hieronder op te nemen."
            )

        extra_h_input = st.text_input(
            "Optioneel extra H-zinnen toevoegen (komma-gescheiden)",
            placeholder="bijv. H314, H318 (voor extreme pH of ontbrekende SOFOS-gevaren)",
            key="eigen_buf_extra_h",
        )

        # Parse optionele numerieke velden veilig
        damp_val = None
        if not is_vast_buf and damp_str.strip():
            try:
                damp_val = max(0.0, float(damp_str.strip().replace(",", ".")))
            except ValueError:
                st.warning("Dampdruk is geen geldig getal en wordt genegeerd.")
        vlampunt_val = None
        if vlampunt_str.strip():
            try:
                vlampunt_val = float(vlampunt_str.strip().replace(",", "."))
            except ValueError:
                st.warning("Vlampunt is geen geldig getal en wordt genegeerd.")

        # Dynamische ingrediëntenkiezer (losse stoffen + bestaande mengsels)
        st.markdown("#### Ingrediënten (losse stoffen en/of opgeslagen mengsels)")
        st.caption(
            "Bijv. 50 ml op 60 ml totaal = 83,3%; bij 50% van 96% ethanol vul je 48,0% in. "
            "Water hoeft niet verplicht toegevoegd te worden."
        )

        st.session_state.setdefault("eigen_buf_aantal_regels", 2)
        opgeslagen_mengsels = (bibliotheek or {}).get("mengsels") or {}
        eigen_sleutel = maak_mengsel_sleutel(buffer_naam.strip()) if buffer_naam.strip() else None

        mengsel_opties: list[str] = []
        mengsel_labels: dict[str, str] = {}
        for m_sleutel, m_rij in opgeslagen_mengsels.items():
            if eigen_sleutel and m_sleutel == eigen_sleutel:
                continue
            if not (m_rij.get("componenten_json") or []):
                continue
            opt_id = f"mengsel_ref::{m_sleutel}"
            mengsel_opties.append(opt_id)
            mengsel_labels[opt_id] = f"[Mengsel] {str(m_rij.get('productnaam') or m_sleutel).strip()}"

        kies_opties = ["-- Kies stof of opgeslagen mengsel --"] + mengsel_opties + list(complete_stoffen_lijst)

        def _format_ingr_optie(opt: str) -> str:
            if opt in mengsel_labels:
                return mengsel_labels[opt]
            return weergave_dict.get(opt, opt)

        gekozen_items: list[dict] = []
        aantal_regels = int(st.session_state["eigen_buf_aantal_regels"])
        for i in range(aantal_regels):
            r_col1, r_col2 = st.columns([3.2, 1.2])
            with r_col1:
                keuze = st.selectbox(
                    f"Ingrediënt {i + 1}",
                    options=kies_opties,
                    format_func=_format_ingr_optie,
                    key=f"eigen_buf_ingr_{i}",
                )
            with r_col2:
                pct = st.number_input(
                    "Aandeel / reken-%",
                    min_value=0.0,
                    max_value=100.0,
                    value=0.0,
                    step=0.5,
                    format="%.2f",
                    key=f"eigen_buf_pct_{i}",
                )

            if keuze != "-- Kies stof of opgeslagen mengsel --" and pct > 0.0:
                if keuze.startswith("mengsel_ref::"):
                    m_sleutel = keuze.split("mengsel_ref::", 1)[1]
                    m_rij = opgeslagen_mengsels.get(m_sleutel) or {}
                    gekozen_items.append(
                        {
                            "type": "mengsel",
                            "sleutel": m_sleutel,
                            "naam": str(m_rij.get("productnaam") or m_sleutel).strip(),
                            "aandeel_pct": float(pct),
                        }
                    )
                else:
                    meta = _haal_stof_metadata_voor_buffer(
                        keuze,
                        df_stoffen,
                        st.session_state.get("handmatige_stoffen_data") or {},
                        szw_index=szw_index,
                    )
                    meta["type"] = "stof"
                    meta["concentratie_max_pct"] = float(pct)
                    gekozen_items.append(meta)

        btn_c1, btn_c2, _ = st.columns([1.4, 1.6, 3.0])
        with btn_c1:
            if st.button("➕ Ingrediënt toevoegen", key="eigen_buf_add_row"):
                st.session_state["eigen_buf_aantal_regels"] = aantal_regels + 1
                st.rerun()
        with btn_c2:
            if aantal_regels > 1 and st.button("➖ Laatste regel weg", key="eigen_buf_del_row"):
                st.session_state["eigen_buf_aantal_regels"] = aantal_regels - 1
                st.rerun()

        # Live voorvertoning (uitvouwen + verrijken met zuivere-stof SDS'en + CLP-drempelfilter)
        uitgevouwen = vouw_mengsel_componenten_uit(
            gekozen_items,
            opgeslagen_mengsels=opgeslagen_mengsels,
            eigen_sleutel=eigen_sleutel,
        )
        uitgevouwen = verrijk_componenten_met_msds_h_zinnen(uitgevouwen, bibliotheek)

        if uitgevouwen:
            st.markdown("#### Live voorvertoning (uitgevouwen basiscomponenten & CLP-drempelcheck)")
            tabel_rijen = []
            for comp in uitgevouwen:
                h_txt_comp = ", ".join(comp.get("h_zinnen") or []) or "Geen"
                if comp.get("sds_verrijkt") and h_txt_comp != "Geen":
                    h_txt_comp = f"{h_txt_comp} ({comp.get('h_zinnen_bron') or 'SOFOS + SDS'})"
                tabel_rijen.append(
                    {
                        "Component": comp["naam"],
                        "CAS": comp.get("cas_nummer") or "Onbekend",
                        "Effectief %": f"{comp['concentratie_max_pct']:g}%",
                        "Herkomst": comp.get("bron_mengsel") or "Los",
                        "H-zinnen (stof)": h_txt_comp,
                        "ZZS": "Ja ⚠️" if comp.get("is_zzs") else "Nee",
                    }
                )
            st.dataframe(pd.DataFrame(tabel_rijen), use_container_width=True, hide_index=True)

            # Eerste pass voor beschikbare fysische en gefilterde H-zinnen
            basis_calc = bereken_mengsel_h_zinnen_met_drempels(
                uitgevouwen,
                extra_h_zinnen=extra_h_input,
                vlampunt_c=vlampunt_val,
                extreme_ph=extreme_ph,
            )

            uitgesloten_h: list[str] = []
            if basis_calc["fysische_h_zinnen"]:
                st.markdown("**Fysische / brandbaarheids-H-zinnen aanpassen:**")
                for fys_code in basis_calc["fysische_h_zinnen"]:
                    meenemen = st.checkbox(
                        f"{fys_code} meenemen — vink uit als het verdunde mengsel niet meer ontvlambaar/reactief is",
                        value=True,
                        key=f"eigen_buf_fys_{fys_code}",
                    )
                    if not meenemen:
                        uitgesloten_h.append(fys_code)

            geforceerd_h: list[str] = []
            if basis_calc["gefilterde_items"]:
                with st.expander(
                    f"ℹ️ Gefilterde H-zinnen onder CLP-drempel ({len(basis_calc['gefilterde_items'])}) — optioneel toch meenemen"
                ):
                    for idx_g, (c_naam, c_pct, c_h, c_reden) in enumerate(basis_calc["gefilterde_items"]):
                        toch_aan = st.checkbox(
                            f"Toch meenemen: **{c_h}** ({c_naam}, {c_pct:g}%) — {c_reden}",
                            value=False,
                            key=f"eigen_buf_force_{idx_g}_{c_naam}_{c_h}",
                        )
                        if toch_aan:
                            geforceerd_h.append(c_h)

            # Definitieve berekening met gebruikerskeuzes
            definitief = bereken_mengsel_h_zinnen_met_drempels(
                uitgevouwen,
                extra_h_zinnen=extra_h_input,
                geforceerd_actieve_h_zinnen=geforceerd_h,
                uitgesloten_h_zinnen=uitgesloten_h,
                vlampunt_c=vlampunt_val,
                extreme_ph=extreme_ph,
            )

            actieve_h = definitief["actieve_h_zinnen"]
            actieve_h_txt = ", ".join(actieve_h) if actieve_h else "Geen"
            coshh_buf = bereken_coshh_klasse(actieve_h_txt)
            szw_buf = heeft_szw_cmr_boven_drempel(uitgevouwen, szw_index, drempel_pct=0.1)
            is_cmr_buf = check_cmr_status(actieve_h, "", is_szw_cmr=szw_buf["is_szw_cmr"])
            afval_buf, afval_reden_buf = bepaal_mengsel_afvalcategorie(
                buffer_naam.strip() or "Eigen buffer",
                actieve_h,
                uitgevouwen,
                vlampunt_c=vlampunt_val,
            )

            p1, p2, p3 = st.columns(3)
            p1.metric("Actieve H-zinnen", actieve_h_txt)
            p2.metric("COSHH / CMR", f"{coshh_buf} | {'CMR ⚠️' if is_cmr_buf else 'Geen CMR'}")
            p3.metric("Voorgestelde afvalcat.", afval_buf.split(" - ")[0] if " - " in afval_buf else afval_buf)
            if afval_reden_buf:
                st.caption(f"♻️ *Afvalbepaling: {afval_buf} — {afval_reden_buf}*")
            if szw_buf["is_szw_cmr"]:
                st.warning(f"📋 **{formatteer_szw_cmr_bron(szw_buf)}**")

            if definitief["ongeldige_extra_h_zinnen"]:
                st.warning(
                    f"⚠️ Ongeldige extra H-zin(nen) genegeerd: {', '.join(definitief['ongeldige_extra_h_zinnen'])} "
                    "(gebruik bijv. `H314, H318` of `EUH208`)."
                )

            if definitief["waarschuwingen"]:
                st.info("**CLP- & veiligheidswaarschuwingen:**\n" + "\n".join(f"- {w}" for w in definitief["waarschuwingen"]))

            if st.button(
                "💾 Opslaan in bibliotheek & open in controlescherm",
                type="primary",
                key="eigen_buf_save_btn",
            ):
                naam_clean = buffer_naam.strip()
                if not naam_clean:
                    st.error("Vul eerst een naam voor de buffer/oplossing in.")
                else:
                    sleutel_opslag = maak_mengsel_sleutel(naam_clean)
                    opgeslagen_record = {
                        "sleutel": sleutel_opslag,
                        "cas_nummer": None,
                        "productnaam": naam_clean,
                        "catalogusnummer": notitie_buf.strip()[:120] if notitie_buf.strip() else None,
                        "type_product": "mengsel",
                        "dampspanning_hpa": damp_val,
                        "is_vast": is_vast_buf,
                        "vlampunt_c": vlampunt_val,
                        "oel_mg_m3": None,
                        "h_zinnen_sds": actieve_h,
                        "is_cmr_sds": is_cmr_buf,
                        "h_zinnen_afgeleid_uit_tekst": False,
                        "componenten_json": uitgevouwen,
                        "leverancier": "Eigen labbuffer / recept",
                        "revisiedatum": None,
                        "synoniemen": buffer_synoniemen.strip(),
                        "pdf_pad": None,
                    }
                    opslag_msg = ""
                    if supabase_client:
                        try:
                            opgeslagen_record = sla_msds_op(
                                supabase_client,
                                sleutel_opslag,
                                opgeslagen_record,
                                pdf_bytes=None,
                            )
                            opslag_msg = " Opgeslagen in centrale bibliotheek."
                        except Exception as exc:
                            st.error(f"Kon eigen buffer niet opslaan in Supabase: {exc}")
                            opslag_msg = " (Alleen lokaal geopend in controlescherm.)"

                    _laad_mengsel_uit_bibliotheek_in_controlescherm(opgeslagen_record)
                    st.session_state["tab1_eigen_buffer_feedback"] = (
                        f"Eigen buffer '{naam_clean}' geopend in het mengsel-controlescherm.{opslag_msg}"
                    )
                    st.rerun()
