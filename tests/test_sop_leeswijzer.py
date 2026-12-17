from html.parser import HTMLParser
from pathlib import Path
import unittest

from modules.ui.sop_leeswijzer import maak_leeswijzer_html


class _TagBalansParser(HTMLParser):
    VOID_TAGS = {"br", "hr", "img", "input", "meta", "link"}

    def __init__(self):
        super().__init__()
        self.stack: list[str] = []
        self.fouten: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag not in self.VOID_TAGS:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.VOID_TAGS:
            return
        if not self.stack or self.stack[-1] != tag:
            self.fouten.append(f"Onverwachte sluit-tag </{tag}> (stack={self.stack})")
        else:
            self.stack.pop()


class TestSopLeeswijzer(unittest.TestCase):
    def test_geldig_gebalanceerd_html(self):
        html = maak_leeswijzer_html()
        self.assertIsInstance(html, str)
        self.assertIn('<div class="sop-leeswijzer">', html)

        parser = _TagBalansParser()
        parser.feed(html)
        parser.close()
        self.assertEqual(parser.fouten, [])
        self.assertEqual(parser.stack, [])

    def test_bevat_alle_vier_secties_en_kernprincipe(self):
        html = maak_leeswijzer_html()

        verwachte_fragmenten = [
            "Bijlage: Leeswijzer Chemische Risicobeoordeling",
            "Kernprincipe van de risicobeoordeling",
            "Risico (kleur) = Blootstelling (Stoffenmanager klasse 1–4) × Gevaar (COSHH-klasse A–E)",
            "Score_EM = E_i × Hoeveelheid × Locatie × Ventilatie × Duur × Frequentie",
            "1. Blootstellingsklasse (Stoffenmanager — 4 klassen)",
            "2. COSHH-gevarenklasse (5 klassen — A t/m E)",
            "3. Risicokleuren &amp; STOP-strategie (3 risicoklassen)",
            "4. Risicomatrix — Reguliere stoffen vs. CMR-stoffen",
            "4.1 Risicomatrix voor reguliere (niet-CMR) stoffen",
            "4.2 CMR-stoffen (Excel-rekentool vs. SOP-applicatie)",
        ]
        for fragment in verwachte_fragmenten:
            self.assertIn(fragment, html)

    def test_bevat_exacte_score_ranges_en_coshh_klassen(self):
        html = maak_leeswijzer_html()

        for range_tekst in (
            "0 t/m 0,00002",
            "&gt; 0,00002 t/m 0,002",
            "&gt; 0,002 t/m 0,2",
            "&gt; 0,2",
        ):
            self.assertIn(range_tekst, html)

        for coshh_kolom in ("COSHH A", "COSHH B", "COSHH C", "COSHH D", "COSHH E"):
            self.assertIn(coshh_kolom, html)

        for coshh_cel in ("<strong>A</strong>", "<strong>B</strong>", "<strong>C</strong>", "<strong>D</strong>", "<strong>E</strong>"):
            self.assertIn(coshh_cel, html)

    def test_bevat_reguliere_en_cmr_matrix_en_print_css(self):
        html = maak_leeswijzer_html()

        # Reguliere matrix + badges
        self.assertIn("Laag (Groen)", html)
        self.assertIn("Midden (Oranje)", html)
        self.assertIn("Hoog (Rood)", html)
        self.assertIn("#E6F4EA", html)
        self.assertIn("#FEF3C7", html)
        self.assertIn("#FEE2E2", html)

        # Effectieve CMR-matrix: 4 blootstellingsklassen × 5 COSHH-klassen = 20 rode cellen
        self.assertEqual(html.count('<td class="sop-lw-rood">Rood (CMR)</td>'), 20)
        self.assertIn("COSHH B*", html)
        self.assertIn("COSHH C*", html)
        self.assertIn("COSHH D*", html)
        self.assertIn("ethanol", html)
        self.assertIn("H225", html)
        self.assertIn("H361", html)
        self.assertIn("H360", html)

        # Print-CSS voor kleurbehoud, nette pagina-overgangen en geen lege laatste pagina
        self.assertIn("print-color-adjust: exact", html)
        self.assertIn("-webkit-print-color-adjust: exact", html)
        self.assertIn("page-break-before: always", html)
        self.assertIn("break-before: page", html)
        self.assertIn("break-inside: avoid", html)
        self.assertIn("padding-bottom: 0 !important", html)
        self.assertIn("margin-bottom: 0 !important", html)
        self.assertIn("break-after: avoid !important", html)
        self.assertIn("page-break-after: avoid !important", html)
        self.assertNotIn("page-break-after: always", html)
        self.assertNotIn("break-after: page", html)

    def test_tab_sop_heeft_optioneel_vinkje_en_print_verbergregel(self):
        tab_sop_pad = Path(__file__).resolve().parent.parent / "modules" / "ui" / "tab_sop.py"
        bron = tab_sop_pad.read_text(encoding="utf-8")

        self.assertIn('key="sop_toon_leeswijzer"', bron)
        self.assertIn("value=False", bron)
        self.assertIn(
            "Voeg leeswijzer risicobeoordeling toe aan SOP / Include risk assessment guide in SOP",
            bron,
        )
        self.assertIn('[data-testid="stCheckbox"]', bron)
        self.assertIn('[data-testid="stMainBlockContainer"]', bron)
        self.assertIn('[data-testid="stStatusWidget"]', bron)
        self.assertIn('[data-testid="stBottom"]', bron)
        self.assertIn("padding-bottom: 0 !important", bron)
        self.assertIn("min-height: 0 !important", bron)
        self.assertIn("sop-niet-printen", bron)
        self.assertNotIn("page-break-after: always", bron)
        self.assertIn("maak_leeswijzer_html()", bron)


if __name__ == "__main__":
    unittest.main()
