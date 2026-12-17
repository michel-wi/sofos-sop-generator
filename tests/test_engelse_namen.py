import unittest
from types import SimpleNamespace

import pandas as pd

from modules.database import (
    bouw_stoffen_overzicht,
    formatteer_stof_weergavelabel,
    formatteer_stof_weergavenaam,
    laad_chemicalien,
    schoon_stofnaam,
)
from modules.msds_reader import koppel_component_aan_database
from modules.nlp import extraheer_engelse_zoektermen, vind_stoffen_in_tekst
from modules.ui.tab_protocol import _format_kandidaat_label
from modules.ui.tab_sop import _bepaal_sop_display_naam, annoteer_werkprotocol


def _maak_test_df() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "SORTEERNAAM NL": "mierezuur",
                "SORTEERNAAM EN": "formic acid",
                "CAS-NUMMER": "64-18-6",
                "H-ZINNEN (TEKST)": "H226, H302, H314, H331",
                "CMR": "Uitgevinkt",
                "IS MENGSEL": "Uitgevinkt",
            },
            {
                "SORTEERNAAM NL": "boorzuur",
                "SORTEERNAAM EN": "boric acid",
                "CAS-NUMMER": "10043-35-3",
                "H-ZINNEN (TEKST)": "H360FD",
                "CMR": "Aangevinkt",
                "IS MENGSEL": "Uitgevinkt",
            },
            {
                "SORTEERNAAM NL": "TRICHLOORMETHAAN",
                "SORTEERNAAM EN": "chloroform",
                "CAS-NUMMER": "67-66-3",
                "H-ZINNEN (TEKST)": "H302, H315, H319, H331, H351, H361d",
                "CMR": "Aangevinkt",
                "IS MENGSEL": "Uitgevinkt",
            },
            {
                "SORTEERNAAM NL": "azijnzuur",
                "SORTEERNAAM EN": "acetic acid glacial",
                "CAS-NUMMER": "64-19-7",
                "H-ZINNEN (TEKST)": "H226, H314",
                "CMR": "Uitgevinkt",
                "IS MENGSEL": "Uitgevinkt",
            },
            {
                "SORTEERNAAM NL": "zwavelzuur",
                "SORTEERNAAM EN": "sulfuric acid with >51% acid",
                "CAS-NUMMER": "7664-93-9",
                "H-ZINNEN (TEKST)": "H314",
                "CMR": "Uitgevinkt",
                "IS MENGSEL": "Uitgevinkt",
            },
            {
                "SORTEERNAAM NL": "fosforzuur",
                "SORTEERNAAM EN": "phosphoric acid, solid",
                "CAS-NUMMER": "7664-38-2",
                "H-ZINNEN (TEKST)": "H314",
                "CMR": "Uitgevinkt",
                "IS MENGSEL": "Uitgevinkt",
            },
            {
                "SORTEERNAAM NL": "waterstofchloride",
                "SORTEERNAAM EN": "hydrogen chloride, refrigerated liquid",
                "CAS-NUMMER": "7647-01-0",
                "H-ZINNEN (TEKST)": "H314, H331",
                "CMR": "Uitgevinkt",
                "IS MENGSEL": "Uitgevinkt",
            },
            {
                "SORTEERNAAM NL": "propranololhydrochloride",
                "SORTEERNAAM EN": "propranolol hydrochloride",
                "CAS-NUMMER": "318-98-9",
                "H-ZINNEN (TEKST)": "H302",
                "CMR": "Uitgevinkt",
                "IS MENGSEL": "Uitgevinkt",
            },
            {
                "SORTEERNAAM NL": "ethanol",
                "SORTEERNAAM EN": "ethanol",
                "CAS-NUMMER": "64-17-5",
                "H-ZINNEN (TEKST)": "H225, H319",
                "CMR": "Uitgevinkt",
                "IS MENGSEL": "Uitgevinkt",
            },
            {
                "SORTEERNAAM NL": "aceton",
                "SORTEERNAAM EN": "acetone",
                "CAS-NUMMER": "67-64-1",
                "H-ZINNEN (TEKST)": "H225, H319, H336",
                "CMR": "Uitgevinkt",
                "IS MENGSEL": "Uitgevinkt",
            },
            {
                "SORTEERNAAM NL": "EDTA",
                "SORTEERNAAM EN": "EDTA",
                "CAS-NUMMER": "60-00-4",
                "H-ZINNEN (TEKST)": "H319",
                "CMR": "Uitgevinkt",
                "IS MENGSEL": "Uitgevinkt",
            },
            {
                "SORTEERNAAM NL": "ureum",
                "SORTEERNAAM EN": "urea",
                "CAS-NUMMER": "57-13-6",
                "H-ZINNEN (TEKST)": "Geen",
                "CMR": "Uitgevinkt",
                "IS MENGSEL": "Uitgevinkt",
            },
            {
                "SORTEERNAAM NL": "-",
                "SORTEERNAAM EN": "–",
                "CAS-NUMMER": "00-00-0",
                "H-ZINNEN (TEKST)": "Geen",
                "CMR": "Uitgevinkt",
                "IS MENGSEL": "Uitgevinkt",
            },
            {
                "SORTEERNAAM NL": "nan",
                "SORTEERNAAM EN": "None",
                "CAS-NUMMER": "",
                "H-ZINNEN (TEKST)": "Geen",
                "CMR": "Uitgevinkt",
                "IS MENGSEL": "Uitgevinkt",
            },
            {
                "SORTEERNAAM NL": "leeg_en_placeholder",
                "SORTEERNAAM EN": "-",
                "CAS-NUMMER": "123-45-6",
                "H-ZINNEN (TEKST)": "Geen",
                "CMR": "Uitgevinkt",
                "IS MENGSEL": "Uitgevinkt",
            },
        ]
    )


class TestEngelseNamenScanner(unittest.TestCase):
    def test_engels_protocol_herkent_stoffen_en_ontdubbelt(self):
        df = _maak_test_df()
        protocol = """
        Reagents:
        - Prepare 0.1% Formic acid (also referred to as mierezuur, CAS 64-18-6) in water.
        - Dissolve boric acid and propranolol hydrochloride.
        - Extract with chloroform, then acidify with acetic acid and sulfuric acid.
        - Optional buffer: phosphoric acid and hydrogen chloride.
        """
        gevonden = vind_stoffen_in_tekst(protocol, df)

        verwacht = {
            "mierezuur",
            "boorzuur",
            "TRICHLOORMETHAAN",
            "azijnzuur",
            "zwavelzuur",
            "fosforzuur",
            "waterstofchloride",
            "propranololhydrochloride",
        }
        self.assertEqual(set(gevonden), verwacht)
        # Geen duplicaten ondanks 'Formic acid', 'mierezuur' én '64-18-6'
        self.assertEqual(gevonden.count("mierezuur"), 1)
        self.assertEqual(len(gevonden), len(set(gevonden)))

    def test_woordgrenzen_en_placeholders_en_afkortingen(self):
        df = _maak_test_df()
        tekst = (
            "Incubate dihydroxyacetone with EDTA and urea in buffer - none nan –. "
            "Do not match partial words."
        )
        gevonden = vind_stoffen_in_tekst(tekst, df)

        self.assertIn("EDTA", gevonden)
        self.assertIn("ureum", gevonden)
        self.assertNotIn("aceton", gevonden)
        self.assertNotIn("-", gevonden)
        self.assertNotIn("nan", gevonden)
        self.assertNotIn("leeg_en_placeholder", gevonden)

    def test_basisnaam_extractie_regels_en_stopwoorden(self):
        self.assertIn("acetic acid", extraheer_engelse_zoektermen("acetic acid glacial"))
        self.assertIn("sulfuric acid", extraheer_engelse_zoektermen("sulfuric acid with >51% acid"))
        self.assertIn("phosphoric acid", extraheer_engelse_zoektermen("phosphoric acid, solid"))
        self.assertIn("hydrogen chloride", extraheer_engelse_zoektermen("hydrogen chloride, refrigerated liquid"))

        # Stopwoorden en te korte fragmenten mogen niet als basisnaam worden geëxtraheerd
        self.assertEqual(extraheer_engelse_zoektermen("acid, concentrated"), ["acid, concentrated"])
        self.assertEqual(extraheer_engelse_zoektermen("water, distilled"), ["water, distilled"])
        self.assertEqual(extraheer_engelse_zoektermen("solution with 10% buffer"), ["solution with 10% buffer"])
        # Ongebalanceerde haakjes vóór komma negeren
        self.assertEqual(
            extraheer_engelse_zoektermen("(MEK162, ARRY-162)"),
            ["(MEK162, ARRY-162)"],
        )
        # Placeholders geven lege lijst
        for placeholder in ("", "-", "–", "nan", "None", None):
            self.assertEqual(extraheer_engelse_zoektermen(placeholder), [])

    def test_defensief_zonder_sorteernaam_en_kolom(self):
        df_zonder_en = pd.DataFrame(
            [
                {"SORTEERNAAM NL": "mierezuur", "CAS-NUMMER": "64-18-6"},
                {"SORTEERNAAM NL": "ethanol", "CAS-NUMMER": "64-17-5"},
            ]
        )
        gevonden = vind_stoffen_in_tekst("Gebruik mierezuur en ethanol.", df_zonder_en)
        self.assertEqual(set(gevonden), {"mierezuur", "ethanol"})

        weergave_dict, db_lijst, complete = bouw_stoffen_overzicht(df_zonder_en, {})
        self.assertEqual(weergave_dict["mierezuur"], "mierezuur (CAS: 64-18-6)")
        self.assertEqual(weergave_dict["ethanol"], "ethanol (CAS: 64-17-5)")
        self.assertEqual(set(db_lijst), {"mierezuur", "ethanol"})
        self.assertEqual(complete, ["ethanol", "mierezuur"])


class TestWeergavelabelsEnDatabase(unittest.TestCase):
    def test_weergavelabels_nl_en_zonder_herhaling(self):
        df = _maak_test_df()
        weergave_dict, db_lijst, _ = bouw_stoffen_overzicht(df, {})

        self.assertEqual(weergave_dict["mierezuur"], "mierezuur / formic acid (CAS: 64-18-6)")
        self.assertEqual(weergave_dict["boorzuur"], "boorzuur / boric acid (CAS: 10043-35-3)")
        self.assertEqual(weergave_dict["TRICHLOORMETHAAN"], "TRICHLOORMETHAAN / chloroform (CAS: 67-66-3)")
        self.assertEqual(
            weergave_dict["propranololhydrochloride"],
            "propranololhydrochloride / propranolol hydrochloride (CAS: 318-98-9)",
        )
        # Gelijk aan NL -> geen herhaling
        self.assertEqual(weergave_dict["ethanol"], "ethanol (CAS: 64-17-5)")
        self.assertEqual(
            formatteer_stof_weergavelabel("Ethanol", "ethanol", "64-17-5"),
            "Ethanol (CAS: 64-17-5)",
        )
        # Placeholder in EN -> geen slash
        self.assertEqual(weergave_dict["leeg_en_placeholder"], "leeg_en_placeholder (CAS: 123-45-6)")
        # Placeholders in NL worden overgeslagen
        self.assertNotIn("-", db_lijst)
        self.assertNotIn("nan", db_lijst)

    def test_weergavenaam_zonder_cas_voor_tab2_en_tab3(self):
        self.assertEqual(
            formatteer_stof_weergavenaam("tretinoin", "Retinoic acid"),
            "tretinoin / Retinoic acid",
        )
        self.assertEqual(
            formatteer_stof_weergavenaam("mierezuur", "formic acid"),
            "mierezuur / formic acid",
        )
        self.assertEqual(
            formatteer_stof_weergavenaam(
                "(±)-[2-hydroxy-3-(naftyloxy)propyl]isopropylammoniumchloride",
                "propranolol hydrochloride",
            ),
            "(±)-[2-hydroxy-3-(naftyloxy)propyl]isopropylammoniumchloride / propranolol hydrochloride",
        )
        self.assertEqual(formatteer_stof_weergavenaam("ethanol", "ethanol"), "ethanol")
        self.assertEqual(formatteer_stof_weergavenaam("Ethanol", "ethanol"), "Ethanol")
        self.assertEqual(formatteer_stof_weergavenaam("ethanol", ""), "ethanol")
        self.assertEqual(formatteer_stof_weergavenaam("ethanol", "-"), "ethanol")
        self.assertEqual(formatteer_stof_weergavenaam("ethanol", None), "ethanol")

        # Tab 3 SOP-titel helper
        self.assertEqual(
            _bepaal_sop_display_naam(
                "mierezuur",
                {"display_naam": "mierezuur / formic acid", "sorteernaam_en": "formic acid"},
            ),
            "mierezuur / formic acid",
        )
        self.assertEqual(
            _bepaal_sop_display_naam(
                "mierezuur",
                {"display_naam": "mierezuur", "sorteernaam_en": "formic acid"},
            ),
            "mierezuur / formic acid",
        )
        self.assertEqual(
            _bepaal_sop_display_naam(
                "ethanol",
                {"display_naam": "ethanol", "sorteernaam_en": "ethanol"},
            ),
            "ethanol",
        )

    def test_schoon_stofnaam_placeholders(self):
        for val in ("", "   ", "-", "–", "—", "nan", "NaN", "None", "null", None, float("nan")):
            self.assertEqual(schoon_stofnaam(val), "")
        self.assertEqual(schoon_stofnaam("  formic acid  "), "formic acid")

    def test_laad_chemicalien_voegt_sorteernaam_en_defensief_toe(self):
        class _FakeQuery:
            def __init__(self, rows):
                self._rows = rows

            def select(self, *_args, **_kwargs):
                return self

            def range(self, start, end):
                self._rows = self._rows[start : end + 1]
                return self

            def execute(self):
                return SimpleNamespace(data=self._rows)

        class _FakeClient:
            def table(self, name):
                if name == "chemicalien":
                    return _FakeQuery(
                        [
                            {"SORTEERNAAM NL": "mierezuur", "SORTEERNAAM EN": "formic acid", "CAS-NUMMER": "64-18-6"},
                            {"SORTEERNAAM NL": "teststof", "SORTEERNAAM EN": "-", "CAS-NUMMER": "1-2-3"},
                        ]
                    )
                if name == "handmatige_chemicalien":
                    return _FakeQuery(
                        [
                            {"SORTEERNAAM NL": "eigen_stof", "CAS-NUMMER": "99-99-9"},
                        ]
                    )
                return _FakeQuery([])

        laad_chemicalien.clear()
        df = laad_chemicalien(_FakeClient())
        self.assertIn("SORTEERNAAM EN", df.columns)
        rij_mierezuur = df[df["SORTEERNAAM NL"] == "mierezuur"].iloc[0]
        rij_test = df[df["SORTEERNAAM NL"] == "teststof"].iloc[0]
        rij_eigen = df[df["SORTEERNAAM NL"] == "eigen_stof"].iloc[0]
        self.assertEqual(rij_mierezuur["SORTEERNAAM EN"], "formic acid")
        self.assertEqual(rij_test["SORTEERNAAM EN"], "")
        self.assertEqual(rij_eigen["SORTEERNAAM EN"], "")


class TestSdsKoppelingEngelseNamen(unittest.TestCase):
    def test_koppel_component_op_engelse_naam_zonder_cas(self):
        df = _maak_test_df()

        match_formic = koppel_component_aan_database(None, "formic acid", df)
        self.assertIsNotNone(match_formic)
        self.assertEqual(match_formic["sorteernaam"], "mierezuur")
        self.assertEqual(match_formic["sorteernaam_en"], "formic acid")
        self.assertEqual(match_formic["match_type"], "naam")

        match_boric = koppel_component_aan_database("", "Boric Acid", df)
        self.assertIsNotNone(match_boric)
        self.assertEqual(match_boric["sorteernaam"], "boorzuur")

        # Basisnaam-match voor SOFOS-toevoeging ('acetic acid glacial' -> 'acetic acid')
        match_acetic = koppel_component_aan_database(None, "acetic acid", df)
        self.assertIsNotNone(match_acetic)
        self.assertEqual(match_acetic["sorteernaam"], "azijnzuur")

    def test_format_kandidaat_label(self):
        self.assertEqual(
            _format_kandidaat_label({"sorteernaam": "mierezuur", "sorteernaam_en": "formic acid", "is_mengsel": False}),
            "mierezuur / formic acid",
        )
        self.assertEqual(
            _format_kandidaat_label({"sorteernaam": "ethanol", "sorteernaam_en": "ethanol", "is_mengsel": False}),
            "ethanol",
        )
        self.assertEqual(
            _format_kandidaat_label({"sorteernaam": "Kit X", "sorteernaam_en": "", "is_mengsel": True}),
            "Kit X [mengsel]",
        )


class TestAnnoteerWerkprotocolEngelseNamen(unittest.TestCase):
    def test_engels_protocol_met_slash_en_hoofdletters_zonder_geneste_markering(self):
        df = pd.concat(
            [
                _maak_test_df(),
                pd.DataFrame(
                    [
                        {
                            "SORTEERNAAM NL": "acetonitril",
                            "SORTEERNAAM EN": "acetonitrile",
                            "CAS-NUMMER": "75-05-8",
                            "H-ZINNEN (TEKST)": "H225, H302, H312, H319, H332",
                            "CMR": "Uitgevinkt",
                            "IS MENGSEL": "Uitgevinkt",
                        }
                    ]
                ),
            ],
            ignore_index=True,
        )
        protocol = (
            "Extract with ethanol/formic acid. Add 70% Formic acid and 100% acetonitrile."
        )
        gekozen = ["ethanol", "mierezuur", "acetonitril"]
        beoordelingen = {
            "ethanol": {"display_naam": "ethanol", "cas": "64-17-5"},
            "mierezuur": {"display_naam": "mierezuur / formic acid", "cas": "64-18-6"},
            "acetonitril": {"display_naam": "acetonitril / acetonitrile", "cas": "75-05-8"},
        }

        resultaat = annoteer_werkprotocol(
            protocol,
            gekozen,
            beoordelingen,
            df_stoffen=df,
        )

        self.assertEqual(
            resultaat,
            "Extract with **🧪 ethanol**/**🧪 formic acid**. "
            "Add 70% **🧪 Formic acid** and 100% **🧪 acetonitrile**.",
        )
        self.assertEqual(resultaat.count("🧪"), 4)
        self.assertNotIn("(", resultaat)

    def test_engelse_basisnamen_acetic_acid_en_sulfuric_acid_worden_gemarkeerd(self):
        df = _maak_test_df()
        protocol = "Acidify sample with acetic acid and dilute sulfuric acid. Ignore - and –."
        gekozen = ["azijnzuur", "zwavelzuur", "leeg_en_placeholder"]
        beoordelingen = {
            "azijnzuur": {"display_naam": "azijnzuur / acetic acid glacial", "cas": "64-19-7"},
            "zwavelzuur": {"display_naam": "zwavelzuur / sulfuric acid with >51% acid", "cas": "7664-93-9"},
            "leeg_en_placeholder": {"display_naam": "leeg_en_placeholder", "cas": "123-45-6"},
        }

        resultaat = annoteer_werkprotocol(
            protocol,
            gekozen,
            beoordelingen,
            df_stoffen=df,
        )

        self.assertEqual(
            resultaat,
            "Acidify sample with **🧪 acetic acid** and dilute **🧪 sulfuric acid**. Ignore - and –.",
        )

    def test_bestaande_sds_en_handmatige_synoniemen_blijven_intact_met_df_stoffen(self):
        df = _maak_test_df()
        protocol = "Wash pellet with 70% EtOH, extract with SEVAG, then add chloroform and custom_ab."
        gekozen = ["ethanol", "TRICHLOORMETHAAN", "custom_ab"]
        beoordelingen = {
            "ethanol": {"display_naam": "ethanol", "cas": "64-17-5"},
            "TRICHLOORMETHAAN": {"display_naam": "TRICHLOORMETHAAN / chloroform", "cas": "67-66-3"},
            "custom_ab": {"display_naam": "custom_ab (originele naam)", "cas": "Onbekend"},
        }
        sessie_syns = {
            "mengsel:sevag": {
                "modus": "uitgesplitst",
                "productnaam": "SEVAG",
                "synoniemen": ["SEVAG"],
                "doel_stoffen": ["TRICHLOORMETHAAN"],
            }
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
            protocol_sds_synoniemen=sessie_syns,
            msds_bibliotheek=bibliotheek,
            df_stoffen=df,
        )

        self.assertIn("**🧪 EtOH (ethanol)**", resultaat)
        self.assertIn("**🧪 SEVAG (TRICHLOORMETHAAN)**", resultaat)
        self.assertIn("**🧪 chloroform**", resultaat)
        self.assertIn("**🧪 custom_ab (originele naam)**", resultaat)
        self.assertEqual(resultaat.count("🧪"), 4)


if __name__ == "__main__":
    unittest.main()
