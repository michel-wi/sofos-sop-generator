import unittest
from unittest.mock import MagicMock, patch

import requests

from modules import afval
from modules.berekeningen import bereken_blootstellingsscore


PUBCHEM_FORMULES = {
    "78-78-4": "C5H12",          # 2-methylbutaan
    "64-17-5": "C2H6O",          # ethanol
    "64-19-7": "C2H4O2",         # azijnzuur
    "151-21-3": "C12H25NaO4S",   # natriumdodecylsulfaat
    "67-68-5": "C2H6OS",         # dimethylsulfoxide
    "56-81-5": "C3H8O3",         # glycerol
    "63-42-3": "C12H22O11",      # lactose
    "10043-35-3": "BH3O3",       # boorzuur
    "7664-38-2": "H3O4P",        # fosforzuur
    "7681-49-4": "FNa",          # natriumfluoride
    "7681-52-9": "ClNaO",        # natriumhypochloriet
    "151-50-8": "CKN",           # kaliumcyanide
    "103-72-0": "C7H5NS",        # fenylisothiocyanaat
    "56-23-5": "CCl4",           # koolstoftetrachloride
    "10034-96-5": "H2MnO5S",     # mangaan(II)sulfaat, monohydraat
    "7782-44-7": "O2",           # zuurstof
    "56-75-7": "C11H12Cl2N2O5",  # chlooramfenicol
    "7558-80-7": "H2NaO4P",      # natriumdiwaterstoffosfaat
    "7601-54-9": "Na3O4P",       # trinatriumfosfaat
    "1330-43-4": "B4Na2O7",      # dinatriumtetraboraat
    "7446-70-0": "AlCl3",        # aluminiumchloride
}


def _mock_pubchem_response(url, timeout=None):
    resp = MagicMock()
    if "/property/MolecularFormula/JSON" in url:
        cas = url.split("/name/")[1].split("/property/")[0]
        if cas in PUBCHEM_FORMULES:
            resp.status_code = 200
            resp.json.return_value = {
                "PropertyTable": {
                    "Properties": [{"MolecularFormula": PUBCHEM_FORMULES[cas]}]
                }
            }
            return resp
        resp.status_code = 404
        return resp

    if "/cids/JSON" in url:
        cas = url.split("/name/")[1].split("/cids/")[0]
        if cas == "63-42-3":
            resp.status_code = 200
            resp.json.return_value = {"IdentifierList": {"CID": [6134]}}
            return resp
        resp.status_code = 404
        return resp

    if "heading=Flash+Point" in url:
        # Lactose (CID 6134): geen Flash Point beschikbaar op PubChem
        resp.status_code = 404
        return resp

    resp.status_code = 404
    return resp


class TestAfvalClassificatieV6(unittest.TestCase):
    def setUp(self):
        afval.bepaal_afvalcategorie.clear()
        afval.haal_pubchem_formule.clear()
        afval.haal_pubchem_cid.clear()
        afval.haal_pubchem_flash_point_json.clear()

    def test_exacte_8_categorienamen(self):
        verwacht = [
            "Categorie 1: Anorganische zuren",
            "Categorie 2: Alkalische anorganische stoffen",
            "Categorie 3: Halogeenvrije organische stoffen (vlampunt < 60 °C)",
            "Categorie 3A: Halogeenvrije organische stoffen (vlampunt > 60 °C)",
            "Categorie 4: Halogeen bevattende organische stoffen",
            "Categorie 5: Bijzondere afvalstoffen",
            "Categorie 6: Buitengewone risico's",
            "Categorie 7: Onbekend",
        ]
        self.assertEqual(afval.AFVAL_CATEGORIEEN, verwacht)

    def test_strikte_cas_validatie_en_geen_nan_naar_pubchem(self):
        self.assertEqual(afval.schoon_cas_nummer(None), "")
        self.assertEqual(afval.schoon_cas_nummer(float("nan")), "")
        self.assertFalse(afval.is_geldig_cas(None))
        self.assertFalse(afval.is_geldig_cas(float("nan")))
        self.assertFalse(afval.is_geldig_cas(""))
        self.assertFalse(afval.is_geldig_cas("nan"))
        self.assertFalse(afval.is_geldig_cas("00-00-0"))
        self.assertFalse(afval.is_geldig_cas("Onbekend"))
        self.assertTrue(afval.is_geldig_cas("64-17-5"))
        self.assertTrue(afval.is_geldig_cas(" 10034-96-5 "))

        with patch("modules.afval.requests.get") as mock_get:
            res = afval.bepaal_afvalcategorie("1X Plus Amplification Diluent", "H360FD", float("nan"))
            self.assertEqual(res, afval.CAT_7)
            mock_get.assert_not_called()

    def test_h_zinnen_parsing(self):
        self.assertEqual(afval.extraheer_h_codes("h350i, H361d"), {"H350", "H361"})
        self.assertEqual(afval.extraheer_h_codes(None), set())
        self.assertEqual(afval.extraheer_h_codes(float("nan")), set())
        self.assertEqual(afval.extraheer_h_codes("Geen"), set())

    @patch("modules.afval.requests.get", side_effect=_mock_pubchem_response)
    def test_referentiestoffen(self, _mock_get):
        cases = [
            ("1X Plus Amplification Diluent", "H360FD", "", afval.CAT_7),
            ("2-methylbutaan", "H224,H304,H336,H411", "78-78-4", afval.CAT_3),
            ("ethanol", "H225", "64-17-5", afval.CAT_3),
            ("azijnzuur", "H226,H314", "64-19-7", afval.CAT_3),
            ("natriumdodecylsulfaat", "H228,H302,H315,H318,H335", "151-21-3", afval.CAT_3),
            ("dimethylsulfoxide", "H315,H319,H335", "67-68-5", afval.CAT_3A),
            ("glycerol", "H315,H319,H335", "56-81-5", afval.CAT_3A),
            ("lactose", "", "63-42-3", afval.CAT_3),
            ("boorzuur", "H360FD", "10043-35-3", afval.CAT_1),
            ("fosforzuur", "H314", "7664-38-2", afval.CAT_1),
            ("natriumfluoride", "H301,H315,H319", "7681-49-4", afval.CAT_1),
            ("natriumhypochloriet", "H314,H400", "7681-52-9", afval.CAT_2),
            ("kaliumcyanide", "H300,H310,H330,H410", "151-50-8", afval.CAT_2),
            ("fenylisothiocyanaat", "H301,H314,H317,H334,H410", "103-72-0", afval.CAT_3A),
            ("koolstoftetrachloride", "H301,H311,H331,H351,H372", "56-23-5", afval.CAT_4),
            ("mangaan(II)sulfaat, monohydraat", "H373,H411", "10034-96-5", afval.CAT_5),
            ("zuurstof", "H270,H280", "7782-44-7", afval.CAT_6),
            ("chlooramfenicol", "H361d,H350", "56-75-7", afval.CAT_6),
        ]
        for naam, h_zinnen, cas, verwacht in cases:
            with self.subTest(stof=naam, cas=cas):
                resultaat = afval.bepaal_afvalcategorie(naam, h_zinnen, cas)
                self.assertEqual(resultaat, verwacht)

    def test_2_methylbutaan_score_em_ongewijzigd(self):
        # Controleer dat de bestaande score_EM = 0.0000108-berekening ongewijzigd werkt
        ei, score_em, klasse = bereken_blootstellingsscore(
            dampspanning=800.0,
            is_vast=False,
            hoeveelheid=0.03,
            locatie=1,
            ventilatie=0.03,
            duur=0.06,
            frequentie=0.2,
        )
        self.assertEqual(ei, 1.0)
        self.assertAlmostEqual(score_em, 0.0000108, places=10)
        self.assertEqual(klasse, 1)

    def test_cat3_vs_3a_pubchem_flash_point_parsing(self):
        # 1) Alleen > 60 °C (bijv. 200 °F = 93.3 °C) -> Categorie 3A
        pug_high = {
            "Record": {
                "Section": [
                    {
                        "Information": [
                            {"Value": {"StringWithMarkup": [{"String": "200 °F (Closed cup)"}]}}
                        ]
                    }
                ]
            }
        }
        with patch("modules.afval.haal_pubchem_cid", return_value=12345), patch(
            "modules.afval.haal_pubchem_flash_point_json", return_value=pug_high
        ):
            self.assertEqual(afval.bepaal_cat3_of_3a("67-68-5", set()), afval.CAT_3A)

        # 2) Meerdere waarden waarvan de laagste <= 60 °C -> Categorie 3 (veiligste keuze)
        pug_mixed = {
            "Record": {
                "Section": [
                    {
                        "Information": [
                            {"Value": {"StringWithMarkup": [{"String": "150 °F (65.6 °C)"}]}},
                            {"Value": {"StringWithMarkup": [{"String": "140 °F (60 °C)"}]}},
                        ]
                    }
                ]
            }
        }
        with patch("modules.afval.haal_pubchem_cid", return_value=12345), patch(
            "modules.afval.haal_pubchem_flash_point_json", return_value=pug_mixed
        ):
            self.assertEqual(afval.bepaal_cat3_of_3a("67-68-5", set()), afval.CAT_3)

        # 3) Temperatuurbereik "120-130 °C" mag niet als -130 °C worden gelezen -> Categorie 3A
        pug_range = {
            "Record": {
                "Section": [
                    {
                        "Information": [
                            {"Value": {"StringWithMarkup": [{"String": "120-130 °C"}]}}
                        ]
                    }
                ]
            }
        }
        with patch("modules.afval.haal_pubchem_cid", return_value=12345), patch(
            "modules.afval.haal_pubchem_flash_point_json", return_value=pug_range
        ):
            self.assertEqual(afval.bepaal_cat3_of_3a("67-68-5", set()), afval.CAT_3A)

    def test_pubchem_retry_op_503_en_timeout_8(self):
        fail_resp = MagicMock(status_code=503)
        ok_resp = MagicMock(status_code=200)
        ok_resp.json.return_value = {
            "PropertyTable": {"Properties": [{"MolecularFormula": "C2H6O"}]}
        }
        with patch("modules.afval.requests.get", side_effect=[fail_resp, ok_resp]) as mock_get, patch(
            "modules.afval.time.sleep"
        ):
            formule = afval.haal_pubchem_formule("64-17-5")
            self.assertEqual(formule, "C2H6O")
            self.assertEqual(mock_get.call_count, 2)
            for call in mock_get.call_args_list:
                self.assertEqual(call.kwargs.get("timeout"), 8)

    def test_pubchem_retry_op_netwerkfout(self):
        ok_resp = MagicMock(status_code=200)
        ok_resp.json.return_value = {"IdentifierList": {"CID": [702]}}
        with patch(
            "modules.afval.requests.get",
            side_effect=[requests.Timeout("timeout"), ok_resp],
        ) as mock_get, patch("modules.afval.time.sleep"):
            cid = afval.haal_pubchem_cid("64-17-5")
            self.assertEqual(cid, 702)
            self.assertEqual(mock_get.call_count, 2)

    @patch("modules.afval.requests.get", side_effect=_mock_pubchem_response)
    def test_anorganische_specials(self, _mock_get):
        # Fosfaatzout -> Cat 7 + herkend als anorganisch fosfaatzout
        self.assertEqual(
            afval.bepaal_afvalcategorie("natriumdiwaterstoffosfaat", "", "7558-80-7"),
            afval.CAT_7,
        )
        self.assertTrue(afval.is_anorganisch_fosfaatzout("7558-80-7"))

        # Trinatriumfosfaat met H314 -> Cat 2
        self.assertEqual(
            afval.bepaal_afvalcategorie("trinatriumfosfaat", "H314", "7601-54-9"),
            afval.CAT_2,
        )

        # Dinatriumtetraboraat -> Cat 2 (boraat met metaal)
        self.assertEqual(
            afval.bepaal_afvalcategorie("dinatriumtetraboraat", "H360FD", "1330-43-4"),
            afval.CAT_2,
        )

        # Aluminiumchloride -> Cat 5
        self.assertEqual(
            afval.bepaal_afvalcategorie("aluminiumchloride", "H314", "7446-70-0"),
            afval.CAT_5,
        )

        # H350i (lowercase) -> Cat 6
        self.assertEqual(
            afval.bepaal_afvalcategorie("onbekende stof", "h350i", ""),
            afval.CAT_6,
        )


if __name__ == "__main__":
    unittest.main()
