import unittest

from modules.ui.tab_invoer import (
    STANDAARD_SUBSTITUTIE_CMR,
    STANDAARD_SUBSTITUTIE_NIET_CMR,
    bepaal_standaard_substitutie,
    werk_substitutie_bij_na_sds,
)
from modules.ui.tab_sop import (
    annoteer_werkprotocol,
    formatteer_extra_opmerkingen,
    formatteer_handeling,
    formatteer_stop_strategie,
)


class TestStandaardSubstitutie(unittest.TestCase):
    def test_cmr_stof_geeft_cmr_standaardtekst(self):
        self.assertEqual(
            bepaal_standaard_substitutie(True),
            "Essentieel voor onderzoek, alternatief niet mogelijk / Essential for research, alternative not possible.",
        )

    def test_niet_cmr_stof_geeft_nvt_na(self):
        self.assertEqual(bepaal_standaard_substitutie(False), "NVT / NA")

    def test_sds_upload_cmr_vervangt_nvt_en_leeg(self):
        self.assertEqual(
            werk_substitutie_bij_na_sds(STANDAARD_SUBSTITUTIE_NIET_CMR, True),
            STANDAARD_SUBSTITUTIE_CMR,
        )
        self.assertEqual(werk_substitutie_bij_na_sds("", True), STANDAARD_SUBSTITUTIE_CMR)
        self.assertEqual(werk_substitutie_bij_na_sds("   ", True), STANDAARD_SUBSTITUTIE_CMR)
        self.assertEqual(werk_substitutie_bij_na_sds(None, True), STANDAARD_SUBSTITUTIE_CMR)

    def test_sds_upload_cmr_overschrijft_handmatige_motivatie_niet(self):
        eigen_tekst = "Alternatief getest in pilot, onvoldoende zuiverheid."
        self.assertEqual(werk_substitutie_bij_na_sds(eigen_tekst, True), eigen_tekst)

    def test_sds_upload_niet_cmr_behoudt_huidige_waarde(self):
        self.assertEqual(
            werk_substitutie_bij_na_sds(STANDAARD_SUBSTITUTIE_NIET_CMR, False),
            STANDAARD_SUBSTITUTIE_NIET_CMR,
        )


class TestStopStrategieOpmaak(unittest.TestCase):
    def test_vier_aparte_regels_onder_kopje(self):
        tekst = formatteer_stop_strategie(
            sub="NVT / NA",
            tech="Werken in zuurkast / Work in fume hood.",
            org="Beperkte tijd / Limited time.",
            pbm="Labjas, bril, handschoenen / Lab coat, goggles, gloves.",
        )
        regels = tekst.splitlines()
        self.assertEqual(len(regels), 5)
        self.assertEqual(regels[0], "**STOP-strategie / strategy:**")
        self.assertEqual(regels[1], "- **Substitutie / Substitution:** *NVT / NA*")
        self.assertEqual(regels[2], "- **Technisch / Technical:** *Werken in zuurkast / Work in fume hood.*")
        self.assertEqual(regels[3], "- **Organisatorisch / Organizational:** *Beperkte tijd / Limited time.*")
        self.assertEqual(
            regels[4],
            "- **PBM / PPE:** *Labjas, bril, handschoenen / Lab coat, goggles, gloves.*",
        )
        self.assertNotIn(" | ", tekst)


class TestHandelingOpmaak(unittest.TestCase):
    def test_alle_vier_handelingsvelden_op_eigen_bulletregel_zonder_tuple_haakjes(self):
        tekst = formatteer_handeling(
            ("2. Very small quantities (1 g or ml), pipetting, weighing / Zeer klein, pipetteren, wegen", 0.03),
            ("1. Work in a fume hood / Werk in een zuurkast", 0.03),
            ("a. 1 to 30 minutes at a time / 1 tot 30 minuten per keer", 0.06),
            ("d. Once a week / Een keer per week", 0.2),
        )
        regels = tekst.splitlines()
        self.assertEqual(len(regels), 5)
        self.assertEqual(regels[0], "**Handeling / Handling:**")
        self.assertEqual(
            regels[1],
            "- **Hoeveelheid / Quantity:** *2. Very small quantities (1 g or ml), pipetting, weighing / Zeer klein, pipetteren, wegen*",
        )
        self.assertEqual(
            regels[2],
            "- **Ventilatie / Ventilation:** *1. Work in a fume hood / Werk in een zuurkast*",
        )
        self.assertEqual(
            regels[3],
            "- **Tijdsduur / Duration:** *a. 1 to 30 minutes at a time / 1 tot 30 minuten per keer*",
        )
        self.assertEqual(
            regels[4],
            "- **Frequentie / Frequency:** *d. Once a week / Een keer per week*",
        )
        self.assertNotIn("0.06", tekst)
        self.assertNotIn("('", tekst)

    def test_negeert_lege_waarden(self):
        tekst = formatteer_handeling("2. Very small quantities", "", None, ("d. Once a week", 0.2))
        regels = tekst.splitlines()
        self.assertEqual(len(regels), 3)
        self.assertEqual(regels[0], "**Handeling / Handling:**")
        self.assertEqual(regels[1], "- **Hoeveelheid / Quantity:** *2. Very small quantities*")
        self.assertEqual(regels[2], "- **Frequentie / Frequency:** *d. Once a week*")


class TestAnnoteerWerkprotocol(unittest.TestCase):
    def test_sevag_met_uitgesplitste_componenten_zonder_geneste_markering(self):
        protocol = "Stap 19: Voeg 500 ul SEVAG toe. Spoel daarna met fenol."
        gekozen = ["TRICHLOORMETHAAN", "fenol", "3-methylbutaan-1-ol"]
        beoordelingen = {
            "TRICHLOORMETHAAN": {"display_naam": "TRICHLOORMETHAAN", "cas": "67-66-3"},
            "fenol": {"display_naam": "fenol", "cas": "108-95-2"},
            "3-methylbutaan-1-ol": {"display_naam": "3-methylbutaan-1-ol", "cas": "123-51-3"},
        }
        sessie_syns = {
            "mengsel:phenol-chloroform-isoamyl-alcohol|carl-roth": {
                "modus": "uitgesplitst",
                "productnaam": "ROTI®-Phenol/Chloroform/Isoamyl alcohol",
                "synoniemen": [
                    "ROTI®-Phenol/Chloroform/Isoamyl alcohol",
                    "Phenol/Chloroform/Isoamyl alcohol",
                    "SEVAG",
                ],
                "doel_stoffen": ["TRICHLOORMETHAAN", "fenol", "3-methylbutaan-1-ol"],
            }
        }

        resultaat = annoteer_werkprotocol(
            protocol,
            gekozen,
            beoordelingen,
            protocol_sds_synoniemen=sessie_syns,
        )
        self.assertIn(
            "**🧪 SEVAG (TRICHLOORMETHAAN, fenol, 3-methylbutaan-1-ol)**",
            resultaat,
        )
        self.assertIn("Spoel daarna met **🧪 fenol**.", resultaat)
        self.assertEqual(resultaat.count("🧪"), 2)

    def test_sevag_als_geheel_opgenomen_mengsel_en_merkvrije_variant(self):
        protocol = (
            "Voeg SEVAG toe en daarna Phenol:Chloroform:Isoamyl alcohol of "
            "ROTI®-Phenol/Chloroform/Isoamyl alcohol."
        )
        gekozen = ["ROTI®-Phenol/Chloroform/Isoamyl alcohol"]
        beoordelingen = {
            "ROTI®-Phenol/Chloroform/Isoamyl alcohol": {
                "display_naam": "ROTI®-Phenol/Chloroform/Isoamyl alcohol",
                "cas": "Onbekend",
            }
        }
        sessie_syns = {
            "mengsel:phenol-chloroform-isoamyl-alcohol|carl-roth": {
                "modus": "geheel",
                "productnaam": "ROTI®-Phenol/Chloroform/Isoamyl alcohol",
                "synoniemen": [
                    "ROTI®-Phenol/Chloroform/Isoamyl alcohol",
                    "Phenol/Chloroform/Isoamyl alcohol",
                    "SEVAG",
                ],
                "doel_stoffen": ["ROTI®-Phenol/Chloroform/Isoamyl alcohol"],
            }
        }

        resultaat = annoteer_werkprotocol(
            protocol,
            gekozen,
            beoordelingen,
            protocol_sds_synoniemen=sessie_syns,
        )
        self.assertIn("**🧪 SEVAG (ROTI®-Phenol/Chloroform/Isoamyl alcohol)**", resultaat)
        self.assertIn(
            "**🧪 Phenol:Chloroform:Isoamyl alcohol (ROTI®-Phenol/Chloroform/Isoamyl alcohol)**",
            resultaat,
        )
        self.assertIn("of **🧪 ROTI®-Phenol/Chloroform/Isoamyl alcohol**.", resultaat)
        self.assertNotIn("((", resultaat)

    def test_etoh_via_zuivere_stof_sds_bibliotheek_fallback(self):
        protocol = "Was de pellet met 70% EtOH en daarna met Et."
        gekozen = ["ethanol"]
        beoordelingen = {
            "ethanol": {"display_naam": "ethanol", "cas": "64-17-5"},
        }
        bibliotheek = {
            "zuivere_stoffen": {
                "64-17-5": {
                    "cas_nummer": "64-17-5",
                    "productnaam": "Ethanol",
                    "synoniemen": "EtOH, Et",
                }
            },
            "mengsels": {},
        }

        resultaat = annoteer_werkprotocol(
            protocol,
            gekozen,
            beoordelingen,
            msds_bibliotheek=bibliotheek,
        )
        self.assertEqual(resultaat, "Was de pellet met 70% **🧪 EtOH (ethanol)** en daarna met Et.")

    def test_exacte_namen_en_handmatige_synoniemen_ongewijzigd(self):
        protocol = "Gebruik ISOPROPANOL, ethanol en micheltest_3 in de zuurkast."
        gekozen = ["ISOPROPANOL", "ethanol", "micheltest_3"]
        beoordelingen = {
            "ISOPROPANOL": {"display_naam": "ISOPROPANOL", "cas": "67-63-0"},
            "ethanol": {"display_naam": "ethanol", "cas": "64-17-5"},
            "micheltest_3": {"display_naam": "micheltest_3 (originele naam)", "cas": "108-95-2"},
        }

        resultaat = annoteer_werkprotocol(protocol, gekozen, beoordelingen)
        self.assertEqual(
            resultaat,
            "Gebruik **🧪 ISOPROPANOL**, **🧪 ethanol** en **🧪 micheltest_3 (originele naam)** in de zuurkast.",
        )

    def test_uitgesplitst_mengsel_toont_alleen_actieve_componenten_en_bib_fallback(self):
        protocol = "Stap 19: Extraheer met SEVAG."
        gekozen = ["TRICHLOORMETHAAN", "fenol"]
        beoordelingen = {
            "TRICHLOORMETHAAN": {"display_naam": "TRICHLOORMETHAAN", "cas": "67-66-3"},
            "fenol": {"display_naam": "fenol", "cas": "108-95-2"},
        }
        bibliotheek = {
            "zuivere_stoffen": {},
            "mengsels": {
                "mengsel:phenol-chloroform-isoamyl-alcohol|carl-roth": {
                    "sleutel": "mengsel:phenol-chloroform-isoamyl-alcohol|carl-roth",
                    "productnaam": "ROTI®-Phenol/Chloroform/Isoamyl alcohol",
                    "synoniemen": "SEVAG",
                    "componenten_json": [
                        {"naam": "Chloroform", "cas_nummer": "67-66-3"},
                        {"naam": "Phenol", "cas_nummer": "108-95-2"},
                        {"naam": "Isoamyl alcohol", "cas_nummer": "123-51-3"},
                    ],
                }
            },
        }

        resultaat = annoteer_werkprotocol(
            protocol,
            gekozen,
            beoordelingen,
            msds_bibliotheek=bibliotheek,
        )
        self.assertEqual(resultaat, "Stap 19: Extraheer met **🧪 SEVAG (TRICHLOORMETHAAN, fenol)**.")

    def test_handmatige_stof_melding_bevat_geen_lumc_emailadres(self):
        from pathlib import Path

        tab_sop_bron = (
            Path(__file__).resolve().parent.parent / "modules" / "ui" / "tab_sop.py"
        ).read_text(encoding="utf-8")
        self.assertIn(
            "ℹ️ **Advies / Notice:** Deze stof is handmatig toegevoegd. "
            "Raadpleeg altijd het Veiligheidsinformatieblad (SDS) van de leverancier.",
            tab_sop_bron,
        )
        self.assertNotIn("lumc.nl", tab_sop_bron.lower())
        self.assertNotIn("afdeling veiligheid en milieu", tab_sop_bron.lower())
        self.assertNotIn("centrale databank", tab_sop_bron.lower())


class TestExtraOpmerkingenSop(unittest.TestCase):
    def test_lege_of_spaties_geeft_geen_extra_opmerkingen(self):
        for waarde in (None, "", "   ", "\n\t  \n"):
            resultaat = formatteer_extra_opmerkingen(waarde)
            self.assertEqual(resultaat, "")
            self.assertNotIn("Extra opmerkingen / Extra remarks", resultaat)

    def test_ingevulde_en_meerregelige_opmerkingen_veilig_geformatteerd(self):
        tekst = "Bewaren in plofkast (< 25 °C)\nVerwarmen tot 65 °C bij *kristalvorming* <script>alert(1)</script>"
        resultaat = formatteer_extra_opmerkingen(tekst)

        self.assertIn("<strong>Extra opmerkingen / Extra remarks:</strong>", resultaat)
        self.assertIn("Bewaren in plofkast (&lt; 25 °C)<br>Verwarmen tot 65 °C bij *kristalvorming*", resultaat)
        self.assertNotIn("<script>", resultaat)
        self.assertIn("break-inside: avoid", resultaat)

    def test_positie_tussen_pbm_en_afval_in_tab2_en_tab3(self):
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        tab_invoer_bron = (root / "modules" / "ui" / "tab_invoer.py").read_text(encoding="utf-8")
        tab_sop_bron = (root / "modules" / "ui" / "tab_sop.py").read_text(encoding="utf-8")

        # Tab 2: Extra opmerkingen tussen PBM / PPE en Afvalcategorie
        idx_pbm = tab_invoer_bron.index('"PBM / PPE:"')
        idx_extra_invoer = tab_invoer_bron.index('"Extra opmerkingen / Extra remarks:"')
        idx_afval_invoer = tab_invoer_bron.index('"Afvalcategorie / Waste category"')
        self.assertLess(idx_pbm, idx_extra_invoer)
        self.assertLess(idx_extra_invoer, idx_afval_invoer)

        # Tab 3: Extra opmerkingen tussen STOP-strategie (PBM / PPE) en Afvalverwerking / Waste Disposal
        idx_stop = tab_sop_bron.index("formatteer_stop_strategie(")
        idx_extra_sop = tab_sop_bron.index("formatteer_extra_opmerkingen(b.get")
        idx_afval_sop = tab_sop_bron.index("Afvalverwerking / Waste Disposal:")
        self.assertLess(idx_stop, idx_extra_sop)
        self.assertLess(idx_extra_sop, idx_afval_sop)


if __name__ == "__main__":
    unittest.main()
