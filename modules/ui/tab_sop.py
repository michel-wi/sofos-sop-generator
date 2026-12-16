from datetime import datetime
import re
import streamlit as st

from modules.berekeningen import (
    bepaal_risico_kleur,
    bereken_blootstellingsscore,
    bereken_coshh_klasse,
    formatteer_blootstellingsscore,
    heeft_ontbrekende_dampdruk_waarschuwing,
)


def formatteer_stop_strategie(sub: str, tech: str, org: str, pbm: str) -> str:
    return "\n".join(
        [
            "**STOP-strategie / strategy:**",
            f"- **Substitutie / Substitution:** *{sub}*",
            f"- **Technisch / Technical:** *{tech}*",
            f"- **Organisatorisch / Organizational:** *{org}*",
            f"- **PBM / PPE:** *{pbm}*",
        ]
    )


def render_tab_sop(gekozen_stoffen, beoordelingen):
    st.markdown("## Standard Operating Procedure (SOP)")
    st.markdown(f"**Document-ID:** SOP-{datetime.now().strftime('%Y-%m-%d')}")
    st.markdown("---")
    st.markdown("### 1. Werkprotocol / Work Protocol")
    if 'protocol_tekst' in st.session_state and st.session_state['protocol_tekst']:
        protocol_geannoteerd = st.session_state['protocol_tekst'].replace('\n', '\n\n')
        for stof in gekozen_stoffen:
            display_naam = beoordelingen[stof]['display_naam']
            patroon = re.compile(re.escape(stof), re.IGNORECASE)
            protocol_geannoteerd = patroon.sub(f"**🧪 {display_naam}**", protocol_geannoteerd)
        st.markdown(protocol_geannoteerd)
    else:
        st.markdown("*Geen protocol geüpload. / No protocol uploaded.*")

    st.markdown("---")
    st.markdown("### 2. Chemische Risicobeoordelingen / Chemical Risk Assessments")
    st.info(
        "♻️ **Mengselregel afvalverwerking:** Een mengsel of reactieoplossing gaat altijd in zijn geheel in het afvalvat van de strengste aanwezige categorie."
    )
    if not gekozen_stoffen:
        st.markdown("*Geen stoffen geselecteerd. / No substances selected.*")

    for index, stof in enumerate(gekozen_stoffen):
        b = beoordelingen[stof]
        display_naam = b['display_naam']
        Ei, score_EM, exp_klasse = bereken_blootstellingsscore(
            b['damp'],
            b['vast'],
            b['h_val'][1],
            1,
            b['v_val'][1],
            b['d_val'][1],
            b['f_val'][1],
            concentratie=b.get('concentratie', 100.0),
        )
        coshh = bereken_coshh_klasse(b['h_zinnen'])
        risico_kleur = bepaal_risico_kleur(coshh, exp_klasse, b['is_cmr'])

        st.markdown(f"#### 2.{index+1} {display_naam} (CAS: {b['cas']})")
        if b.get('is_handmatig'):
            st.info(
                "ℹ️ **Advies / Notice:** Deze stof is handmatig toegevoegd. Raadpleeg altijd het Veiligheidsinformatieblad (SDS) van de leverancier. Indien deze stof veel gebruikt wordt, stuur dan een e-mail naar *Afdeling Veiligheid en Milieu@Lumc.nl* om deze aan de centrale databank toe te voegen."
            )
        if b['is_cmr']:
            st.error(
                "🚨 **OFFICIELE CMR-STOF / OFFICIAL CMR SUBSTANCE (Wettelijke vervangingsverplichting / Legal substitution obligation)**"
            )

        vlampunt_txt = (
            f" | **Vlampunt / Flash point:** {b['vlampunt_c']:g} °C"
            if b.get('vlampunt_c') is not None
            else ""
        )
        st.markdown(
            f"- **H-zinnen / H-statements:** {b['h_zinnen']} | **Dampdruk / Vapor pressure:** {b['damp']} hPa | **Concentratie / Concentration:** {b.get('concentratie', 100.0):g}%{vlampunt_txt} | **COSHH:** {coshh}"
        )
        st.markdown(f"- **Handeling / Handling:** {b['h_val'][0]}, {b['v_val'][0]}")

        score_tekst = (
            f"Berekende score: `{formatteer_blootstellingsscore(score_EM)}` | "
            f"Blootstellingsklasse {exp_klasse} | {risico_kleur}"
        )
        if "Groen" in risico_kleur or "Low" in risico_kleur:
            st.success(score_tekst)
        elif "Oranje" in risico_kleur or "Medium" in risico_kleur:
            st.warning(score_tekst)
        else:
            st.error(score_tekst)

        if heeft_ontbrekende_dampdruk_waarschuwing(b['damp'], b['vast']):
            st.warning(
                "Let op: Score = 0 door ontbrekende dampdruk (0,0 hPa) — vul de dampdruk uit Rubriek 9 / GESTIS in, "
                "of splits het mengsel in Tab 1 uit naar losse componenten."
            )

        st.markdown(formatteer_stop_strategie(b['sub'], b['tech'], b['org'], b['pbm']))
        afval_reden = b.get("afval_reden")
        if afval_reden:
            st.markdown(f"**Afvalverwerking / Waste Disposal:** ♻️ *{b['afval']}* — {afval_reden}")
        else:
            st.markdown(f"**Afvalverwerking / Waste Disposal:** ♻️ *{b['afval']}*")
        st.write("")

    st.markdown("---")
    st.markdown("### 3. Calamiteiten & Spill Protocol / Emergencies & Spill Protocol")
    spill_bilingual = """- **Kleine spill / Small spill (< 50 ml):** Ruim direct op met absorptiematerialen (spill kit). Gooi afval in chemische afvalbak. / Clean up immediately using absorption materials (spill kit). Dispose of waste in chemical waste bin.
- **Grote spill / Large spill (> 250 ml vluchtige stoffen / volatile substances):** Ruim dit niet zelf op zonder adembescherming. Ontruim het lab, sluit deuren, waarschuw BHV. / Do not clean this up yourself without respiratory protection. Evacuate the lab, close doors, alert emergency response (BHV)."""
    st.markdown(spill_bilingual)
    st.divider()
    st.caption(
        "Druk op Ctrl+P of Cmd+P in je browser om dit complete SOP document als PDF op te slaan. / Press Ctrl+P or Cmd+P in your browser to save this complete SOP document as a PDF."
    )
