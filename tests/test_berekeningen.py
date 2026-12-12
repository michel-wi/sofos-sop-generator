import unittest

from modules.berekeningen import bereken_blootstellingsscore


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


if __name__ == "__main__":
    unittest.main()
