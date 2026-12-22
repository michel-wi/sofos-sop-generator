import unittest
from types import SimpleNamespace

import pandas as pd

from modules.msds_bibliotheek import (
    formatteer_synoniemen,
    parse_synoniemen,
    werk_msds_componenten_bij,
)
from modules.msds_reader import (
    SdsAnalyseResultaat,
    SdsComponent,
    _normaliseer_resultaat,
    koppel_component_aan_database,
    schoon_componentnaam_op,
)
from modules.nlp import vind_stoffen_in_tekst
from modules.ui.tab_sop import annoteer_werkprotocol


class TestErpVoorvoegselOpschoning(unittest.TestCase):
    def test_stript_erp_voorvoegsels_maar_behoudt_chemische_locanten(self):
        self.assertEqual(schoon_componentnaam_op("RM,2-BUTOXYETHANOL"), "2-BUTOXYETHANOL")
        self.assertEqual(schoon_componentnaam_op("RM-EDTA"), "EDTA")
        self.assertEqual(schoon_componentnaam_op("RM: ethanol"), "ethanol")
        self.assertEqual(schoon_componentnaam_op("RM ethanol"), "ethanol")
        self.assertEqual(schoon_componentnaam_op("RAW MATERIAL, EDTA"), "EDTA")
        self.assertEqual(schoon_componentnaam_op("RAW MATERIAL: 2-butoxyethanol"), "2-butoxyethanol")
        self.assertEqual(schoon_componentnaam_op("RAW MATERIAL - chloroform"), "chloroform")

        # Echte chemische locanten en prefixen mogen NOOIT worden aangeraakt
        for ongewijzigd in (
            "1,3-propaandiol",
            "1,2-dichloorethaan",
            "2,4-dinitrofenol",
            "N,N-dimethylformamide",
            "(R)-limoneen",
            "(S)-carvon",
            "O-xyleen",
            "p-tolueensulfonzuur",
            "m-cresol",
            "D-glucose",
            "L-alanine",
            "cis-2-buteen",
            "trans-stilbeen",
        ):
            self.assertEqual(schoon_componentnaam_op(ongewijzigd), ongewijzigd)

    def test_normaliseer_resultaat_en_database_fallback_met_rm_prefix(self):
        ruw = SdsAnalyseResultaat(
            productnaam="Test Buffer",
            type_product="mengsel",
            componenten=[
                SdsComponent(naam="RM,2-BUTOXYETHANOL", cas_nummer=None, concentratie_pct=5.0),
            ],
        )
        genorm = _normaliseer_resultaat(ruw)
        self.assertEqual(genorm.componenten[0].naam, "2-BUTOXYETHANOL")
        self.assertEqual(genorm.componenten[0].sds_originele_naam, "RM,2-BUTOXYETHANOL")

        df = pd.DataFrame(
            [
                {
                    "SORTEERNAAM NL": "2-butoxyethanol",
                    "SORTEERNAAM EN": "2-butoxyethanol",
                    "CAS-NUMMER": "111-76-2",
                    "H-ZINNEN (TEKST)": "H302, H315, H319, H331",
                    "CMR": "Uitgevinkt",
                    "IS MENGSEL": "Uitgevinkt",
                }
            ]
        )
        # Ook als een oud record nog 'RM,2-BUTOXYETHANOL' zonder CAS bevat, matcht de fallback op SOFOS
        match = koppel_component_aan_database(None, "RM,2-BUTOXYETHANOL", df)
        self.assertIsNotNone(match)
        self.assertEqual(match["sorteernaam"], "2-butoxyethanol")


class TestPuntkommaSynoniemenEnAchterwaartseCompatibiliteit(unittest.TestCase):
    def test_puntkomma_en_regeleinde_houden_kommas_in_chemische_namen_heel(self):
        self.assertEqual(
            parse_synoniemen("1,3-propaandiol; N,N-dimethylformamide; RM,2-BUTOXYETHANOL"),
            ["1,3-propaandiol", "N,N-dimethylformamide", "RM,2-BUTOXYETHANOL"],
        )
        self.assertEqual(
            parse_synoniemen("1,3-propaandiol\nN,N-dimethylformamide\n1,3-Propaandiol"),
            ["1,3-propaandiol", "N,N-dimethylformamide"],
        )
        self.assertEqual(
            formatteer_synoniemen(["1,3-propaandiol", "N,N-dimethylformamide", "1,3-propaandiol"]),
            "1,3-propaandiol; N,N-dimethylformamide",
        )

    def test_achterwaartse_compatibiliteit_zonder_puntkomma(self):
        # Oude Supabase-notatie met komma + spatie blijft gesplitst werken
        self.assertEqual(parse_synoniemen("SEVAG, PCI"), ["SEVAG", "PCI"])
        self.assertEqual(parse_synoniemen("WB1, Second Wash Buffer"), ["WB1", "Second Wash Buffer"])
        # Enkele chemische naam met komma zonder spatie blijft één geheel
        self.assertEqual(parse_synoniemen("1,3-propaandiol"), ["1,3-propaandiol"])
        self.assertEqual(parse_synoniemen("N,N-dimethylformamide"), ["N,N-dimethylformamide"])
        self.assertEqual(parse_synoniemen("RM,2-BUTOXYETHANOL"), ["RM,2-BUTOXYETHANOL"])

    def test_gemengde_puntkomma_en_komma_synoniemen_in_parser_en_scanner(self):
        # 1) Gemengd met ; en , -> SEVAG wordt los herkend in parser én vind_stoffen_in_tekst
        gemengd_sevag = "Phenol/Chloroform/Isoamyl alcohol; fenol/chloroform/isoamylalcohol, SEVAG"
        self.assertEqual(
            parse_synoniemen(gemengd_sevag),
            [
                "Phenol/Chloroform/Isoamyl alcohol",
                "fenol/chloroform/isoamylalcohol",
                "SEVAG",
            ],
        )

        bib = {
            "mengsels": {
                "mengsel:pci": {
                    "sleutel": "mengsel:pci",
                    "productnaam": "ROTI®-Phenol/Chloroform/Isoamyl alcohol",
                    "synoniemen": gemengd_sevag,
                    "componenten_json": [],
                },
                "mengsel:wb2-barcoding": {
                    "sleutel": "mengsel:wb2-barcoding",
                    "productnaam": "Second Wash Buffer barcoding",
                    "synoniemen": "Second Wash Buffer barcoding; WB2 barcoding, testnaam; 1,3-propaandiol",
                    "componenten_json": [],
                },
            },
            "zuivere_stoffen": {},
            "zuivere_synoniemen": [],
        }
        df_leeg = pd.DataFrame(columns=["SORTEERNAAM NL", "SORTEERNAAM EN", "CAS-NUMMER", "H-ZINNEN (TEKST)", "CMR"])

        _stoffen, herkende_sevag = vind_stoffen_in_tekst(
            "SEVAG",
            df_leeg,
            msds_bibliotheek=bib,
            return_mengsels=True,
        )
        self.assertEqual(len(herkende_sevag), 1)
        self.assertEqual(herkende_sevag[0]["productnaam"], "ROTI®-Phenol/Chloroform/Isoamyl alcohol")

        # 2) Alle 4 los uit gemengde string incl. chemische naam met komma zonder spatie
        self.assertEqual(
            parse_synoniemen("Second Wash Buffer barcoding; WB2 barcoding, testnaam; 1,3-propaandiol"),
            ["Second Wash Buffer barcoding", "WB2 barcoding", "testnaam", "1,3-propaandiol"],
        )
        for zoekterm in ("WB2 barcoding", "testnaam", "1,3-propaandiol"):
            _s, herkende = vind_stoffen_in_tekst(
                f"Gebruik {zoekterm} in stap 3.",
                df_leeg,
                msds_bibliotheek=bib,
                return_mengsels=True,
            )
            self.assertEqual(len(herkende), 1, msg=f"Verwachtte herkenning voor {zoekterm}")
            self.assertEqual(herkende[0]["productnaam"], "Second Wash Buffer barcoding")
            self.assertEqual(herkende[0]["gematchte_tekst"], zoekterm)
            self.assertEqual(herkende[0]["zoekterm"], zoekterm)
            self.assertNotEqual(herkende[0]["gematchte_tekst"], "3-propaandiol")

    def test_komma_synoniem_herkend_in_nlp_en_gemarkeerd_in_tab3_sop(self):
        bib = {
            "mengsels": {
                "mengsel:speciaal-oplosmiddel": {
                    "sleutel": "mengsel:speciaal-oplosmiddel",
                    "productnaam": "Speciaal oplosmiddel",
                    "synoniemen": "1,3-propaandiol; N,N-dimethylformamide",
                    "componenten_json": [],
                }
            },
            "zuivere_stoffen": {},
            "zuivere_synoniemen": [],
        }
        df_leeg = pd.DataFrame(columns=["SORTEERNAAM NL", "SORTEERNAAM EN", "CAS-NUMMER", "H-ZINNEN (TEKST)", "CMR"])
        protocol = "Voeg 10 ml 1,3-propaandiol toe aan het monster."

        _stoffen, herkende_mengsels = vind_stoffen_in_tekst(
            protocol,
            df_leeg,
            msds_bibliotheek=bib,
            return_mengsels=True,
        )
        self.assertEqual(len(herkende_mengsels), 1)
        self.assertEqual(herkende_mengsels[0]["productnaam"], "Speciaal oplosmiddel")

        geannoteerd = annoteer_werkprotocol(
            protocol,
            ["Speciaal oplosmiddel"],
            {"Speciaal oplosmiddel": {"display_naam": "Speciaal oplosmiddel", "cas": "Onbekend"}},
            msds_bibliotheek=bib,
        )
        self.assertIn("**🧪 1,3-propaandiol (Speciaal oplosmiddel)**", geannoteerd)


class TestWerkMsdsComponentenBij(unittest.TestCase):
    def test_werkt_alleen_componenten_json_bij_zonder_andere_velden_te_overschrijven(self):
        opgeslagen_rij = {
            "sleutel": "mengsel:test-kit",
            "pdf_pad": "mengsel_test-kit.pdf",
            "synoniemen": "Kit A; 1,3-propaandiol",
            "dampspanning_hpa": 23.0,
            "vlampunt_c": 18.0,
            "componenten_json": [
                {"naam": "RM,2-BUTOXYETHANOL", "cas_nummer": None, "concentratie_pct": 5.0, "h_zinnen": ["H319"]}
            ],
        }
        update_payloads = []

        class _FakeQuery:
            def update(self, payload):
                update_payloads.append(payload)
                opgeslagen_rij.update(payload)
                return self

            def eq(self, _col, _val):
                return self

            def execute(self):
                return SimpleNamespace(data=[opgeslagen_rij])

        class _FakeSupabase:
            def table(self, _name):
                return _FakeQuery()

        nieuw = werk_msds_componenten_bij(
            _FakeSupabase(),
            "mengsel:test-kit",
            [
                {
                    "naam": "2-butoxyethanol",
                    "cas_nummer": "111-76-2",
                    "concentratie_pct": 5.0,
                    "h_zinnen": ["H319"],
                    "sds_originele_naam": "RM,2-BUTOXYETHANOL",
                }
            ],
        )

        self.assertEqual(len(update_payloads), 1)
        self.assertEqual(set(update_payloads[0].keys()), {"componenten_json", "bijgewerkt_op"})
        self.assertEqual(nieuw[0]["cas_nummer"], "111-76-2")
        self.assertEqual(nieuw[0]["sds_originele_naam"], "RM,2-BUTOXYETHANOL")
        # Overige velden volledig intact
        self.assertEqual(opgeslagen_rij["pdf_pad"], "mengsel_test-kit.pdf")
        self.assertEqual(opgeslagen_rij["synoniemen"], "Kit A; 1,3-propaandiol")
        self.assertEqual(opgeslagen_rij["dampspanning_hpa"], 23.0)
        self.assertEqual(opgeslagen_rij["vlampunt_c"], 18.0)


if __name__ == "__main__":
    unittest.main()
