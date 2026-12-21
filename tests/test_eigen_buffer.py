import unittest
from types import SimpleNamespace

import pandas as pd

from modules.afval import CAT_1, CAT_3, CAT_5, CAT_6, bepaal_mengsel_afvalcategorie
from modules.berekeningen import (
    bereken_mengsel_h_zinnen_met_drempels,
    check_cmr_status,
    combineer_h_zinnen_unie,
    heeft_szw_cmr_boven_drempel,
    parse_extra_h_zinnen,
    verrijk_componenten_met_msds_h_zinnen,
    verrijk_mengsel_h_zinnen_voor_geheel,
    vouw_mengsel_componenten_uit,
)
from modules.database import bouw_szw_cmr_index
from modules.msds_bibliotheek import (
    maak_mengsel_sleutel,
    sds_rij_naar_analyse_resultaat,
    sla_msds_op,
)
from modules.nlp import vind_stoffen_in_tekst
from modules.ui.tab_protocol import (
    bepaal_veilige_uitsplits_concentratie,
    is_component_standaard_aangevinkt_bij_uitsplitsen,
)


def _maak_szw_index_test() -> dict:
    return bouw_szw_cmr_index(
        [
            {
                "cas_nummer": "64-17-5",
                "naam": "ethanol",
                "synoniemen": "ethylalcohol",
                "cmr_categorie": "C/R",
                "is_carcinogeen": True,
                "is_mutageen": False,
                "is_reprotoxisch": True,
                "repro_vruchtbaarheid": "1A",
                "repro_ontwikkeling": "1A",
                "repro_borstvoeding": True,
                "lijst_versie": "juli 2026",
            }
        ]
    )


class TestEigenBufferClpEnUitvouwen(unittest.TestCase):
    def test_wb2_scenario_drempels_szw_en_sporenzout_afval(self):
        szw_index = _maak_szw_index_test()
        items = [
            {
                "type": "stof",
                "naam": "ethanol",
                "cas_nummer": "64-17-5",
                "concentratie_max_pct": 60.6,
                "h_zinnen": ["H225", "H319"],
                "is_cmr": True,
                "is_zzs": False,
            },
            {
                "type": "stof",
                "naam": "natriumchloride",
                "cas_nummer": "7647-14-5",
                "concentratie_max_pct": 0.29,
                "h_zinnen": [],
                "is_cmr": False,
                "is_zzs": False,
            },
            {
                "type": "stof",
                "naam": "Tris-HCl",
                "cas_nummer": "1185-53-1",
                "concentratie_max_pct": 0.16,
                "h_zinnen": ["H315", "H319", "H335"],
                "is_cmr": False,
                "is_zzs": False,
            },
            {
                "type": "stof",
                "naam": "EDTA",
                "cas_nummer": "60-00-4",
                "concentratie_max_pct": 0.02,
                "h_zinnen": ["H319"],
                "is_cmr": False,
                "is_zzs": False,
            },
        ]

        uitgevouwen = vouw_mengsel_componenten_uit(items, {})
        self.assertEqual(len(uitgevouwen), 4)

        res = bereken_mengsel_h_zinnen_met_drempels(uitgevouwen)
        self.assertEqual(set(res["actieve_h_zinnen"]), {"H225", "H319"})

        gefilterde_paren = {(c_naam, c_h) for c_naam, _pct, c_h, _reden in res["gefilterde_items"]}
        self.assertIn(("Tris-HCl", "H315"), gefilterde_paren)
        self.assertIn(("Tris-HCl", "H319"), gefilterde_paren)
        self.assertIn(("Tris-HCl", "H335"), gefilterde_paren)
        self.assertIn(("EDTA", "H319"), gefilterde_paren)

        # SZW-CMR blijft actief voor 60.6% ethanol
        szw_res = heeft_szw_cmr_boven_drempel(uitgevouwen, szw_index, drempel_pct=0.1)
        self.assertTrue(szw_res["is_szw_cmr"])

        # 0.16% Tris-HCl mag de afvalcategorie NIET naar Cat. 1 sturen -> blijft Cat. 3 (ethanol)
        afval_cat, _reden = bepaal_mengsel_afvalcategorie("WB2", res["actieve_h_zinnen"], uitgevouwen)
        self.assertEqual(afval_cat, CAT_3)
        self.assertNotEqual(afval_cat, CAT_1)

    def test_wb1_uit_gss1_plus_ethanol_vouwt_uit_met_terugval_en_zzs(self):
        szw_index = _maak_szw_index_test()
        opgeslagen_mengsels = {
            "mengsel:gss1": {
                "sleutel": "mengsel:gss1",
                "productnaam": "GSS1",
                "type_product": "mengsel",
                "componenten_json": [
                    {
                        "naam": "guanidiniumthiocyanaat",
                        "cas_nummer": "593-84-0",
                        "concentratie_max_pct": 60.0,
                        "h_zinnen": ["H302", "H312", "H332", "H314"],
                        "is_cmr": False,
                        "is_zzs": False,
                    },
                    {
                        "naam": "Triton X-100",
                        "cas_nummer": "9002-93-1",
                        "concentratie_max_pct": 4.0,
                        "h_zinnen": ["H302", "H315", "H318", "H410"],
                        "is_cmr": False,
                        "is_zzs": True,
                    },
                    {
                        "naam": "Tris-HCl",
                        "cas_nummer": "1185-53-1",
                        "concentratie_max_pct": 0.8,
                        "h_zinnen": ["H315", "H319"],
                        "is_cmr": False,
                        "is_zzs": False,
                    },
                    {
                        "naam": "EDTA",
                        "cas_nummer": "60-00-4",
                        "concentratie_max_pct": 0.4,
                        "h_zinnen": ["H319"],
                        "is_cmr": False,
                        "is_zzs": False,
                    },
                ],
            }
        }

        wb1_items = [
            {"type": "mengsel", "sleutel": "mengsel:gss1", "naam": "GSS1", "aandeel_pct": 50.0},
            {
                "type": "stof",
                "naam": "ethanol",
                "cas_nummer": "64-17-5",
                "concentratie_max_pct": 48.0,
                "h_zinnen": ["H225", "H319"],
                "is_cmr": True,
                "is_zzs": False,
            },
        ]

        uitgevouwen = vouw_mengsel_componenten_uit(wb1_items, opgeslagen_mengsels)
        op_naam = {c["naam"]: c for c in uitgevouwen}

        self.assertAlmostEqual(op_naam["guanidiniumthiocyanaat"]["concentratie_max_pct"], 30.0)
        self.assertEqual(op_naam["guanidiniumthiocyanaat"]["bron_mengsel"], "GSS1 (50%)")

        self.assertAlmostEqual(op_naam["Triton X-100"]["concentratie_max_pct"], 2.0)
        self.assertTrue(op_naam["Triton X-100"]["is_zzs"])
        self.assertEqual(op_naam["Triton X-100"]["bron_mengsel"], "GSS1 (50%)")

        self.assertAlmostEqual(op_naam["Tris-HCl"]["concentratie_max_pct"], 0.4)
        self.assertAlmostEqual(op_naam["EDTA"]["concentratie_max_pct"], 0.2)
        self.assertAlmostEqual(op_naam["ethanol"]["concentratie_max_pct"], 48.0)
        self.assertIsNone(op_naam["ethanol"]["bron_mengsel"])

        # CLP-drempels voor WB1: Triton X-100 (2.0%) valt terug van H318 naar H319, H225/H319 van ethanol actief
        res = bereken_mengsel_h_zinnen_met_drempels(uitgevouwen)
        self.assertIn("H225", res["actieve_h_zinnen"])
        self.assertIn("H319", res["actieve_h_zinnen"])
        self.assertNotIn("H318", res["actieve_h_zinnen"])
        self.assertTrue(any("ZZS" in w and "Triton X-100" in w for w in res["waarschuwingen"]))

        # SZW-CMR actief via 48% ethanol
        szw_wb1 = heeft_szw_cmr_boven_drempel(uitgevouwen, szw_index, drempel_pct=0.1)
        self.assertTrue(szw_wb1["is_szw_cmr"])

    def test_overlap_optelling_en_recursie_beveiliging(self):
        mengsels = {
            "mengsel:m1": {
                "sleutel": "mengsel:m1",
                "productnaam": "Mix 1",
                "componenten_json": [
                    {
                        "naam": "ethanol",
                        "cas_nummer": "64-17-5",
                        "concentratie_max_pct": 80.0,
                        "h_zinnen": ["H225"],
                        "is_cmr": False,
                        "is_zzs": False,
                    }
                ],
            },
            "mengsel:m2": {
                "sleutel": "mengsel:m2",
                "productnaam": "Mix 2",
                "componenten_json": [
                    {
                        "naam": "Ethanol",
                        "cas_nummer": "64-17-5",
                        "concentratie_max_pct": 90.0,
                        "h_zinnen": ["H319"],
                        "is_cmr": True,
                        "is_zzs": True,
                    }
                ],
            },
        }
        # 80%*80% = 64% + 90%*60% = 54% -> 118% afgetopt op 100.0%
        items = [
            {"type": "mengsel", "sleutel": "mengsel:m1", "naam": "Mix 1", "aandeel_pct": 80.0},
            {"type": "mengsel", "sleutel": "mengsel:m2", "naam": "Mix 2", "aandeel_pct": 60.0},
            # Zelfverwijzing moet veilig worden genegeerd
            {"type": "mengsel", "sleutel": "mengsel:nieuw", "naam": "Nieuw", "aandeel_pct": 50.0},
        ]
        uitgevouwen = vouw_mengsel_componenten_uit(items, mengsels, eigen_sleutel="mengsel:nieuw")
        self.assertEqual(len(uitgevouwen), 1)
        self.assertEqual(uitgevouwen[0]["concentratie_max_pct"], 100.0)
        self.assertEqual(set(uitgevouwen[0]["h_zinnen"]), {"H225", "H319"})
        self.assertTrue(uitgevouwen[0]["is_cmr"])
        self.assertTrue(uitgevouwen[0]["is_zzs"])
        self.assertIn("Mix 1 (80%)", uitgevouwen[0]["bron_mengsel"])
        self.assertIn("Mix 2 (60%)", uitgevouwen[0]["bron_mengsel"])

    def test_concentratie_beveiliging_max_bij_uitsplitsen(self):
        # ethanol staat al in protocolselectie (standaard 100%) -> 48% uit Wash buffer 1 mag niet naar beneden overschrijven
        state = {"gekozen_stoffen_select": ["ethanol"], "conc_ethanol": 100.0}
        veilig_pct, hogere_behouden = bepaal_veilige_uitsplits_concentratie("ethanol", 48.0, state)
        self.assertEqual(veilig_pct, 100.0)
        self.assertTrue(hogere_behouden)

        # Nieuwe stof die nog niet in selectie staat krijgt gewoon het mengselpercentage (48%)
        veilig_nieuw, hogere_nieuw = bepaal_veilige_uitsplits_concentratie("guanidiniumthiocyanaat", 30.0, state)
        self.assertEqual(veilig_nieuw, 30.0)
        self.assertFalse(hogere_nieuw)

    def test_extra_h_zinnen_parsing_merge_en_ongeldige_invoer(self):
        geldig, ongeldig = parse_extra_h_zinnen("h314, H318, H314, onzin_code, 123")
        self.assertEqual(geldig, ["H314", "H318"])
        self.assertEqual(ongeldig, ["onzin_code", "123"])

        res = bereken_mengsel_h_zinnen_met_drempels(
            [{"naam": "waterige buffer", "concentratie_max_pct": 10.0, "h_zinnen": []}],
            extra_h_zinnen="h314, H318, H314, H350, ongeldig!",
            extreme_ph=True,
        )
        self.assertIn("H314", res["actieve_h_zinnen"])
        self.assertIn("H318", res["actieve_h_zinnen"])
        self.assertIn("H350", res["actieve_h_zinnen"])
        self.assertEqual(res["ongeldige_extra_h_zinnen"], ["ongeldig!"])
        self.assertTrue(check_cmr_status(res["actieve_h_zinnen"], ""))
        self.assertTrue(any("Extreme pH" in w and "H314" in w for w in res["waarschuwingen"]))

    def test_handmatige_overrides_geforceerd_en_uitgesloten_fysisch(self):
        # 1) Gefilterde H319 (0.16% Tris-HCl) toch meenemen via geforceerd_actieve_h_zinnen
        comps_tris = [
            {"naam": "Tris-HCl", "concentratie_max_pct": 0.16, "h_zinnen": ["H319"]},
        ]
        res_zonder = bereken_mengsel_h_zinnen_met_drempels(comps_tris)
        self.assertNotIn("H319", res_zonder["actieve_h_zinnen"])

        res_met_override = bereken_mengsel_h_zinnen_met_drempels(
            comps_tris,
            geforceerd_actieve_h_zinnen={"H319"},
        )
        self.assertIn("H319", res_met_override["actieve_h_zinnen"])

        # 2) Fysische H225 bij verdunde 2% ethanol standaard actief, maar uit te vinken; H350 mag NIET uitgevinkt worden
        comps_mix = [
            {"naam": "ethanol", "concentratie_max_pct": 2.0, "h_zinnen": ["H225"]},
            {"naam": "carcinogeen_x", "concentratie_max_pct": 0.5, "h_zinnen": ["H350"]},
        ]
        res_standaard = bereken_mengsel_h_zinnen_met_drempels(comps_mix)
        self.assertIn("H225", res_standaard["fysische_h_zinnen"])
        self.assertIn("H225", res_standaard["actieve_h_zinnen"])
        self.assertIn("H350", res_standaard["actieve_h_zinnen"])

        res_uitgevinkt = bereken_mengsel_h_zinnen_met_drempels(
            comps_mix,
            uitgesloten_h_zinnen={"H225", "H350"},
        )
        self.assertNotIn("H225", res_uitgevinkt["actieve_h_zinnen"])
        self.assertIn("H225", res_uitgevinkt["fysische_h_zinnen"])
        self.assertIn("H350", res_uitgevinkt["actieve_h_zinnen"])
        self.assertTrue(any("H225 handmatig uitgevinkt" in w for w in res_uitgevinkt["waarschuwingen"]))

    def test_gss1_zzs_waarschuwing_en_standaard_aanvinken_bij_uitsplitsen(self):
        comp_triton = {
            "naam": "Triton X-100",
            "cas_nummer": "9002-93-1",
            "concentratie_max_pct": 4.0,
            "h_zinnen": [],  # Zelfs zonder EUH-code moet is_zzs=True waarschuwen en aangevinkt blijven
            "is_cmr": False,
            "is_zzs": True,
        }
        comp_spoor = {
            "naam": "EDTA",
            "cas_nummer": "60-00-4",
            "concentratie_max_pct": 0.02,
            "h_zinnen": ["H319"],
            "is_cmr": False,
            "is_zzs": False,
        }
        res = bereken_mengsel_h_zinnen_met_drempels([comp_triton, comp_spoor])
        self.assertTrue(any("ZZS" in w and "Triton X-100" in w for w in res["waarschuwingen"]))

        actieve_namen = res["componenten_met_actieve_gevaren"]
        self.assertTrue(is_component_standaard_aangevinkt_bij_uitsplitsen(comp_triton, actieve_namen))
        self.assertFalse(is_component_standaard_aangevinkt_bij_uitsplitsen(comp_spoor, actieve_namen))

    def test_afval_uitzondering_onder_1_procent_voor_cat6_cat5_en_cmr_zzs(self):
        # Cat. 6 onder 1% (0.2% natriumazide) telt wél mee
        cat_azide, _ = bepaal_mengsel_afvalcategorie(
            "Buffer met azide",
            [],
            [
                {"naam": "natriumazide", "cas_nummer": "26628-22-8", "concentratie_max_pct": 0.2, "h_zinnen": ["H300"]},
                {"naam": "ethanol", "cas_nummer": "64-17-5", "concentratie_max_pct": 20.0, "h_zinnen": ["H225"]},
            ],
        )
        self.assertEqual(cat_azide, CAT_6)

        # Cat. 5 (zwaar metaal) onder 1% (0.2% kwikchloride) telt wél mee
        cat_metaal, _ = bepaal_mengsel_afvalcategorie(
            "Buffer met zwaar metaal",
            [],
            [
                {"naam": "kwikchloride", "cas_nummer": "", "concentratie_max_pct": 0.2, "h_zinnen": ["H300"]},
                {"naam": "ethanol", "cas_nummer": "64-17-5", "concentratie_max_pct": 20.0, "h_zinnen": ["H225"]},
            ],
        )
        self.assertEqual(cat_metaal, CAT_5)

        # CMR/ZZS >= 0.1% onder 1% (0.2% ZZS-component) telt wél mee
        cat_zzs, _ = bepaal_mengsel_afvalcategorie(
            "Waterige ZZS buffer",
            [],
            [
                {
                    "naam": "Triton X-100",
                    "cas_nummer": "",
                    "concentratie_max_pct": 0.2,
                    "h_zinnen": ["H225"],
                    "is_zzs": True,
                }
            ],
        )
        self.assertEqual(cat_zzs, CAT_3)

    def test_clp_terugval_h314_h360_h350_additiviteit_en_szw_drempel(self):
        # H314-terugval: 2% -> H315+H319, 4% -> H315+H318, 6% -> H314
        r2 = bereken_mengsel_h_zinnen_met_drempels([{"naam": "zuur", "concentratie_max_pct": 2.0, "h_zinnen": ["H314"]}])
        self.assertEqual(set(r2["actieve_h_zinnen"]), {"H315", "H319"})

        r4 = bereken_mengsel_h_zinnen_met_drempels([{"naam": "zuur", "concentratie_max_pct": 4.0, "h_zinnen": ["H314"]}])
        self.assertEqual(set(r4["actieve_h_zinnen"]), {"H315", "H318"})

        r6 = bereken_mengsel_h_zinnen_met_drempels([{"naam": "zuur", "concentratie_max_pct": 6.0, "h_zinnen": ["H314"]}])
        self.assertEqual(set(r6["actieve_h_zinnen"]), {"H314"})

        # H360 op 0.2% -> gefilterd + SVHC/NL-praktijkdrempel waarschuwing
        r_h360 = bereken_mengsel_h_zinnen_met_drempels([{"naam": "boorzuur", "concentratie_max_pct": 0.2, "h_zinnen": ["H360FD"]}])
        self.assertNotIn("H360FD", r_h360["actieve_h_zinnen"])
        self.assertTrue(any("0,1%" in w and "boorzuur" in w for w in r_h360["waarschuwingen"]))

        # H350 op 0.1% -> direct actief
        r_h350 = bereken_mengsel_h_zinnen_met_drempels([{"naam": "formaldehyde", "concentratie_max_pct": 0.1, "h_zinnen": ["H350"]}])
        self.assertIn("H350", r_h350["actieve_h_zinnen"])

        # Additiviteit: 6% + 6% H315 -> H315 actief + additiviteitsmelding
        r_add = bereken_mengsel_h_zinnen_met_drempels(
            [
                {"naam": "stof_a", "concentratie_max_pct": 6.0, "h_zinnen": ["H315"]},
                {"naam": "stof_b", "concentratie_max_pct": 6.0, "h_zinnen": ["H315"]},
            ]
        )
        self.assertIn("H315", r_add["actieve_h_zinnen"])
        self.assertTrue(any("Additiviteit" in w and "H315" in w for w in r_add["waarschuwingen"]))

        # SZW-CMR onder < 0.1% triggert geen alert; >= 0.1% wél
        szw_index = _maak_szw_index_test()
        szw_laag = heeft_szw_cmr_boven_drempel(
            [{"naam": "ethanol", "cas_nummer": "64-17-5", "concentratie_max_pct": 0.05}],
            szw_index,
        )
        self.assertFalse(szw_laag["is_szw_cmr"])

    def test_eigen_buffer_zonder_pdf_en_nlp_herkenning_korte_namen(self):
        # 1) Opslag & herladen met pdf_pad = None crasht niet
        opgeslagen_payloads = []

        class _FakeTable:
            def upsert(self, payload, on_conflict=None):
                opgeslagen_payloads.append(payload)
                return self

            def execute(self):
                return SimpleNamespace(data=opgeslagen_payloads)

        class _FakeSupabase:
            def table(self, _name):
                return _FakeTable()

        sleutel = maak_mengsel_sleutel("WB1")
        payload = sla_msds_op(
            _FakeSupabase(),
            sleutel,
            {
                "productnaam": "WB1",
                "type_product": "mengsel",
                "cas_nummer": None,
                "h_zinnen_sds": ["H225", "H319", "EUH430"],
                "leverancier": "Eigen labbuffer / recept",
                "synoniemen": "Wash buffer 1",
                "pdf_pad": None,
                "componenten_json": [
                    {
                        "naam": "Triton X-100",
                        "cas_nummer": "9002-93-1",
                        "concentratie_max_pct": 2.0,
                        "h_zinnen": ["H318"],
                        "is_zzs": True,
                        "bron_mengsel": "GSS1 (50%)",
                    }
                ],
            },
            pdf_bytes=None,
        )
        self.assertIsNone(payload.get("pdf_pad"))
        self.assertIn("EUH430", payload["h_zinnen_sds"])

        res_herladen = sds_rij_naar_analyse_resultaat(payload)
        self.assertEqual(res_herladen.productnaam, "WB1")
        self.assertEqual(len(res_herladen.componenten), 1)
        self.assertTrue(res_herladen.componenten[0].is_zzs)
        self.assertEqual(res_herladen.componenten[0].bron_mengsel, "GSS1 (50%)")

        # 2) NLP herkent WB1, WB2, GSS1 en Binding buffer met strikte woordgrenzen
        bib = {
            "mengsels": {
                "mengsel:wb1": {"sleutel": "mengsel:wb1", "productnaam": "WB1", "synoniemen": "Wash buffer 1"},
                "mengsel:wb2": {"sleutel": "mengsel:wb2", "productnaam": "WB2", "synoniemen": ""},
                "mengsel:gss1": {"sleutel": "mengsel:gss1", "productnaam": "GSS1", "synoniemen": ""},
                "mengsel:binding-buffer": {
                    "sleutel": "mengsel:binding-buffer",
                    "productnaam": "Binding buffer",
                    "synoniemen": "",
                },
            },
            "zuivere_stoffen": {},
            "zuivere_synoniemen": [],
        }
        df_leeg = pd.DataFrame(columns=["SORTEERNAAM NL", "SORTEERNAAM EN", "CAS-NUMMER", "H-ZINNEN (TEKST)", "CMR"])
        tekst = "Lyse in GSS1, add Binding buffer, then wash with WB1 and WB2 (not XWB1X)."
        _stoffen, herkende_mengsels = vind_stoffen_in_tekst(
            tekst,
            df_leeg,
            msds_bibliotheek=bib,
            return_mengsels=True,
        )
        herkende_namen = {m["productnaam"] for m in herkende_mengsels}
        self.assertEqual(herkende_namen, {"GSS1", "Binding buffer", "WB1", "WB2"})

    def test_verrijk_componenten_met_msds_h_zinnen_voor_ethanol(self):
        bib = {
            "zuivere_stoffen": {
                "64-17-5": {
                    "cas_nummer": "64-17-5",
                    "type_product": "zuivere_stof",
                    "h_zinnen_sds": "H225, H319",
                }
            },
            "mengsels": {},
        }
        comps = [
            {
                "naam": "ethanol",
                "cas_nummer": "64-17-5",
                "concentratie_max_pct": 60.6,
                "h_zinnen": ["H225"],
                "is_cmr": False,
                "is_zzs": False,
            },
            {
                "naam": "onbekend_zout",
                "cas_nummer": "-",
                "concentratie_max_pct": 1.0,
                "h_zinnen": [],
                "is_cmr": False,
                "is_zzs": False,
            },
        ]

        verrijkt = verrijk_componenten_met_msds_h_zinnen(comps, bib)
        self.assertEqual(verrijkt[0]["h_zinnen"], ["H225", "H319"])
        self.assertTrue(verrijkt[0]["sds_verrijkt"])
        self.assertEqual(verrijkt[0]["h_zinnen_bron"], "SOFOS + SDS")
        self.assertEqual(verrijkt[1]["h_zinnen"], [])

    def test_wb2_en_wb1_erven_automatisch_h319_uit_zuivere_stof_sds(self):
        bib = {
            "zuivere_stoffen": {
                "64-17-5": {
                    "cas_nummer": "64-17-5",
                    "type_product": "zuivere_stof",
                    "h_zinnen_sds": "H225, H319",
                }
            },
            "mengsels": {
                "mengsel:gss1": {
                    "sleutel": "mengsel:gss1",
                    "productnaam": "GSS1",
                    "type_product": "mengsel",
                    "componenten_json": [
                        {
                            "naam": "guanidiniumthiocyanaat",
                            "cas_nummer": "593-84-0",
                            "concentratie_max_pct": 60.0,
                            "h_zinnen": ["H302", "H314"],
                        }
                    ],
                }
            },
        }

        # WB2: ethanol heeft in SOFOS alleen H225, maar erft H319 uit msds_gegevens
        wb2_comps = vouw_mengsel_componenten_uit(
            [
                {
                    "type": "stof",
                    "naam": "ethanol",
                    "cas_nummer": "64-17-5",
                    "concentratie_max_pct": 60.6,
                    "h_zinnen": ["H225"],
                }
            ],
            bib["mengsels"],
        )
        wb2_verrijkt = verrijk_componenten_met_msds_h_zinnen(wb2_comps, bib)
        wb2_res = bereken_mengsel_h_zinnen_met_drempels(wb2_verrijkt)
        self.assertIn("H225", wb2_res["actieve_h_zinnen"])
        self.assertIn("H319", wb2_res["actieve_h_zinnen"])

        # WB1: GSS1 (50%) + ethanol (48%, alleen H225 in SOFOS) -> erft ook H319
        wb1_comps = vouw_mengsel_componenten_uit(
            [
                {"type": "mengsel", "sleutel": "mengsel:gss1", "naam": "GSS1", "aandeel_pct": 50.0},
                {
                    "type": "stof",
                    "naam": "ethanol",
                    "cas_nummer": "64-17-5",
                    "concentratie_max_pct": 48.0,
                    "h_zinnen": ["H225"],
                },
            ],
            bib["mengsels"],
        )
        wb1_verrijkt = verrijk_componenten_met_msds_h_zinnen(wb1_comps, bib)
        wb1_res = bereken_mengsel_h_zinnen_met_drempels(wb1_verrijkt)
        self.assertIn("H225", wb1_res["actieve_h_zinnen"])
        self.assertIn("H319", wb1_res["actieve_h_zinnen"])

    def test_uitsplitsen_wb1_naast_losse_ethanol_behoudt_100pct_h319_dampdruk_en_vlampunt(self):
        # Simuleer losse ethanol al in sessie (100%, 59.0 hPa, 12.0 °C, H225+H319 via zuivere-stof-SDS)
        state = {
            "gekozen_stoffen_select": ["ethanol"],
            "conc_ethanol": 100.0,
            "damp_ethanol": 59.0,
            "vlampunt_ethanol": 12.0,
        }
        veilig_pct, hogere_behouden = bepaal_veilige_uitsplits_concentratie("ethanol", 48.0, state)
        self.assertEqual(veilig_pct, 100.0)
        self.assertTrue(hogere_behouden)

        # Unie van SOFOS (H225) ∪ zuivere-stof-SDS (H225, H319) ∪ WB1-component (H225) behoudt H319
        unie_h = combineer_h_zinnen_unie("H225", "H225, H319", ["H225"])
        self.assertEqual(unie_h, ["H225", "H319"])

        # Dampdruk (59.0 hPa) en vlampunt (12.0 °C) blijven intact wanneer WB1 zelf None heeft
        self.assertEqual(state["damp_ethanol"], 59.0)
        self.assertEqual(state["vlampunt_ethanol"], 12.0)

    def test_geheel_mengsel_verrijking_haalt_uitgevinkte_h225_niet_terug_en_raakt_pdf_sds_niet_aan(self):
        bib = {
            "zuivere_stoffen": {
                "64-17-5": {
                    "cas_nummer": "64-17-5",
                    "type_product": "zuivere_stof",
                    "h_zinnen_sds": "H225, H319",
                }
            },
            "mengsels": {},
        }
        # 1) Verdunde eigen buffer (pdf_pad=None) waar gebruiker H225 bewust had uitgevinkt:
        #    H319 (niet-fysisch, boven 10% drempel bij 15% ethanol) wordt wel verrijkt, H225 blijft uit!
        h_eigen = verrijk_mengsel_h_zinnen_voor_geheel(
            opgeslagen_h_zinnen=[],
            componenten=[
                {"naam": "ethanol", "cas_nummer": "64-17-5", "concentratie_max_pct": 15.0, "h_zinnen": ["H225"]}
            ],
            msds_bibliotheek=bib,
            pdf_pad=None,
        )
        self.assertIn("H319", h_eigen)
        self.assertNotIn("H225", h_eigen)

        # 2) Commercieel leveranciers-SDS-mengsel (pdf_pad gevuld) blijft volledig ongemoeid
        h_commercieel = verrijk_mengsel_h_zinnen_voor_geheel(
            opgeslagen_h_zinnen=["H225"],
            componenten=[
                {"naam": "ethanol", "cas_nummer": "64-17-5", "concentratie_max_pct": 60.0, "h_zinnen": ["H225"]}
            ],
            msds_bibliotheek=bib,
            pdf_pad="mengsel_commercieel.pdf",
        )
        self.assertEqual(h_commercieel, ["H225"])


if __name__ == "__main__":
    unittest.main()
