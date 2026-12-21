from datetime import datetime
import html
import re
import streamlit as st

from modules.afval import schoon_cas_nummer
from modules.berekeningen import (
    bepaal_risico_kleur,
    bereken_blootstellingsscore,
    bereken_coshh_klasse,
    check_cmr_status,
    check_szw_cmr,
    combineer_h_zinnen_unie,
    extraheer_cmr_codes,
    formatteer_blootstellingsscore,
    formatteer_szw_cmr_bron,
    heeft_ontbrekende_dampdruk_waarschuwing,
)
from modules.database import formatteer_stof_weergavenaam, laad_szw_cmr_lijst, schoon_stofnaam
from modules.msds_bibliotheek import (
    bouw_mengsel_regex,
    is_geldig_cas,
    laad_msds_bibliotheek,
    normaliseer_mengsel_zoekterm,
    parse_synoniemen,
    strip_merk_prefix,
)
from modules.nlp import extraheer_engelse_zoektermen
from modules.ui.sop_leeswijzer import maak_leeswijzer_html


def _bouw_term_patroon(term: str, flexibel_mengsel: bool = False) -> re.Pattern | None:
    schoon = str(term or "").strip()
    if not schoon:
        return None
    if flexibel_mengsel:
        patroon = bouw_mengsel_regex(schoon)
        if patroon is not None:
            return patroon
    return re.compile(r"(?<!\w)" + re.escape(schoon) + r"(?!\w)", re.IGNORECASE)


def _verzamel_engelse_namen_voor_stoffen(
    gekozen_stoffen: list[str],
    beoordelingen: dict | None = None,
    df_stoffen=None,
) -> dict[str, list[str]]:
    """Haalt per gekozen stof (SORTEERNAAM NL) alle opgeschoonde SORTEERNAAM EN-waarden op."""
    per_stof: dict[str, list[str]] = {s: [] for s in gekozen_stoffen}
    gekozen_set = set(gekozen_stoffen)

    if (
        df_stoffen is not None
        and not getattr(df_stoffen, "empty", True)
        and "SORTEERNAAM NL" in df_stoffen.columns
        and "SORTEERNAAM EN" in df_stoffen.columns
    ):
        for _, row in df_stoffen.iterrows():
            nl_naam = schoon_stofnaam(row.get("SORTEERNAAM NL", ""))
            if nl_naam not in gekozen_set:
                continue
            en_naam = schoon_stofnaam(row.get("SORTEERNAAM EN", ""))
            if en_naam and en_naam not in per_stof[nl_naam]:
                per_stof[nl_naam].append(en_naam)

    for stof in gekozen_stoffen:
        b = (beoordelingen or {}).get(stof) or {}
        en_uit_beoordeling = schoon_stofnaam(b.get("sorteernaam_en", ""))
        if en_uit_beoordeling and en_uit_beoordeling not in per_stof[stof]:
            per_stof[stof].append(en_uit_beoordeling)

    return per_stof


def _verzamel_annotatie_regels(
    gekozen_stoffen: list[str],
    beoordelingen: dict,
    protocol_sds_synoniemen: dict | None = None,
    msds_bibliotheek: dict | None = None,
    df_stoffen=None,
) -> list[dict]:
    gekozen_lijst = list(gekozen_stoffen or [])
    gekozen_set = set(gekozen_lijst)
    gekozen_lower = {s.strip().lower(): s for s in gekozen_lijst if str(s or "").strip()}
    gekozen_norm = {
        normaliseer_mengsel_zoekterm(s): s
        for s in gekozen_lijst
        if normaliseer_mengsel_zoekterm(s)
    }

    regels: list[dict] = []
    gezien_termen: set[str] = set()

    def _voeg_regel_toe(term: str, kind: str, label: str, flexibel_mengsel: bool = False):
        schoon = str(term or "").strip()
        if not schoon:
            return
        if kind in ("synoniem", "en") and len(schoon) < 3:
            return
        dedup_sleutel = (
            normaliseer_mengsel_zoekterm(schoon) if flexibel_mengsel else schoon.lower()
        ) or schoon.lower()
        if dedup_sleutel in gezien_termen:
            return
        regex = _bouw_term_patroon(schoon, flexibel_mengsel=flexibel_mengsel)
        if regex is None:
            return
        gezien_termen.add(dedup_sleutel)
        regels.append(
            {
                "term": schoon,
                "kind": kind,
                "label": label,
                "regex": regex,
                "prioriteit": 0 if kind in ("exact", "en") else 1,
            }
        )

    # 1) Exact gekozen stofnamen & handmatige synoniemen (ongewijzigde weergave)
    for stof in gekozen_lijst:
        b = (beoordelingen or {}).get(stof) or {}
        display_naam = str(b.get("display_naam") or stof).strip()
        heeft_scheiders = any(ch in stof for ch in ("/", ":", "-", "–", "—"))
        _voeg_regel_toe(stof, "exact", display_naam, flexibel_mengsel=heeft_scheiders)

    # 1b) SORTEERNAAM EN + veilige Engelse basisnamen (hergebruikt modules.nlp.extraheer_engelse_zoektermen)
    engelse_namen_per_stof = _verzamel_engelse_namen_voor_stoffen(
        gekozen_lijst,
        beoordelingen=beoordelingen,
        df_stoffen=df_stoffen,
    )
    for stof in gekozen_lijst:
        for naam_en in engelse_namen_per_stof.get(stof, []):
            for en_term in extraheer_engelse_zoektermen(naam_en):
                _voeg_regel_toe(en_term, "en", en_term, flexibel_mengsel=False)

    # 2) Sessie-koppelingen vanuit Tab 1 SDS-controlescherm (geheel mengsel, uitgesplitst mengsel, zuivere stof)
    for entry in (protocol_sds_synoniemen or {}).values():
        if not isinstance(entry, dict):
            continue
        doel_stoffen = [s for s in (entry.get("doel_stoffen") or []) if s in gekozen_set]
        if not doel_stoffen:
            continue
        modus = entry.get("modus", "geheel")
        if modus == "uitgesplitst":
            doel_label = ", ".join(doel_stoffen)
            flexibel = True
        elif modus == "geheel":
            doel_label = doel_stoffen[0]
            flexibel = True
        else:
            doel_label = doel_stoffen[0]
            flexibel = False

        for syn in entry.get("synoniemen") or []:
            _voeg_regel_toe(syn, "synoniem", doel_label, flexibel_mengsel=flexibel)

    # 3) Fallback vanuit centrale SDS-bibliotheek (msds_gegevens)
    if isinstance(msds_bibliotheek, dict):
        # 3a) CAS-index van actieve stoffen in gekozen_stoffen
        cas_naar_stoffen: dict[str, list[str]] = {}
        for stof in gekozen_lijst:
            b = (beoordelingen or {}).get(stof) or {}
            cas_clean = schoon_cas_nummer(b.get("cas"))
            if is_geldig_cas(cas_clean):
                cas_naar_stoffen.setdefault(cas_clean, []).append(stof)

        # 3b) Mengsels in msds_bibliotheek (geheel gekozen of via uitgesplitste componenten)
        for rij in (msds_bibliotheek.get("mengsels") or {}).values():
            if not isinstance(rij, dict):
                continue
            productnaam = str(rij.get("productnaam") or "").strip()
            merkvrij = strip_merk_prefix(productnaam)
            kandidaat_termen = []
            if productnaam:
                kandidaat_termen.append(productnaam)
            if merkvrij and merkvrij.lower() != productnaam.lower():
                kandidaat_termen.append(merkvrij)
            kandidaat_termen.extend(parse_synoniemen(rij.get("synoniemen")))

            gekozen_mengsel = (
                gekozen_lower.get(productnaam.lower())
                or gekozen_norm.get(normaliseer_mengsel_zoekterm(productnaam))
                or (gekozen_norm.get(normaliseer_mengsel_zoekterm(merkvrij)) if merkvrij else None)
            )
            if gekozen_mengsel:
                for term in kandidaat_termen:
                    _voeg_regel_toe(term, "synoniem", gekozen_mengsel, flexibel_mengsel=True)
                continue

            # Fallback voor uitgesplitst mengsel op basis van component-CAS-matches in gekozen_stoffen
            componenten = rij.get("componenten_json") or []
            comp_cas_lijst = [
                schoon_cas_nummer(c.get("cas_nummer"))
                for c in componenten
                if isinstance(c, dict) and is_geldig_cas(c.get("cas_nummer"))
            ]
            if comp_cas_lijst:
                actieve_comp_stoffen: list[str] = []
                for c_cas in comp_cas_lijst:
                    for s in cas_naar_stoffen.get(c_cas, []):
                        if s not in actieve_comp_stoffen:
                            actieve_comp_stoffen.append(s)
                min_matches = 1 if len(comp_cas_lijst) == 1 else 2
                if len(actieve_comp_stoffen) >= min_matches:
                    doel_label = ", ".join(actieve_comp_stoffen)
                    for term in kandidaat_termen:
                        _voeg_regel_toe(term, "synoniem", doel_label, flexibel_mengsel=True)

        # 3c) Zuivere stoffen in msds_bibliotheek via CAS-match
        zuivere_stoffen = msds_bibliotheek.get("zuivere_stoffen") or {}
        for cas_clean, stof_namen in cas_naar_stoffen.items():
            rij = zuivere_stoffen.get(cas_clean)
            if not isinstance(rij, dict):
                continue
            doel_stof = stof_namen[0]
            for syn in parse_synoniemen(rij.get("synoniemen")):
                _voeg_regel_toe(syn, "synoniem", doel_stof, flexibel_mengsel=False)

    regels.sort(key=lambda r: (-len(r["term"]), r["prioriteit"]))
    return regels


def annoteer_werkprotocol(
    protocol_tekst: str,
    gekozen_stoffen: list[str],
    beoordelingen: dict,
    protocol_sds_synoniemen: dict | None = None,
    msds_bibliotheek: dict | None = None,
    df_stoffen=None,
) -> str:
    """
    Markeert alle gekozen stoffen (NL + EN + veilige EN-basisnamen), handmatige
    synoniemen én SDS-synoniemen in één gecombineerde regex-pass (langste term eerst),
    zodat geneste/dubbele markeringen binnen haakjes uitgesloten zijn.
    """
    if not protocol_tekst:
        return ""

    regels = _verzamel_annotatie_regels(
        gekozen_stoffen,
        beoordelingen,
        protocol_sds_synoniemen=protocol_sds_synoniemen,
        msds_bibliotheek=msds_bibliotheek,
        df_stoffen=df_stoffen,
    )
    if not regels:
        return protocol_tekst

    gecombineerd = re.compile(
        "|".join(f"(?:{r['regex'].pattern})" for r in regels),
        re.IGNORECASE,
    )

    def _vervang(match: re.Match) -> str:
        gevonden = match.group(0)
        for regel in regels:
            if regel["regex"].fullmatch(gevonden):
                if regel["kind"] == "exact":
                    return f"**🧪 {regel['label']}**"
                if regel["kind"] == "en":
                    return f"**🧪 {gevonden}**"
                doel_label = regel["label"]
                if gevonden.strip().lower() == doel_label.strip().lower():
                    return f"**🧪 {gevonden}**"
                return f"**🧪 {gevonden} ({doel_label})**"
        return gevonden

    return gecombineerd.sub(_vervang, protocol_tekst)


def _extraheer_handeling_label(waarde) -> str:
    if isinstance(waarde, (tuple, list)):
        waarde = waarde[0] if waarde else ""
    return str(waarde or "").strip()


def formatteer_handeling(
    hoeveelheid=None,
    ventilatie=None,
    tijdsduur=None,
    frequentie=None,
) -> str:
    regels = ["**Handeling / Handling:**"]
    velden = [
        ("Hoeveelheid / Quantity", hoeveelheid),
        ("Ventilatie / Ventilation", ventilatie),
        ("Tijdsduur / Duration", tijdsduur),
        ("Frequentie / Frequency", frequentie),
    ]
    for label, waarde in velden:
        tekst = _extraheer_handeling_label(waarde)
        if tekst:
            regels.append(f"- **{label}:** *{tekst}*")
    return "\n".join(regels)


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


def formatteer_extra_opmerkingen(extra_opmerkingen: str | None) -> str:
    """
    Formatteert het optionele veld `extra_opmerkingen` veilig als HTML voor Tab 3 (SOP).
    Geeft een lege string terug als het veld leeg is of alleen witruimte/lege regels bevat.
    """
    if extra_opmerkingen is None:
        return ""
    schoon = str(extra_opmerkingen).replace("\r\n", "\n").replace("\r", "\n").strip()
    if not schoon:
        return ""

    regels_html = "<br>".join(html.escape(regel, quote=False) for regel in schoon.split("\n"))
    return (
        '<div style="margin: 0.25rem 0 0.65rem 0; break-inside: avoid; page-break-inside: avoid;">'
        "<strong>Extra opmerkingen / Extra remarks:</strong> "
        f"<em>{regels_html}</em>"
        "</div>"
    )


def _bepaal_sop_display_naam(stof: str, beoordeling: dict | None) -> str:
    b = beoordeling or {}
    naam_en = b.get("sorteernaam_en", "")
    display = str(b.get("display_naam") or "").strip()
    if display and display != stof:
        return display
    return formatteer_stof_weergavenaam(stof, naam_en) or display or stof


def render_tab_sop(
    gekozen_stoffen,
    beoordelingen,
    supabase_client=None,
    msds_bibliotheek=None,
    szw_index=None,
    df_stoffen=None,
):
    if msds_bibliotheek is None and supabase_client is not None:
        msds_bibliotheek = laad_msds_bibliotheek(supabase_client)
    if szw_index is None and supabase_client is not None:
        szw_index = laad_szw_cmr_lijst(supabase_client)

    st.markdown(
        """<style>
@media print {
    html,
    body,
    .stApp,
    [data-testid="stAppViewContainer"],
    [data-testid="stMain"],
    [data-testid="stMainBlockContainer"],
    .block-container {
        height: auto !important;
        min-height: 0 !important;
        padding-bottom: 0 !important;
        margin-bottom: 0 !important;
        overflow: visible !important;
    }
    header,
    footer,
    [data-testid="stHeader"],
    [data-testid="stToolbar"],
    [data-testid="stDecoration"],
    [data-testid="stStatusWidget"],
    [data-testid="stBottom"],
    [data-testid="stCheckbox"],
    [data-testid="stTabs"] [role="tablist"],
    .sop-niet-printen,
    [data-testid="stElementContainer"]:has(.sop-niet-printen),
    .element-container:has(.sop-niet-printen) {
        display: none !important;
        margin: 0 !important;
        padding: 0 !important;
    }
}
</style>""",
        unsafe_allow_html=True,
    )

    toon_leeswijzer = st.checkbox(
        "Voeg leeswijzer risicobeoordeling toe aan SOP / Include risk assessment guide in SOP",
        value=False,
        key="sop_toon_leeswijzer",
    )

    st.markdown("## Standard Operating Procedure (SOP)")
    st.markdown(f"**Document-ID:** SOP-{datetime.now().strftime('%Y-%m-%d')}")
    st.markdown("---")
    st.markdown("### 1. Werkprotocol / Work Protocol")
    if 'protocol_tekst' in st.session_state and st.session_state['protocol_tekst']:
        protocol_geannoteerd = annoteer_werkprotocol(
            st.session_state['protocol_tekst'].replace('\n', '\n\n'),
            gekozen_stoffen,
            beoordelingen,
            protocol_sds_synoniemen=st.session_state.get('protocol_sds_synoniemen'),
            msds_bibliotheek=msds_bibliotheek,
            df_stoffen=df_stoffen,
        )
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
        display_naam = _bepaal_sop_display_naam(stof, b)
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
        eff_h_zinnen = b.get('h_zinnen', 'Geen')
        cas_clean_sop = schoon_cas_nummer(b.get('cas'))
        if (
            isinstance(msds_bibliotheek, dict)
            and is_geldig_cas(cas_clean_sop)
            and not b.get('is_mengsel')
        ):
            zuiver_sds = (msds_bibliotheek.get("zuivere_stoffen") or {}).get(cas_clean_sop)
            if isinstance(zuiver_sds, dict) and zuiver_sds.get("h_zinnen_sds"):
                unie_h_sop = combineer_h_zinnen_unie(eff_h_zinnen, zuiver_sds.get("h_zinnen_sds"))
                if unie_h_sop:
                    eff_h_zinnen = ", ".join(unie_h_sop)
        coshh = bereken_coshh_klasse(eff_h_zinnen)
        szw_match = b.get('szw_cmr')
        if szw_match is None and szw_index is not None:
            szw_match = check_szw_cmr(b.get('cas'), stof, szw_index)
        is_szw_cmr = bool(szw_match and szw_match.get('is_szw_cmr'))
        is_cmr_definitief = check_cmr_status(
            eff_h_zinnen,
            b.get('is_cmr', False),
            is_cmr_sds=bool(b.get('sds_is_cmr', False)),
            is_szw_cmr=is_szw_cmr,
        )
        risico_kleur = bepaal_risico_kleur(coshh, exp_klasse, is_cmr_definitief)

        st.markdown(f"#### 2.{index+1} {display_naam} (CAS: {b['cas']})")
        if b.get('is_handmatig'):
            st.info(
                "ℹ️ **Advies / Notice:** Deze stof is handmatig toegevoegd. Raadpleeg altijd het Veiligheidsinformatieblad (SDS) van de leverancier."
            )
        if is_cmr_definitief:
            cmr_bronnen_nl = []
            cmr_bronnen_en = []
            if b.get('sofos_is_cmr'):
                cmr_bronnen_nl.append("SOFOS")
                cmr_bronnen_en.append("SOFOS")
            if b.get('sds_is_cmr') or extraheer_cmr_codes(b.get('h_zinnen', '')):
                cmr_bronnen_nl.append("MSDS / H-zinnen")
                cmr_bronnen_en.append("MSDS / H-statements")
            if is_szw_cmr:
                cmr_bronnen_nl.append(formatteer_szw_cmr_bron(szw_match, engels=False))
                cmr_bronnen_en.append(formatteer_szw_cmr_bron(szw_match, engels=True))

            cmr_banner = (
                "🚨 **OFFICIELE CMR-STOF / OFFICIAL CMR SUBSTANCE "
                "(Wettelijke vervangingsverplichting / Legal substitution obligation)**"
            )
            if cmr_bronnen_nl:
                cmr_banner += (
                    f"\n\n**Bron / Source:** {' | '.join(cmr_bronnen_nl)}"
                    + (
                        f" / {' | '.join(cmr_bronnen_en)}"
                        if cmr_bronnen_en != cmr_bronnen_nl
                        else ""
                    )
                )
            st.error(cmr_banner)

        vlampunt_txt = (
            f" | **Vlampunt / Flash point:** {b['vlampunt_c']:g} °C"
            if b.get('vlampunt_c') is not None
            else ""
        )
        st.markdown(
            f"- **H-zinnen / H-statements:** {eff_h_zinnen} | **Dampdruk / Vapor pressure:** {b['damp']} hPa | **Concentratie / Concentration:** {b.get('concentratie', 100.0):g}%{vlampunt_txt} | **COSHH:** {coshh}"
        )
        st.markdown(
            formatteer_handeling(
                b.get('h_val'),
                b.get('v_val'),
                b.get('d_val'),
                b.get('f_val'),
            )
        )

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
        extra_opm_html = formatteer_extra_opmerkingen(b.get("extra_opmerkingen"))
        if extra_opm_html:
            st.markdown(extra_opm_html, unsafe_allow_html=True)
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
    if toon_leeswijzer:
        st.markdown(maak_leeswijzer_html(), unsafe_allow_html=True)
    st.markdown(
        '<div class="sop-niet-printen">'
        '<hr style="border: none; border-top: 1px solid rgba(49, 51, 63, 0.2); margin: 1.5rem 0 0.75rem 0;" />'
        '<div style="color: #6B7280; font-size: 0.875rem;">'
        "Druk op Ctrl+P of Cmd+P in je browser om dit complete SOP document als PDF op te slaan. "
        "Sluit dit tabblad zodra de PDF is opgeslagen. / "
        "Press Ctrl+P or Cmd+P in your browser to save this complete SOP document as a PDF. "
        "Close this tab once the PDF is saved."
        "</div>"
        "</div>",
        unsafe_allow_html=True,
    )
