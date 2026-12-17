"""Herbruikbare HTML-bijlage met de leeswijzer voor de chemische risicobeoordeling in Tab 3 (SOP)."""


def maak_leeswijzer_html() -> str:
    """
    Genereert de complete HTML + CSS voor de optionele bijlage 'Leeswijzer Chemische Risicobeoordeling'.
    Bevat print-CSS (`print-color-adjust: exact`, `page-break-before: always`, `break-inside: avoid`)
    zodat kleuren en tabelindeling ook bij Ctrl+P / Opslaan als PDF behouden blijven.
    """
    return """<style>
.sop-leeswijzer {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
  color: #1F2937;
  font-size: 13.5px;
  line-height: 1.5;
  margin-top: 1.5rem;
  -webkit-print-color-adjust: exact;
  print-color-adjust: exact;
}
.sop-leeswijzer * {
  box-sizing: border-box;
  -webkit-print-color-adjust: exact;
  print-color-adjust: exact;
}
.sop-lw-header {
  background-color: #1B365D;
  color: #FFFFFF;
  padding: 16px 20px;
  border-radius: 6px;
  margin-bottom: 14px;
}
.sop-lw-header h2 {
  margin: 0 0 6px 0;
  font-size: 18px;
  font-weight: 700;
  color: #FFFFFF;
  line-height: 1.3;
}
.sop-lw-header p {
  margin: 0;
  font-size: 13px;
  color: #E2E8F0;
}
.sop-lw-kader {
  background-color: #F8FAFC;
  border: 1px solid #CBD5E1;
  border-left: 4px solid #1B365D;
  border-radius: 5px;
  padding: 12px 16px;
  margin-bottom: 16px;
  break-inside: avoid;
  page-break-inside: avoid;
}
.sop-lw-kader h3 {
  margin: 0 0 8px 0;
  font-size: 14.5px;
  color: #1B365D;
}
.sop-lw-kader ul {
  margin: 0;
  padding-left: 18px;
}
.sop-lw-kader li {
  margin-bottom: 4px;
}
.sop-lw-kader-rood {
  background-color: #FEF2F2;
  border: 1px solid #FCA5A5;
  border-left: 4px solid #991B1B;
  border-radius: 5px;
  padding: 12px 16px;
  margin: 12px 0 14px 0;
  break-inside: avoid;
  page-break-inside: avoid;
}
.sop-lw-kader-rood h4 {
  margin: 0 0 6px 0;
  font-size: 14px;
  color: #991B1B;
}
.sop-lw-kader-rood ol {
  margin: 0;
  padding-left: 18px;
}
.sop-lw-kader-rood li {
  margin-bottom: 4px;
}
.sop-lw-sectie {
  margin-bottom: 18px;
}
.sop-lw-sectie h3 {
  margin: 16px 0 6px 0;
  padding-bottom: 4px;
  border-bottom: 2px solid #1B365D;
  font-size: 15px;
  color: #1B365D;
  break-after: avoid;
  page-break-after: avoid;
}
.sop-lw-sectie h4 {
  margin: 12px 0 6px 0;
  font-size: 14px;
  color: #1B365D;
  break-after: avoid;
  page-break-after: avoid;
}
.sop-lw-toelichting {
  margin: 0 0 8px 0;
  color: #374151;
}
.sop-lw-noot {
  margin: 6px 0 0 0;
  font-size: 12px;
  color: #4B5563;
  font-style: italic;
}
.sop-lw-tabel {
  width: 100%;
  border-collapse: collapse;
  margin: 8px 0;
  font-size: 12.8px;
  break-inside: avoid;
  page-break-inside: avoid;
}
.sop-lw-tabel th {
  background-color: #1B365D;
  color: #FFFFFF;
  text-align: left;
  padding: 7px 9px;
  border: 1px solid #1B365D;
  font-weight: 600;
}
.sop-lw-tabel td {
  padding: 7px 9px;
  border: 1px solid #CBD5E1;
  vertical-align: top;
}
.sop-lw-tabel tbody tr:nth-child(even) td {
  background-color: #F8FAFC;
}
.sop-lw-matrix th,
.sop-lw-matrix td {
  text-align: center;
  vertical-align: middle;
}
.sop-lw-matrix th:first-child,
.sop-lw-matrix td:first-child,
.sop-lw-matrix th:nth-child(2),
.sop-lw-matrix td:nth-child(2) {
  text-align: left;
}
.sop-lw-groen {
  background-color: #E6F4EA !important;
  color: #137333 !important;
  font-weight: 600;
}
.sop-lw-oranje {
  background-color: #FEF3C7 !important;
  color: #9A3412 !important;
  font-weight: 600;
}
.sop-lw-rood {
  background-color: #FEE2E2 !important;
  color: #991B1B !important;
  font-weight: 600;
}
.sop-lw-badge {
  display: inline-block;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
  white-space: nowrap;
}
.sop-lw-code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12.2px;
  background-color: #EDF2F7;
  padding: 1px 5px;
  border-radius: 3px;
  color: #1E293B;
}
@media print {
  .sop-leeswijzer {
    page-break-before: always;
    break-before: page;
    margin-top: 0;
    margin-bottom: 0 !important;
    padding-bottom: 0 !important;
    page-break-after: avoid !important;
    break-after: avoid !important;
    font-size: 10pt;
    -webkit-print-color-adjust: exact;
    print-color-adjust: exact;
  }
  .sop-leeswijzer > :last-child,
  .sop-leeswijzer > :last-child > :last-child {
    margin-bottom: 0 !important;
    padding-bottom: 0 !important;
    page-break-after: avoid !important;
    break-after: avoid !important;
  }
  .sop-lw-tabel,
  .sop-lw-kader,
  .sop-lw-kader-rood,
  .sop-lw-header {
    break-inside: avoid;
    page-break-inside: avoid;
  }
  .sop-lw-tabel {
    font-size: 9pt;
  }
}
</style>

<div class="sop-leeswijzer">
<div class="sop-lw-header">
<h2>Bijlage: Leeswijzer Chemische Risicobeoordeling — Blootstellingsklasse, COSHH-klasse, Risicokleur &amp; Risicomatrix</h2>
<p>Overzicht van de rekenregels en betekenis van alle scores in de SOP-applicatie en de LUMC-rekentool (Stoffenmanager Control Banding &amp; COSHH Essentials), inclusief het beleid voor CMR-stoffen.</p>
</div>

<div class="sop-lw-kader">
<h3>Kernprincipe van de risicobeoordeling</h3>
<ul>
<li><strong>Basisformule:</strong> <span class="sop-lw-code">Risico (kleur) = Blootstelling (Stoffenmanager klasse 1–4) × Gevaar (COSHH-klasse A–E)</span>.</li>
<li><strong>Blootstellingsscore:</strong> <span class="sop-lw-code">Score_EM = E_i × Hoeveelheid × Locatie × Ventilatie × Duur × Frequentie</span>.</li>
<li><strong>Intrinsieke emissie (<code>E_i</code>):</strong> Voor vloeistoffen: <span class="sop-lw-code">min(1,0 ; (dampdruk in hPa × concentratie% / 100) / 300)</span>. Voor vaste stoffen geldt de stoffigheidsfactor (bijv. 0,01 voor korrels).</li>
</ul>
</div>

<div class="sop-lw-sectie">
<h3>1. Blootstellingsklasse (Stoffenmanager — 4 klassen)</h3>
<p class="sop-lw-toelichting">De blootstellingsklasse drukt de kans op inhalatoire blootstelling tijdens de handeling uit op basis van de berekende <span class="sop-lw-code">Score_EM</span>:</p>
<table class="sop-lw-tabel">
<thead>
<tr>
<th style="width: 18%;">Blootstellingsklasse</th>
<th style="width: 26%;">Waarden-range (Score_EM)</th>
<th>Betekenis in de praktijk</th>
</tr>
</thead>
<tbody>
<tr>
<td><strong>Klasse 1</strong></td>
<td><span class="sop-lw-code">0 t/m 0,00002</span></td>
<td>Zeer lage kans op blootstelling. Typisch voor zeer kleine hoeveelheden, lage vluchtigheid/stoffigheid, korte duur, lage frequentie en/of goed werk in de zuurkast.</td>
</tr>
<tr>
<td><strong>Klasse 2</strong></td>
<td><span class="sop-lw-code">&gt; 0,00002 t/m 0,002</span></td>
<td>Lage tot matige kans op blootstelling. Komt voor bij grotere volumes, vaker of langer werken, of vluchtigere stoffen met beperktere bronafzuiging.</td>
</tr>
<tr>
<td><strong>Klasse 3</strong></td>
<td><span class="sop-lw-code">&gt; 0,002 t/m 0,2</span></td>
<td>Hoge kans op blootstelling. De combinatie van vluchtigheid/stoffigheid en werkomstandigheden (zoals werken op de labtafel of grotere volumes) geeft een substantiële blootstelling.</td>
</tr>
<tr>
<td><strong>Klasse 4</strong></td>
<td><span class="sop-lw-code">&gt; 0,2 (rekentool: 0,2 – 20)</span></td>
<td>Zeer hoge kans op blootstelling. Grote emissie zonder toereikende bronaanpak; directe aanscherping van technische en organisatorische maatregelen is noodzakelijk.</td>
</tr>
</tbody>
</table>
<p class="sop-lw-noot">Noot: De waarden-ranges (0–0,00002 t/m &gt; 0,2) komen exact overeen met de actuele LUMC Excel-rekentool en de SOP-app (de oudere PDF-handleiding toont nog niet-geschaalde voorbeeldgrenzen 0–0,001 t/m 10–1000).</p>
</div>

<div class="sop-lw-sectie">
<h3>2. COSHH-gevarenklasse (5 klassen — A t/m E)</h3>
<p class="sop-lw-toelichting">De COSHH-gevarenklasse wordt bepaald op basis van de H-zinnen uit Rubriek 2 van het SDS of SOFOS. De zwaarste H-zin bepaalt altijd de eindscore.</p>
<table class="sop-lw-tabel">
<thead>
<tr>
<th style="width: 9%;">COSHH</th>
<th style="width: 19%;">Gevaarniveau</th>
<th style="width: 36%;">Typische H-zinnen (app &amp; rekentool)</th>
<th>Betekenis in de praktijk</th>
</tr>
</thead>
<tbody>
<tr>
<td><strong>A</strong></td>
<td>Zeer laag</td>
<td>Geen gezondheids- of gevaars-H-zinnen (of leeg)</td>
<td>Geen relevante gezondheidsgevaren op het etiket; standaard goede laboratoriumpraktijk (GLP) volstaat.</td>
</tr>
<tr>
<td><strong>B</strong></td>
<td>Laag tot matig</td>
<td>Fysische gevaren (H200–H228, o.a. H225), milieugevaar (H400), schadelijk (H302, H312, H332), aspiratie (H304), slaperigheid (H336), huidallergie (H317)</td>
<td>Lichtere toxische of fysische risico's (zoals licht ontvlambare vloeistoffen).</td>
</tr>
<tr>
<td><strong>C</strong></td>
<td>Matig tot aanzienlijk</td>
<td>Huid-/oogirritatie (H315, H319, H320), luchtwegirritatie (H335), giftig (H311, H331), verdacht reprotoxisch (H361), borstvoeding (H362), orgaanschade (H370, H373)</td>
<td>Duidelijk irriterend, giftig of mogelijk schadelijk voor organen of de voortplanting.</td>
</tr>
<tr>
<td><strong>D</strong></td>
<td>Hoog (zorgwekkend)</td>
<td>Ernstige brandwonden/oogletsel (H314, H318), luchtwegallergeen (H334), verdacht mutageen/carcinogeen (H341, H351), bewezen reprotoxisch (H360), orgaanschade herhaald (H372)</td>
<td>Ernstige, vaak blijvende gezondheidsschade; strenge beheersing en bij CMR/ZZS vervangingsonderzoek vereist.</td>
</tr>
<tr>
<td><strong>E</strong></td>
<td>Zeer hoog (zeer zorgwekkend)</td>
<td>Bewezen mutageen (H340), bewezen kankerverwekkend (H350, H350i), dodelijk bij inademen (H330)</td>
<td>Hoogste gevarencategorie; maximale bescherming en wettelijke vervangings- en minimalisatieplicht.</td>
</tr>
</tbody>
</table>
</div>

<div class="sop-lw-sectie">
<h3>3. Risicokleuren &amp; STOP-strategie (3 risicoklassen)</h3>
<p class="sop-lw-toelichting">De combinatie van blootstellingsklasse, COSHH-gevarenklasse en CMR-status leidt tot één van de drie risicoklassen:</p>
<table class="sop-lw-tabel">
<thead>
<tr>
<th style="width: 19%;">Risicoklasse (kleur)</th>
<th style="width: 37%;">Wanneer in de app?</th>
<th>Vereiste actie (STOP-strategie)</th>
</tr>
</thead>
<tbody>
<tr>
<td><span class="sop-lw-badge sop-lw-groen">Laag (Groen)</span></td>
<td>Alleen bij Blootstellingsklasse 1 ÉN COSHH A of B (en géén CMR-stof).</td>
<td>Geen extra maatregelen nodig. De gekozen werkwijze en standaard labhygiëne zijn toereikend.</td>
</tr>
<tr>
<td><span class="sop-lw-badge sop-lw-oranje">Midden (Oranje)</span></td>
<td>Alle tussengevallen voor niet-CMR-stoffen: Klasse 1 met COSHH C of D, óf Klasse 2 met COSHH A t/m D.</td>
<td>Neem gerichte voorzorgsmaatregelen (STOP-strategie): werk waar mogelijk in de zuurkast, beperk hoeveelheid en blootstellingsduur, en gebruik passende PBM's.</td>
</tr>
<tr>
<td><span class="sop-lw-badge sop-lw-rood">Hoog (Rood)</span></td>
<td>Zodra het een CMR-stof betreft, ÓF COSHH = E, ÓF Blootstellingsklasse 3 of 4 (Score_EM &gt; 0,002).</td>
<td>Uitgebreide risicoanalyse en aanvullende maatregelen vereist (zo nodig in overleg met Veiligheid &amp; Milieu / HSE). Bij CMR-stoffen geldt de wettelijke vervangingsplicht (onderbouw waarom substitutie niet mogelijk is).</td>
</tr>
</tbody>
</table>
</div>

<div class="sop-lw-sectie">
<h3>4. Risicomatrix — Reguliere stoffen vs. CMR-stoffen</h3>

<h4>4.1 Risicomatrix voor reguliere (niet-CMR) stoffen</h4>
<table class="sop-lw-tabel sop-lw-matrix">
<thead>
<tr>
<th style="width: 16%;">Blootstellingsklasse</th>
<th style="width: 19%;">Score_EM range</th>
<th>COSHH A</th>
<th>COSHH B</th>
<th>COSHH C</th>
<th>COSHH D</th>
<th>COSHH E</th>
</tr>
</thead>
<tbody>
<tr>
<td><strong>Klasse 1</strong></td>
<td><span class="sop-lw-code">0 – 0,00002</span></td>
<td class="sop-lw-groen">Groen</td>
<td class="sop-lw-groen">Groen</td>
<td class="sop-lw-oranje">Oranje</td>
<td class="sop-lw-oranje">Oranje</td>
<td class="sop-lw-rood">Rood</td>
</tr>
<tr>
<td><strong>Klasse 2</strong></td>
<td><span class="sop-lw-code">&gt; 0,00002 – 0,002</span></td>
<td class="sop-lw-oranje">Oranje</td>
<td class="sop-lw-oranje">Oranje</td>
<td class="sop-lw-oranje">Oranje</td>
<td class="sop-lw-oranje">Oranje</td>
<td class="sop-lw-rood">Rood</td>
</tr>
<tr>
<td><strong>Klasse 3</strong></td>
<td><span class="sop-lw-code">&gt; 0,002 – 0,2</span></td>
<td class="sop-lw-rood">Rood</td>
<td class="sop-lw-rood">Rood</td>
<td class="sop-lw-rood">Rood</td>
<td class="sop-lw-rood">Rood</td>
<td class="sop-lw-rood">Rood</td>
</tr>
<tr>
<td><strong>Klasse 4</strong></td>
<td><span class="sop-lw-code">&gt; 0,2</span></td>
<td class="sop-lw-rood">Rood</td>
<td class="sop-lw-rood">Rood</td>
<td class="sop-lw-rood">Rood</td>
<td class="sop-lw-rood">Rood</td>
<td class="sop-lw-rood">Rood</td>
</tr>
</tbody>
</table>

<h4>4.2 CMR-stoffen (Excel-rekentool vs. SOP-applicatie)</h4>
<div class="sop-lw-kader-rood">
<h4>Aandachtspunt: verschil tussen Excel-rekentool en SOP-applicatie bij CMR-stoffen</h4>
<ol>
<li><strong>LUMC Excel-rekentool:</strong> Er bestaat geen aparte CMR-matrix; de indeling volgt uitsluitend de COSHH-letter van de H-zinnen (H340/H350/H350i → E Rood; H360/H341/H351 → D; H361/H362 → C; een SZW-stof zoals ethanol met alleen H225 → B).</li>
<li><strong>SOP-applicatie (strengere CMR-regel):</strong> Zodra een stof als CMR wordt herkend (via SOFOS-vinkje, CMR H-zinnen H340/H350/H350i/H360/H341/H351/H361 óf de SZW-CMR-lijst) wordt elk vakje automatisch op <strong>Hoog (Rood)</strong> gezet, met de verplichte melding voor de wettelijke vervangingsverplichting (Arbobesluit).</li>
</ol>
</div>

<table class="sop-lw-tabel sop-lw-matrix">
<thead>
<tr>
<th style="width: 16%;">Blootstellingsklasse</th>
<th style="width: 19%;">Score_EM range</th>
<th>COSHH A</th>
<th>COSHH B*</th>
<th>COSHH C*</th>
<th>COSHH D*</th>
<th>COSHH E</th>
</tr>
</thead>
<tbody>
<tr>
<td><strong>Klasse 1</strong></td>
<td><span class="sop-lw-code">0 – 0,00002</span></td>
<td class="sop-lw-rood">Rood (CMR)</td>
<td class="sop-lw-rood">Rood (CMR)</td>
<td class="sop-lw-rood">Rood (CMR)</td>
<td class="sop-lw-rood">Rood (CMR)</td>
<td class="sop-lw-rood">Rood (CMR)</td>
</tr>
<tr>
<td><strong>Klasse 2</strong></td>
<td><span class="sop-lw-code">&gt; 0,00002 – 0,002</span></td>
<td class="sop-lw-rood">Rood (CMR)</td>
<td class="sop-lw-rood">Rood (CMR)</td>
<td class="sop-lw-rood">Rood (CMR)</td>
<td class="sop-lw-rood">Rood (CMR)</td>
<td class="sop-lw-rood">Rood (CMR)</td>
</tr>
<tr>
<td><strong>Klasse 3</strong></td>
<td><span class="sop-lw-code">&gt; 0,002 – 0,2</span></td>
<td class="sop-lw-rood">Rood (CMR)</td>
<td class="sop-lw-rood">Rood (CMR)</td>
<td class="sop-lw-rood">Rood (CMR)</td>
<td class="sop-lw-rood">Rood (CMR)</td>
<td class="sop-lw-rood">Rood (CMR)</td>
</tr>
<tr>
<td><strong>Klasse 4</strong></td>
<td><span class="sop-lw-code">&gt; 0,2</span></td>
<td class="sop-lw-rood">Rood (CMR)</td>
<td class="sop-lw-rood">Rood (CMR)</td>
<td class="sop-lw-rood">Rood (CMR)</td>
<td class="sop-lw-rood">Rood (CMR)</td>
<td class="sop-lw-rood">Rood (CMR)</td>
</tr>
</tbody>
</table>
<p class="sop-lw-noot">* Voorbeelden van CMR-stoffen met COSHH-klasse lager dan E die in de SOP-applicatie toch altijd <strong>Rood (CMR)</strong> krijgen: ethanol (H225 → COSHH B, maar CMR via SZW-lijst), stoffen met H361 (COSHH C) en stoffen met H360 (COSHH D).</p>
</div>
</div>"""
