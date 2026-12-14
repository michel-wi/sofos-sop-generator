import os
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd

from modules import afval
from modules.berekeningen import (
    CMR_BASIS_CODES,
    check_cmr_status,
    extraheer_cmr_codes,
)
from modules.msds_reader import (
    GEMINI_MODEL,
    SDS_EXTRACTION_PROMPT,
    SdsAnalyseResultaat,
    SdsComponent,
    analyseer_sds_pdf,
    bereken_worst_case_concentratie,
    converteer_dampspanning_naar_hpa,
    haal_gemini_api_key,
    haal_gemini_model,
    koppel_component_aan_database,
    merge_sofos_met_sds,
    normaliseer_h_zinnen,
    zoek_component_in_sds,
    zoek_database_kandidaten,
)


class TestCentraleCmrDetectie(unittest.TestCase):
    def test_alle_cmr_basiscodes_incl_h362_triggeren_cmr(self):
        verwacht = ("H340", "H341", "H350", "H351", "H360", "H361", "H362")
        self.assertEqual(CMR_BASIS_CODES, verwacht)
        for code in verwacht:
            with self.subTest(code=code):
                self.assertTrue(check_cmr_status(code, ""))
                self.assertTrue(check_cmr_status(f"H225, {code.lower()}", ""))

    def test_cmr_subvarianten_triggeren_cmr(self):
        subvarianten = [
            "H350i",
            "h350i",
            "H360D",
            "H360F",
            "H360FD",
            "H360Df",
            "H361d",
            "H361fd",
            "H340, H362",
        ]
        for variant in subvarianten:
            with self.subTest(variant=variant):
                self.assertTrue(check_cmr_status(variant, ""))
                self.assertTrue(len(extraheer_cmr_codes(variant)) >= 1)

    def test_niet_cmr_codes_en_randgevallen(self):
        self.assertFalse(check_cmr_status("H225, H315, H319", ""))
        self.assertFalse(check_cmr_status("EUH360, H3501", ""))
        self.assertFalse(check_cmr_status(None, None))
        self.assertFalse(check_cmr_status(float("nan"), float("nan")))

    def test_db_cmr_vinkje_blijft_behouden_zonder_h_zinnen(self):
        self.assertTrue(check_cmr_status("", "Aangevinkt"))
        self.assertTrue(check_cmr_status("Geen", True))
        self.assertTrue(check_cmr_status("H225", "1"))


class TestMergeSofosMetSds(unittest.TestCase):
    def test_verwijdert_nooit_bestaande_sofos_h_zinnen_en_voegt_nieuwe_toe(self):
        res = merge_sofos_met_sds(
            sofos_h_zinnen="H225, H319, H370",
            sofos_is_cmr=False,
            sds_h_zinnen=["H225", "H336"],
        )
        self.assertEqual(res["toegevoegde_h_zinnen"], ["H336"])
        self.assertEqual(res["alleen_in_sofos_h_zinnen"], ["H319", "H370"])
        self.assertEqual(res["gecombineerde_h_zinnen"], ["H225", "H319", "H370", "H336"])
        self.assertEqual(res["h_zinnen_tekst"], "H225, H319, H370, H336")
        self.assertTrue(res["heeft_sofos_behouden_melding"])
        self.assertFalse(res["is_cmr"])

    def test_bestaand_sofos_cmr_vinkje_gaat_nooit_uit(self):
        res = merge_sofos_met_sds(
            sofos_h_zinnen="H315",
            sofos_is_cmr="Aangevinkt",
            sds_h_zinnen=["H315", "H319"],
        )
        self.assertTrue(res["is_cmr"])
        self.assertTrue(res["sofos_heeft_cmr"])
        self.assertFalse(res["sds_heeft_cmr"])
        self.assertTrue(res["cmr_alleen_in_sofos"])
        self.assertTrue(res["heeft_sofos_behouden_melding"])

    def test_nieuwe_cmr_h_zin_vanuit_sds_zet_cmr_aan(self):
        for cmr_code in ("H362", "H360FD", "H350i"):
            with self.subTest(cmr_code=cmr_code):
                res = merge_sofos_met_sds(
                    sofos_h_zinnen="H225",
                    sofos_is_cmr=False,
                    sds_h_zinnen=["H225", cmr_code],
                )
                self.assertTrue(res["is_cmr"])
                self.assertTrue(res["cmr_nieuw_door_sds"])
                self.assertIn(cmr_code, res["gecombineerde_h_zinnen"])
                self.assertFalse(res["heeft_sofos_behouden_melding"])


class TestMengselComponentenEnConcentratie(unittest.TestCase):
    def setUp(self):
        self.df_stoffen = pd.DataFrame(
            [
                {
                    "SORTEERNAAM NL": "Fenol",
                    "CAS-NUMMER": "108-95-2",
                    "H-ZINNEN (TEKST)": "H301, H311, H314, H331, H341, H373",
                    "CMR": "Aangevinkt",
                    "is_handmatig": False,
                },
                {
                    "SORTEERNAAM NL": "Chloroform",
                    "CAS-NUMMER": "67-66-3",
                    "H-ZINNEN (TEKST)": "H302, H315, H319, H331, H351, H361d, H372",
                    "CMR": "Aangevinkt",
                    "is_handmatig": False,
                },
                {
                    "SORTEERNAAM NL": "Isoamylalcohol",
                    "CAS-NUMMER": "123-51-3",
                    "H-ZINNEN (TEKST)": "H226, H315, H319, H332, H335",
                    "CMR": "Uitgevinkt",
                    "is_handmatig": False,
                },
            ]
        )

    def test_worst_case_concentratie_parsing(self):
        self.assertEqual(bereken_worst_case_concentratie(">= 30 - < 50%"), 50.0)
        self.assertEqual(bereken_worst_case_concentratie("25 - 50 %"), 50.0)
        self.assertEqual(bereken_worst_case_concentratie("< 1%"), 1.0)
        self.assertEqual(bereken_worst_case_concentratie("1,5 - 2,5%"), 2.5)
        self.assertEqual(bereken_worst_case_concentratie(">= 99%"), 100.0)
        self.assertEqual(bereken_worst_case_concentratie(None), 100.0)

    def test_dampspanning_conversie_naar_hpa(self):
        self.assertAlmostEqual(converteer_dampspanning_naar_hpa(1000.0, "Pa"), 10.0)
        self.assertAlmostEqual(converteer_dampspanning_naar_hpa(5.0, "kPa"), 50.0)
        self.assertAlmostEqual(converteer_dampspanning_naar_hpa(57.0, "mbar"), 57.0)
        self.assertAlmostEqual(converteer_dampspanning_naar_hpa(100.0, "mmHg"), 133.322, places=3)
        self.assertAlmostEqual(converteer_dampspanning_naar_hpa(1.0, "bar"), 1000.0)

    def test_koppel_component_op_cas_primair_en_naam_secundair(self):
        # Engelse componentnaam "Phenol" moet via CAS 108-95-2 koppelen aan "Fenol"
        match_cas = koppel_component_aan_database("108-95-2", "Phenol", self.df_stoffen)
        self.assertIsNotNone(match_cas)
        self.assertEqual(match_cas["sorteernaam"], "Fenol")
        self.assertEqual(match_cas["match_type"], "cas")
        self.assertTrue(match_cas["is_cmr"])

        # Secundaire match op naam wanneer CAS ontbreekt/ongeldig is
        match_naam = koppel_component_aan_database("00-00-0", "chloroform", self.df_stoffen)
        self.assertIsNotNone(match_naam)
        self.assertEqual(match_naam["sorteernaam"], "Chloroform")
        self.assertEqual(match_naam["match_type"], "naam")

        # Geen match voor onbekende component
        self.assertIsNone(koppel_component_aan_database("999-99-9", "Onbekend", self.df_stoffen))

    def test_rangschikking_meerdere_cas_rijen_kiest_fenol_boven_kit(self):
        # Rij 0 is een kit/mengsel, rij 1 is de zuivere stof 'fenol'
        df_dubbel = pd.DataFrame(
            [
                {
                    "SORTEERNAAM NL": "RNeasy Plus Universal Tissue Mini kit",
                    "CAS-NUMMER": "108-95-2",
                    "H-ZINNEN (TEKST)": "H301, H314",
                    "CMR": "Aangevinkt",
                    "IS MENGSEL": "Aangevinkt",
                    "is_handmatig": False,
                },
                {
                    "SORTEERNAAM NL": "fenol",
                    "CAS-NUMMER": "108-95-2",
                    "H-ZINNEN (TEKST)": "H301, H311, H314, H331, H341, H373",
                    "CMR": "Aangevinkt",
                    "IS MENGSEL": "Uitgevinkt",
                    "is_handmatig": False,
                },
            ]
        )
        beste = koppel_component_aan_database("108-95-2", "Phenol", df_dubbel)
        self.assertIsNotNone(beste)
        self.assertEqual(beste["sorteernaam"], "fenol")
        self.assertEqual(len(beste["kandidaten"]), 2)
        self.assertEqual(
            [k["sorteernaam"] for k in beste["kandidaten"]],
            ["fenol", "RNeasy Plus Universal Tissue Mini kit"],
        )

        # Ook zonder kolom 'IS MENGSEL' moet 'fenol' winnen op kit-strafpunten + EN/NL naam + lengte
        df_zonder_mengsel_col = df_dubbel.drop(columns=["IS MENGSEL"])
        kandidaten = zoek_database_kandidaten("108-95-2", "Phenol", df_zonder_mengsel_col)
        self.assertEqual(kandidaten[0]["sorteernaam"], "fenol")
        self.assertEqual(kandidaten[1]["sorteernaam"], "RNeasy Plus Universal Tissue Mini kit")

    def test_zoek_component_in_mengsel_sds(self):
        mengsel = SdsAnalyseResultaat(
            productnaam="Phenol/Chloroform/Isoamyl Alcohol",
            type_product="mengsel",
            h_zinnen=["H301", "H314", "H351"],
            is_vast=False,
            dampspanning_hpa=210.0,
            vlampunt_c=None,
            componenten=[
                SdsComponent(
                    naam="Phenol",
                    cas_nummer="108-95-2",
                    concentratie_tekst=">= 30 - < 50%",
                    concentratie_pct=50.0,
                    h_zinnen=["H301", "H314", "H341"],
                ),
                SdsComponent(
                    naam="Chloroform",
                    cas_nummer="67-66-3",
                    concentratie_tekst=">= 30 - < 50%",
                    concentratie_pct=50.0,
                    h_zinnen=["H302", "H351", "H361d"],
                ),
            ],
        )
        comp = zoek_component_in_sds(mengsel, "Fenol", "108-95-2")
        self.assertIsNotNone(comp)
        self.assertEqual(comp.concentratie_pct, 50.0)
        self.assertEqual(comp.cas_nummer, "108-95-2")


class TestGemockteGeminiSdsAnalyse(unittest.TestCase):
    def test_zuivere_stof_analyse_via_gemockte_gemini_client(self):
        mock_parsed = SdsAnalyseResultaat(
            productnaam="Methanol",
            type_product="zuivere_stof",
            cas_nummer="67-56-1",
            h_zinnen=["h225", "H301", "H311", "H331", "H370", "H225"],
            is_vast=False,
            dampspanning_hpa=128.0,
            vlampunt_c=9.7,
            oel_mg_m3=133.0,
            componenten=[],
        )
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = SimpleNamespace(parsed=mock_parsed, text=None)

        with patch("modules.msds_reader.st.secrets") as mock_secrets, patch.dict(os.environ, {}, clear=True):
            mock_secrets.get.return_value = None
            resultaat = analyseer_sds_pdf(b"%PDF-1.4 fake methanol sds", client=mock_client)

        self.assertEqual(resultaat.productnaam, "Methanol")
        self.assertEqual(resultaat.type_product, "zuivere_stof")
        self.assertEqual(resultaat.cas_nummer, "67-56-1")
        self.assertEqual(resultaat.h_zinnen, ["H225", "H301", "H311", "H331", "H370"])
        self.assertAlmostEqual(resultaat.dampspanning_hpa, 128.0)
        self.assertAlmostEqual(resultaat.vlampunt_c, 9.7)

        mock_client.models.generate_content.assert_called_once()
        call_kwargs = mock_client.models.generate_content.call_args.kwargs
        self.assertEqual(GEMINI_MODEL, "gemini-3.5-flash-lite")
        self.assertEqual(call_kwargs["model"], "gemini-3.5-flash-lite")
        self.assertEqual(call_kwargs["config"].response_schema, SdsAnalyseResultaat)
        pdf_part = call_kwargs["contents"][0]
        self.assertEqual(pdf_part.inline_data.mime_type, "application/pdf")
        self.assertEqual(pdf_part.inline_data.data, b"%PDF-1.4 fake methanol sds")

    def test_mengsel_analyse_via_json_fallback_response(self):
        json_payload = """
        {
          "productnaam": "Phenol/Chloroform/Isoamyl Alcohol 25:24:1",
          "type_product": "mengsel",
          "cas_nummer": null,
          "h_zinnen": ["H301", "H314", "H351", "H361d"],
          "is_vast": false,
          "dampspanning_hpa": 210.0,
          "vlampunt_c": null,
          "oel_mg_m3": null,
          "componenten": [
            {
              "naam": "Phenol",
              "cas_nummer": "108-95-2",
              "concentratie_tekst": ">= 30 - < 50%",
              "concentratie_pct": 0,
              "h_zinnen": ["H301", "H314", "H341"]
            }
          ]
        }
        """
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = SimpleNamespace(parsed=None, text=json_payload)

        resultaat = analyseer_sds_pdf(b"%PDF-1.4 fake mixture", client=mock_client)
        self.assertEqual(resultaat.type_product, "mengsel")
        self.assertEqual(len(resultaat.componenten), 1)
        self.assertEqual(resultaat.componenten[0].concentratie_pct, 50.0)
        self.assertEqual(resultaat.componenten[0].cas_nummer, "108-95-2")

    def test_ontbrekende_gemini_api_key_geeft_duidelijke_foutmelding(self):
        with patch("modules.msds_reader.st.secrets") as mock_secrets, patch.dict(os.environ, {}, clear=True):
            mock_secrets.get.return_value = None
            with self.assertRaises(ValueError) as ctx:
                haal_gemini_api_key()
            self.assertIn("GEMINI_API_KEY", str(ctx.exception))

    def test_haal_gemini_model_standaard_en_overrides(self):
        with patch("modules.msds_reader.st.secrets") as mock_secrets, patch.dict(os.environ, {}, clear=True):
            mock_secrets.get.return_value = None
            self.assertEqual(haal_gemini_model(), "gemini-3.5-flash-lite")

        with patch("modules.msds_reader.st.secrets") as mock_secrets, patch.dict(
            os.environ, {"GEMINI_MODEL": "gemini-3.5-flash"}, clear=True
        ):
            mock_secrets.get.return_value = None
            self.assertEqual(haal_gemini_model(), "gemini-3.5-flash")

        with patch("modules.msds_reader.st.secrets") as mock_secrets, patch.dict(
            os.environ, {"GEMINI_MODEL": "gemini-3.5-flash"}, clear=True
        ):
            mock_secrets.get.return_value = "gemini-3.5-pro"
            self.assertEqual(haal_gemini_model(), "gemini-3.5-pro")

    def test_us_osha_sds_afgeleide_h_zinnen_triggeren_direct_cmr(self):
        self.assertIn("29 CFR 1910.1200", SDS_EXTRACTION_PROMPT)
        self.assertIn("May cause cancer", SDS_EXTRACTION_PROMPT)
        self.assertIn("Suspected of causing genetic defects", SDS_EXTRACTION_PROMPT)
        self.assertIn("Suspected of damaging the unborn child", SDS_EXTRACTION_PROMPT)

        mock_parsed = SdsAnalyseResultaat(
            productnaam="Phenol:Chloroform:Isoamyl Alcohol (25:24:1)",
            type_product="mengsel",
            cas_nummer=None,
            h_zinnen=["H301", "H311", "H314", "H331", "H335", "H336", "H341", "H350", "H361d", "H372"],
            h_zinnen_afgeleid_uit_tekst=True,
            is_vast=False,
            dampspanning_hpa=210.0,
            vlampunt_c=None,
            componenten=[],
        )
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = SimpleNamespace(parsed=mock_parsed, text=None)

        resultaat = analyseer_sds_pdf(b"%PDF-1.4 fake us osha sds", client=mock_client)
        self.assertTrue(resultaat.h_zinnen_afgeleid_uit_tekst)
        self.assertTrue(check_cmr_status(resultaat.h_zinnen, ""))
        for code in ("H341", "H350", "H361d"):
            with self.subTest(code=code):
                self.assertIn(code, resultaat.h_zinnen)
                self.assertTrue(check_cmr_status([code], ""))


class TestAfvalVlampuntIntegratie(unittest.TestCase):
    def setUp(self):
        afval.bepaal_afvalcategorie.clear()

    def test_cat3_vs_cat3a_direct_via_sds_vlampunt(self):
        with patch("modules.afval.requests.get") as mock_get:
            self.assertEqual(afval.bepaal_cat3_of_3a("67-68-5", set(), vlampunt_c=85.0), afval.CAT_3A)
            self.assertEqual(afval.bepaal_cat3_of_3a("64-17-5", set(), vlampunt_c=13.0), afval.CAT_3)
            mock_get.assert_not_called()

    def test_normaliseer_h_zinnen_behoudt_subvarianten(self):
        self.assertEqual(
            normaliseer_h_zinnen("h225, H350i; H360FD / h350i, H362"),
            ["H225", "H350i", "H360FD", "H362"],
        )


if __name__ == "__main__":
    unittest.main()
