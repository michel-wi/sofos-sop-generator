import unittest

from modules.ui.tab_invoer import (
    STANDAARD_SUBSTITUTIE_CMR,
    STANDAARD_SUBSTITUTIE_NIET_CMR,
    bepaal_standaard_substitutie,
    werk_substitutie_bij_na_sds,
)
from modules.ui.tab_sop import formatteer_stop_strategie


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


if __name__ == "__main__":
    unittest.main()
