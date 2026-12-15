import unittest

from modules.berekeningen import (
    bereken_blootstellingsscore,
    formatteer_blootstellingsscore,
    heeft_ontbrekende_dampdruk_waarschuwing,
)


class TestBlootstellingsberekening(unittest.TestCase):
    def test_isopentaan_2_methylbutaan(self):
        ei, em_week, klasse = bereken_blootstellingsscore(
            dampspanning=827.0,
            is_vast=False,
            hoeveelheid=0.03,
            locatie=1,
            ventilatie=0.03,
            duur=0.06,
            frequentie=0.2,
            concentratie=100.0,
        )
        self.assertEqual(ei, 1.0)
        self.assertAlmostEqual(em_week, 0.0000108, places=10)
        self.assertEqual(klasse, 1)

    def test_ethanol_100_procent(self):
        ei, _, _ = bereken_blootstellingsscore(
            dampspanning=57.0,
            is_vast=False,
            hoeveelheid=0.03,
            locatie=1,
            ventilatie=0.03,
            duur=0.06,
            frequentie=0.2,
            concentratie=100.0,
        )
        self.assertAlmostEqual(ei, 0.19, places=7)

    def test_ethanol_70_procent(self):
        ei, _, _ = bereken_blootstellingsscore(
            dampspanning=57.0,
            is_vast=False,
            hoeveelheid=0.03,
            locatie=1,
            ventilatie=0.03,
            duur=0.06,
            frequentie=0.2,
            concentratie=70.0,
        )
        self.assertAlmostEqual(ei, 0.133, places=7)

    def test_aceton_100_procent(self):
        ei, _, _ = bereken_blootstellingsscore(
            dampspanning=240.0,
            is_vast=False,
            hoeveelheid=0.03,
            locatie=1,
            ventilatie=0.03,
            duur=0.06,
            frequentie=0.2,
            concentratie=100.0,
        )
        self.assertAlmostEqual(ei, 0.80, places=7)

    def test_vaste_stof_concentratie_genegeerd(self):
        ei, _, _ = bereken_blootstellingsscore(
            dampspanning=240.0,
            is_vast=True,
            hoeveelheid=0.03,
            locatie=1,
            ventilatie=0.03,
            duur=0.06,
            frequentie=0.2,
            concentratie=50.0,
        )
        self.assertEqual(ei, 0.01)

    def test_formatteer_blootstellingsscore(self):
        self.assertEqual(formatteer_blootstellingsscore(0.0), "0.0000000")
        self.assertEqual(formatteer_blootstellingsscore(0.0000108), "0.0000108")
        self.assertEqual(formatteer_blootstellingsscore(7.2e-9), "7.20e-09")
        self.assertEqual(formatteer_blootstellingsscore(9.99e-7), "9.99e-07")
        self.assertEqual(formatteer_blootstellingsscore(1e-6), "0.0000010")

    def test_heeft_ontbrekende_dampdruk_waarschuwing(self):
        self.assertTrue(heeft_ontbrekende_dampdruk_waarschuwing(0.0, False))
        self.assertTrue(heeft_ontbrekende_dampdruk_waarschuwing(None, False))
        self.assertFalse(heeft_ontbrekende_dampdruk_waarschuwing(0.0, True))
        self.assertFalse(heeft_ontbrekende_dampdruk_waarschuwing(0.2, False))


if __name__ == "__main__":
    unittest.main()
