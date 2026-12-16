from itertools import product
import unittest

from modules.berekeningen import (
    check_cmr_status,
    check_szw_cmr,
    formatteer_szw_cmr_bron,
)
from modules.database import bouw_szw_cmr_index, laad_szw_cmr_lijst


VOORBEELD_SZW_RIJEN = [
    {
        "cas_nummer": "64-17-5",
        "naam": "ethanol",
        "synoniemen": "ethylalcohol; alcohol; a",
        "cmr_categorie": "C/R",
        "is_carcinogeen": True,
        "is_mutageen": False,
        "is_reprotoxisch": True,
        "repro_vruchtbaarheid": "1A",
        "repro_ontwikkeling": "1A",
        "repro_borstvoeding": True,
        "lijst_versie": "juli 2026",
    },
    {
        "cas_nummer": "7789-09-5",
        "naam": "ammoniumdichromaat",
        "synoniemen": "ammonium dichromate",
        "cmr_categorie": "C/M/R",
        "is_carcinogeen": True,
        "is_mutageen": True,
        "is_reprotoxisch": True,
        "repro_vruchtbaarheid": "1B",
        "repro_ontwikkeling": "1B",
        "repro_borstvoeding": False,
        "lijst_versie": "juli 2026",
    },
    {
        "cas_nummer": "7664-93-9",
        "naam": "zwavelzuurnevels",
        "synoniemen": "zwavelzuur; sulfuric acid",
        "cmr_categorie": "C",
        "is_carcinogeen": True,
        "is_mutageen": False,
        "is_reprotoxisch": False,
        "repro_vruchtbaarheid": "",
        "repro_ontwikkeling": "",
        "repro_borstvoeding": False,
        "lijst_versie": "juli 2026",
    },
    {
        "cas_nummer": "71-43-2",
        "naam": "benzeen",
        "synoniemen": "benzene; benzol",
        "cmr_categorie": "C/M",
        "is_carcinogeen": True,
        "is_mutageen": True,
        "is_reprotoxisch": False,
        "repro_vruchtbaarheid": None,
        "repro_ontwikkeling": None,
        "repro_borstvoeding": False,
        "lijst_versie": "juli 2026",
    },
]


class TestSzwCmrControle(unittest.TestCase):
    def setUp(self):
        self.szw_index = bouw_szw_cmr_index(VOORBEELD_SZW_RIJEN)

    def test_exacte_cas_matches_en_bron_opmaak(self):
        res_eth = check_szw_cmr("64-17-5", "Ethanol absolute", self.szw_index)
        self.assertTrue(res_eth["is_szw_cmr"])
        self.assertEqual(res_eth["match_type"], "CAS")
        self.assertEqual(res_eth["cmr_categorie"], "C/R")
        self.assertEqual(res_eth["szw_naam"], "ethanol")
        self.assertEqual(res_eth["repro_vruchtbaarheid"], "1A")
        self.assertEqual(res_eth["repro_ontwikkeling"], "1A")
        self.assertTrue(res_eth["repro_borstvoeding"])
        self.assertEqual(res_eth["lijst_versie"], "juli 2026")
        self.assertEqual(
            formatteer_szw_cmr_bron(res_eth, engels=False),
            "SZW-lijst (juli 2026): C/R — ethanol (Vruchtbaarheid: 1A, Ontwikkeling: 1A, Borstvoeding)",
        )
        self.assertEqual(
            formatteer_szw_cmr_bron(res_eth, engels=True),
            "SZW list (juli 2026): C/R — ethanol (Fertility: 1A, Development: 1A, Lactation)",
        )

        res_amm = check_szw_cmr("7789-09-5", "Ammoniumdichromaat", self.szw_index)
        self.assertTrue(res_amm["is_szw_cmr"])
        self.assertEqual(res_amm["cmr_categorie"], "C/M/R")
        self.assertTrue(res_amm["is_carcinogeen"])
        self.assertTrue(res_amm["is_mutageen"])
        self.assertTrue(res_amm["is_reprotoxisch"])

        res_zwavel = check_szw_cmr("7664-93-9", "Zwavelzuur 96%", self.szw_index)
        self.assertTrue(res_zwavel["is_szw_cmr"])
        self.assertEqual(res_zwavel["cmr_categorie"], "C")
        self.assertEqual(res_zwavel["szw_naam"], "zwavelzuurnevels")
        self.assertEqual(
            formatteer_szw_cmr_bron(res_zwavel),
            "SZW-lijst (juli 2026): C — zwavelzuurnevels",
        )

    def test_bekend_cas_niet_op_szw_lijst_geeft_geen_naam_fallback(self):
        # 67-63-0 (isopropanol) staat NIET op SZW-lijst -> zelfs met naam 'ethanol' of 'benzeen' GEEN match!
        res = check_szw_cmr("67-63-0", "ethanol", self.szw_index)
        self.assertFalse(res["is_szw_cmr"])
        self.assertIsNone(res["match_type"])

        res2 = check_szw_cmr("108-90-7", "benzeen", self.szw_index)
        self.assertFalse(res2["is_szw_cmr"])

    def test_ontbrekend_cas_matcht_exact_op_naam_of_synoniem_zonder_deelwoord(self):
        for leeg_cas in (None, "", "   ", "nan", "NaN", "None", "-", "–", "Onbekend", "n.v.t."):
            with self.subTest(leeg_cas=leeg_cas):
                res_naam = check_szw_cmr(leeg_cas, "  Benzeen ", self.szw_index)
                self.assertTrue(res_naam["is_szw_cmr"])
                self.assertEqual(res_naam["match_type"], "NAAM")
                self.assertEqual(res_naam["cas_nummer"], "71-43-2")

        res_syn1 = check_szw_cmr("", "ethylalcohol", self.szw_index)
        self.assertTrue(res_syn1["is_szw_cmr"])
        self.assertEqual(res_syn1["match_type"], "NAAM")
        self.assertEqual(res_syn1["cas_nummer"], "64-17-5")

        res_syn2 = check_szw_cmr("–", "BENZENE", self.szw_index)
        self.assertTrue(res_syn2["is_szw_cmr"])
        self.assertEqual(res_syn2["cas_nummer"], "71-43-2")

        # Deelwoord mag NIET matchen
        res_deelwoord = check_szw_cmr("", "chloorbenzeen", self.szw_index)
        self.assertFalse(res_deelwoord["is_szw_cmr"])

        # Te korte synoniemen (< 2 tekens, zoals 'a') worden genegeerd
        res_kort = check_szw_cmr("", "a", self.szw_index)
        self.assertFalse(res_kort["is_szw_cmr"])

    def test_lege_velden_en_rijen_zonder_cas_worden_strikt_genegeerd(self):
        vervuilde_rijen = [
            {"cas_nummer": None, "naam": "spookstof", "synoniemen": "ghost", "cmr_categorie": "C"},
            {"cas_nummer": "", "naam": "leegcas", "synoniemen": "", "cmr_categorie": "C"},
            {"cas_nummer": "nan", "naam": "nancas", "synoniemen": None, "cmr_categorie": "C"},
            {"cas_nummer": "-", "naam": "streepcas", "synoniemen": "-", "cmr_categorie": "C"},
            {"cas_nummer": "–", "naam": "en-dash", "synoniemen": "–", "cmr_categorie": "C"},
            {},
        ]
        index = bouw_szw_cmr_index(vervuilde_rijen)
        self.assertEqual(index["aantal_rijen"], 0)
        self.assertEqual(index["op_cas"], {})
        self.assertEqual(index["op_naam"], {})

        for cas_in in (None, "", "nan", "-", "–"):
            for naam_in in (None, "", "spookstof", "leegcas", "nan", "-"):
                res = check_szw_cmr(cas_in, naam_in, index)
                self.assertFalse(res["is_szw_cmr"])

    def test_mengsel_component_cas_match_strengste_regel(self):
        res = check_szw_cmr(
            None,
            "Eigen mengsel zonder CAS",
            self.szw_index,
            extra_cas_nummers=["67-63-0", "64-17-5"],
        )
        self.assertTrue(res["is_szw_cmr"])
        self.assertEqual(res["match_type"], "COMPONENT_CAS")
        self.assertEqual(res["cas_nummer"], "64-17-5")

    def test_strengste_regel_alle_combinaties_van_vier_bronnen(self):
        for sofos, h_zin_cmr, sds_vlag, szw_vlag in product([False, True], repeat=4):
            h_tekst = "H350i" if h_zin_cmr else "H225, H319"
            db_cmr = "Aangevinkt" if sofos else "Uitgevinkt"
            verwacht = any([sofos, h_zin_cmr, sds_vlag, szw_vlag])
            with self.subTest(sofos=sofos, h_zin=h_zin_cmr, sds=sds_vlag, szw=szw_vlag):
                self.assertEqual(
                    check_cmr_status(
                        h_tekst,
                        db_cmr,
                        is_cmr_sds=sds_vlag,
                        is_szw_cmr=szw_vlag,
                    ),
                    verwacht,
                )

    def test_laad_szw_cmr_lijst_paginering_en_fail_safe(self):
        class _FakeResp:
            def __init__(self, data):
                self.data = data

        class _FakeQuery:
            def __init__(self, rijen, fail=False):
                self._rijen = rijen
                self._fail = fail
                self._start = 0
                self._end = 999

            def select(self, *_args, **_kwargs):
                return self

            def range(self, start, end):
                self._start = start
                self._end = end
                return self

            def execute(self):
                if self._fail:
                    raise RuntimeError("Supabase tijdelijk onbereikbaar")
                return _FakeResp(self._rijen[self._start : self._end + 1])

        class _FakeClient:
            def __init__(self, rijen, fail=False):
                self._rijen = rijen
                self._fail = fail

            def table(self, naam):
                assert naam == "szw_cmr_lijst"
                return _FakeQuery(self._rijen, fail=self._fail)

        # 1020 rijen over 2 pagina's (1000 + 20)
        veel_rijen = [
            {"cas_nummer": f"100-00-{i}", "naam": f"stof_{i}", "cmr_categorie": "C"}
            for i in range(1020)
        ]
        laad_szw_cmr_lijst.clear()
        index_ok = laad_szw_cmr_lijst(_FakeClient(veel_rijen))
        self.assertEqual(index_ok["aantal_rijen"], 1020)
        self.assertIn("100-00-1019", index_ok["op_cas"])

        # Fail-safe bij fout
        laad_szw_cmr_lijst.clear()
        index_fout = laad_szw_cmr_lijst(_FakeClient([], fail=True))
        self.assertEqual(index_fout["aantal_rijen"], 0)
        self.assertEqual(index_fout["op_cas"], {})


if __name__ == "__main__":
    unittest.main()
