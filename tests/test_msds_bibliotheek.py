import os
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import pandas as pd

from modules import afval
from modules.msds_bibliotheek import (
    MSDS_BUCKET,
    MSDS_TABEL,
    bouw_mengsel_regex,
    download_msds_pdf,
    is_geldig_cas,
    is_sofos_mengsel_of_kit,
    laad_msds_bibliotheek,
    maak_mengsel_sleutel,
    maak_pdf_pad,
    maak_zuivere_stof_sleutel,
    normaliseer_mengsel_zoekterm,
    parse_synoniemen,
    sds_rij_naar_analyse_resultaat,
    sla_msds_op,
    sorteer_mengsel_kandidaten,
    strip_merk_prefix,
    vind_synoniem_conflicten,
    werk_synoniemen_bij,
    wis_msds_bibliotheek_cache,
    zoek_bibliotheek_match_voor_stof,
)
from modules.msds_reader import SdsAnalyseResultaat, analyseer_sds_pdf
from modules.nlp import vind_stoffen_in_tekst
from modules.ui.tab_protocol import bouw_som_rekenpercentages_melding


class _FakeQuery:
    def __init__(self, rijen: list[dict], ops: list[dict]):
        self._rijen = rijen
        self._ops = ops
        self._eq_filters: dict[str, str] = {}
        self._range_bounds: tuple[int, int] | None = None
        self._action = "select"
        self._payload = None
        self._on_conflict = None

    def select(self, _cols="*"):
        self._action = "select"
        return self

    def range(self, start: int, end: int):
        self._range_bounds = (start, end)
        return self

    def upsert(self, payload: dict, on_conflict: str | None = None):
        self._action = "upsert"
        self._payload = dict(payload)
        self._on_conflict = on_conflict
        return self

    def update(self, payload: dict):
        self._action = "update"
        self._payload = dict(payload)
        return self

    def eq(self, col: str, val):
        self._eq_filters[col] = val
        return self

    def execute(self):
        if self._action == "select":
            if self._range_bounds:
                start, end = self._range_bounds
                data = [dict(r) for r in self._rijen[start : end + 1]]
            else:
                data = [dict(r) for r in self._rijen]
            return SimpleNamespace(data=data)

        if self._action == "upsert":
            self._ops.append(
                {
                    "action": "upsert",
                    "on_conflict": self._on_conflict,
                    "payload": dict(self._payload),
                }
            )
            bestaand = next(
                (r for r in self._rijen if r.get("sleutel") == self._payload.get("sleutel")),
                None,
            )
            if bestaand is not None:
                bestaand.update(self._payload)
            else:
                self._rijen.append(dict(self._payload))
            return SimpleNamespace(data=[dict(self._payload)])

        if self._action == "update":
            self._ops.append(
                {
                    "action": "update",
                    "filters": dict(self._eq_filters),
                    "payload": dict(self._payload),
                }
            )
            for rij in self._rijen:
                if all(rij.get(k) == v for k, v in self._eq_filters.items()):
                    rij.update(self._payload)
            return SimpleNamespace(data=[])

        return SimpleNamespace(data=[])


class _FakeStorageBucket:
    def __init__(self, files: dict[str, bytes], uploads: list[dict]):
        self._files = files
        self._uploads = uploads

    def upload(self, path: str, data: bytes, file_options: dict | None = None):
        self._uploads.append(
            {
                "path": path,
                "data": data,
                "file_options": dict(file_options or {}),
            }
        )
        self._files[path] = bytes(data)
        return {"path": path}

    def download(self, path: str) -> bytes:
        if path not in self._files:
            raise FileNotFoundError(path)
        return self._files[path]


class _FakeStorage:
    def __init__(self, files: dict[str, bytes], uploads: list[dict]):
        self._files = files
        self._uploads = uploads

    def from_(self, bucket: str):
        assert bucket == MSDS_BUCKET
        return _FakeStorageBucket(self._files, self._uploads)


class _FakeSupabase:
    def __init__(self, initial_rows: list[dict] | None = None):
        self.rijen: list[dict] = list(initial_rows or [])
        self.ops: list[dict] = []
        self.files: dict[str, bytes] = {}
        self.uploads: list[dict] = []
        self.storage = _FakeStorage(self.files, self.uploads)

    def table(self, naam: str):
        assert naam == MSDS_TABEL
        return _FakeQuery(self.rijen, self.ops)


class TestMerkstripNormalisatieEnSleutels(unittest.TestCase):
    def test_strip_merk_prefix(self):
        self.assertEqual(
            strip_merk_prefix("ROTI®-Phenol/Chloroform/Isoamyl alcohol"),
            "Phenol/Chloroform/Isoamyl alcohol",
        )
        self.assertEqual(
            strip_merk_prefix("UltraPure™ Phenol:Chloroform"),
            "Phenol:Chloroform",
        )
        self.assertEqual(strip_merk_prefix("Sigma© - Aceton"), "Aceton")
        self.assertEqual(strip_merk_prefix("Ethanol"), "Ethanol")

    def test_normaliseer_mengsel_zoekterm_trekt_scheidingstekens_en_alcohol_gelijk(self):
        self.assertEqual(
            normaliseer_mengsel_zoekterm("Phenol / Chloroform / Isoamyl alcohol"),
            "phenol/chloroform/isoamylalcohol",
        )
        self.assertEqual(
            normaliseer_mengsel_zoekterm("phenol:chloroform:isoamylalcohol"),
            "phenol/chloroform/isoamylalcohol",
        )
        self.assertEqual(
            normaliseer_mengsel_zoekterm("Phenol-Chloroform-Isoamyl alcohol"),
            "phenol/chloroform/isoamylalcohol",
        )

    def test_sleutels_en_pdf_pad(self):
        self.assertEqual(maak_zuivere_stof_sleutel(" 67-64-1 "), "cas:67-64-1")
        self.assertIsNone(maak_zuivere_stof_sleutel("00-00-0"))
        self.assertIsNone(maak_zuivere_stof_sleutel("000-00-0"))
        self.assertIsNone(maak_zuivere_stof_sleutel("Onbekend"))

        sleutel = maak_mengsel_sleutel("ROTI®-Phenol/Chloroform/Isoamyl alcohol", "Carl Roth", "A156")
        self.assertEqual(sleutel, "mengsel:phenol-chloroform-isoamyl-alcohol|carl-roth")
        self.assertEqual(maak_pdf_pad("cas:67-64-1"), "cas_67-64-1.pdf")
        self.assertEqual(
            maak_pdf_pad("mengsel:phenol-chloroform-isoamyl-alcohol|carl-roth"),
            "mengsel_phenol-chloroform-isoamyl-alcohol_carl-roth.pdf",
        )

        # Fallback op catalogusnummer als leverancier ontbreekt
        self.assertEqual(
            maak_mengsel_sleutel("UltraPure™ Phenol:Chloroform", None, "15593-031"),
            "mengsel:phenol-chloroform|15593-031",
        )


class TestSupabaseBibliotheekActies(unittest.TestCase):
    def setUp(self):
        wis_msds_bibliotheek_cache()

    def test_upsert_en_pdf_upload_voor_zuivere_stof_en_mengsel(self):
        sb = _FakeSupabase()

        # 1) Zuivere stof
        res_zuiver = sla_msds_op(
            sb,
            "cas:64-17-5",
            {
                "cas_nummer": "64-17-5",
                "productnaam": "Ethanol",
                "type_product": "zuivere_stof",
                "dampspanning_hpa": 57.3,
                "is_vast": False,
                "vlampunt_c": 12.0,
                "h_zinnen_sds": ["H225", "H319"],
                "leverancier": "Carl Roth",
                "revisiedatum": "2025-10-01",
                "synoniemen": "EtOH, absolute alcohol, EtOH",
            },
            pdf_bytes=b"%PDF-1.4 ethanol",
        )
        self.assertEqual(res_zuiver["pdf_pad"], "cas_64-17-5.pdf")
        self.assertEqual(res_zuiver["synoniemen"], "EtOH, absolute alcohol")
        self.assertEqual(sb.uploads[-1]["file_options"], {"content-type": "application/pdf", "upsert": "true"})
        self.assertEqual(sb.ops[-1]["on_conflict"], "sleutel")
        self.assertEqual(download_msds_pdf(sb, "cas_64-17-5.pdf"), b"%PDF-1.4 ethanol")

        # 2) Mengsel
        componenten = [
            {
                "naam": "Phenol",
                "cas_nummer": "108-95-2",
                "concentratie_tekst": ">= 30 - < 50%",
                "concentratie_pct": 50.0,
                "h_zinnen": ["H301", "H314", "H341"],
            },
            {
                "naam": "Trichloromethane",
                "cas_nummer": "67-66-3",
                "concentratie_tekst": ">= 30 - < 50%",
                "concentratie_pct": 50.0,
                "h_zinnen": ["H302", "H351", "H361d"],
            },
        ]
        sleutel_mix = maak_mengsel_sleutel("ROTI®-Phenol/Chloroform/Isoamyl alcohol", "Carl Roth")
        res_mix = sla_msds_op(
            sb,
            sleutel_mix,
            {
                "cas_nummer": None,
                "productnaam": "ROTI®-Phenol/Chloroform/Isoamyl alcohol",
                "catalogusnummer": "A156",
                "type_product": "mengsel",
                "dampspanning_hpa": None,
                "is_vast": False,
                "vlampunt_c": None,
                "h_zinnen_sds": ["H301", "H314", "H351"],
                "h_zinnen_afgeleid_uit_tekst": True,
                "componenten_json": componenten,
                "leverancier": "Carl Roth",
                "revisiedatum": "2025-12-19",
                "synoniemen": ["Phenol/Chloroform/Isoamyl alcohol", "SEVAG"],
            },
            pdf_bytes=b"%PDF-1.4 pci",
        )
        self.assertEqual(res_mix["sleutel"], sleutel_mix)
        self.assertIsNone(res_mix["cas_nummer"])
        self.assertEqual(res_mix["componenten_json"], componenten)
        self.assertEqual(sb.uploads[-1]["path"], "mengsel_phenol-chloroform-isoamyl-alcohol_carl-roth.pdf")
        self.assertEqual(sb.uploads[-1]["file_options"], {"content-type": "application/pdf", "upsert": "true"})

        # Laad bibliotheek en verifieer lookup
        bib = laad_msds_bibliotheek(sb)
        self.assertIn("64-17-5", bib["zuivere_stoffen"])
        self.assertIn(sleutel_mix, bib["mengsels"])
        self.assertIn("phenol/chloroform/isoamylalcohol", bib["mengsels_op_naam"])
        self.assertIn("sevag", bib["mengsels_op_naam"])

        # Conversie terug naar SdsAnalyseResultaat voor controlescherm
        parsed_back = sds_rij_naar_analyse_resultaat(bib["mengsels"][sleutel_mix])
        self.assertEqual(parsed_back.productnaam, "ROTI®-Phenol/Chloroform/Isoamyl alcohol")
        self.assertTrue(parsed_back.h_zinnen_afgeleid_uit_tekst)
        self.assertEqual(len(parsed_back.componenten), 2)

    def test_werk_synoniemen_bij_behoudt_bestaande_velden_en_pdf_pad(self):
        sb = _FakeSupabase(
            initial_rows=[
                {
                    "sleutel": "mengsel:phenol-chloroform-isoamyl-alcohol|carl-roth",
                    "cas_nummer": None,
                    "productnaam": "ROTI®-Phenol/Chloroform/Isoamyl alcohol",
                    "type_product": "mengsel",
                    "dampspanning_hpa": 210.0,
                    "is_vast": False,
                    "pdf_pad": "mengsel_phenol-chloroform-isoamyl-alcohol_carl-roth.pdf",
                    "componenten_json": [{"naam": "Phenol", "cas_nummer": "108-95-2", "concentratie_pct": 50.0}],
                    "synoniemen": "Phenol/Chloroform/Isoamyl alcohol",
                }
            ]
        )

        nieuw = werk_synoniemen_bij(
            sb,
            "mengsel:phenol-chloroform-isoamyl-alcohol|carl-roth",
            "Phenol/Chloroform/Isoamyl alcohol, SEVAG, PCI",
        )
        self.assertEqual(nieuw, "Phenol/Chloroform/Isoamyl alcohol, SEVAG, PCI")
        opgeslagen = sb.rijen[0]
        self.assertEqual(opgeslagen["pdf_pad"], "mengsel_phenol-chloroform-isoamyl-alcohol_carl-roth.pdf")
        self.assertEqual(opgeslagen["dampspanning_hpa"], 210.0)
        self.assertEqual(len(opgeslagen["componenten_json"]), 1)
        self.assertEqual(opgeslagen["synoniemen"], "Phenol/Chloroform/Isoamyl alcohol, SEVAG, PCI")

    def test_dummy_cas_geweigerd_voor_opslag_en_auto_invullen(self):
        sb = _FakeSupabase()
        for ongeldig in ("00-00-0", "000-00-0", "", None, "Onbekend"):
            with self.subTest(cas=ongeldig):
                self.assertFalse(is_geldig_cas(ongeldig))
                with self.assertRaises(ValueError):
                    sla_msds_op(
                        sb,
                        f"cas:{ongeldig}",
                        {
                            "cas_nummer": ongeldig,
                            "productnaam": "Onbekend",
                            "type_product": "zuivere_stof",
                        },
                    )

        bib = {
            "zuivere_stoffen": {
                "108-95-2": {"sleutel": "cas:108-95-2", "dampspanning_hpa": 0.2},
            },
            "mengsels_op_naam": {},
        }
        self.assertIsNone(
            zoek_bibliotheek_match_voor_stof(
                bib,
                {"SORTEERNAAM NL": "Onbekende stof", "CAS-NUMMER": "00-00-0"},
                "Onbekende stof",
                "00-00-0",
            )
        )

    def test_sofos_kit_met_cas_fenol_krijgt_niet_automatisch_dampdruk_fenol(self):
        bib = {
            "zuivere_stoffen": {
                "108-95-2": {
                    "sleutel": "cas:108-95-2",
                    "cas_nummer": "108-95-2",
                    "productnaam": "Fenol",
                    "dampspanning_hpa": 0.47,
                    "type_product": "zuivere_stof",
                }
            },
            "mengsels_op_naam": {},
        }
        kit_rij = {
            "SORTEERNAAM NL": "RNeasy Plus Universal Tissue Mini kit",
            "CAS-NUMMER": "108-95-2",
            "IS MENGSEL": "Uitgevinkt",
        }
        self.assertTrue(is_sofos_mengsel_of_kit(kit_rij, "RNeasy Plus Universal Tissue Mini kit"))
        self.assertIsNone(
            zoek_bibliotheek_match_voor_stof(bib, kit_rij, "RNeasy Plus Universal Tissue Mini kit", "108-95-2")
        )

        # Zuivere stof fenol met hetzelfde CAS krijgt hem wél
        fenol_rij = {
            "SORTEERNAAM NL": "fenol",
            "CAS-NUMMER": "108-95-2",
            "IS MENGSEL": "Uitgevinkt",
        }
        match = zoek_bibliotheek_match_voor_stof(bib, fenol_rij, "fenol", "108-95-2")
        self.assertIsNotNone(match)
        self.assertEqual(match["dampspanning_hpa"], 0.47)


class TestMengselAfvalRegel(unittest.TestCase):
    def setUp(self):
        afval.bepaal_afvalcategorie.clear()
        afval.haal_pubchem_formule.clear()
        afval.haal_pubchem_cid.clear()
        afval.haal_pubchem_flash_point_json.clear()

    def test_phenol_chloroform_isoamyl_alcohol_wordt_cat4_met_reden_chloroform(self):
        formules = {
            "108-95-2": "C6H6O",    # Phenol -> Cat 3A
            "67-66-3": "CHCl3",     # Chloroform -> Cat 4
            "123-51-3": "C5H12O",   # Isoamyl alcohol -> Cat 3
        }
        with patch("modules.afval.haal_pubchem_formule", side_effect=lambda cas: formules.get(cas)):
            cat, reden = afval.bepaal_mengsel_afvalcategorie(
                "ROTI®-Phenol/Chloroform/Isoamyl alcohol",
                ["H301", "H314", "H351", "H361d"],
                [
                    {"naam": "Phenol", "cas_nummer": "108-95-2", "concentratie_pct": 50.0, "h_zinnen": ["H301", "H341"]},
                    {"naam": "Trichloromethane", "cas_nummer": "67-66-3", "concentratie_pct": 50.0, "h_zinnen": ["H302", "H351"]},
                    {"naam": "Isoamyl alcohol", "cas_nummer": "123-51-3", "concentratie_pct": 3.0, "h_zinnen": ["H226"]},
                ],
            )
        self.assertEqual(cat, afval.CAT_4)
        self.assertIn("Trichloromethane", reden)
        self.assertIn("67-66-3", reden)

    def test_halogeencomponent_onder_2_procent_blijft_cat3_of_3a(self):
        formules = {
            "67-68-5": "C2H6OS",  # DMSO -> Cat 3A
            "67-66-3": "CHCl3",   # Chloroform 0.5% -> Cat 4, maar < 2% grens!
        }
        with patch("modules.afval.haal_pubchem_formule", side_effect=lambda cas: formules.get(cas)), patch(
            "modules.afval.haal_pubchem_cid", return_value=None
        ):
            cat, reden = afval.bepaal_mengsel_afvalcategorie(
                "Organisch mengsel met spoor halogeen",
                ["H315", "H319"],
                [
                    {"naam": "Dimethylsulfoxide", "cas_nummer": "67-68-5", "concentratie_pct": 99.5, "h_zinnen": ["H315"]},
                    {"naam": "Chloroform", "cas_nummer": "67-66-3", "concentratie_pct": 0.5, "h_zinnen": ["H302", "H351"]},
                ],
                vlampunt_c=85.0,
            )
        self.assertEqual(cat, afval.CAT_3A)
        self.assertIn("2%", reden)

    def test_mengsel_met_h350_component_wordt_cat6(self):
        formules = {
            "64-17-5": "C2H6O",
            "50-00-0": "CH2O",
        }
        with patch("modules.afval.haal_pubchem_formule", side_effect=lambda cas: formules.get(cas)):
            cat, _reden = afval.bepaal_mengsel_afvalcategorie(
                "Formaldehyde oplossing",
                ["H302", "H317"],
                [
                    {"naam": "Ethanol", "cas_nummer": "64-17-5", "concentratie_pct": 10.0, "h_zinnen": ["H225"]},
                    {"naam": "Formaldehyde", "cas_nummer": "50-00-0", "concentratie_pct": 4.0, "h_zinnen": ["H350", "H341"]},
                ],
            )
        self.assertEqual(cat, afval.CAT_6)

    def test_mengsel_met_cat1_en_cat2_zonder_zwaardere_categorie_wordt_cat7(self):
        formules = {
            "7664-38-2": "H3O4P",   # Fosforzuur -> Cat 1
            "7681-52-9": "ClNaO",   # Natriumhypochloriet -> Cat 2
        }
        with patch("modules.afval.haal_pubchem_formule", side_effect=lambda cas: formules.get(cas)):
            cat, _reden = afval.bepaal_mengsel_afvalcategorie(
                "Zuur-base testmengsel",
                [],
                [
                    {"naam": "Fosforzuur", "cas_nummer": "7664-38-2", "concentratie_pct": 10.0, "h_zinnen": ["H314"]},
                    {"naam": "Natriumhypochloriet", "cas_nummer": "7681-52-9", "concentratie_pct": 5.0, "h_zinnen": ["H314"]},
                ],
            )
        self.assertEqual(cat, afval.CAT_7)


class TestProtocolScannerEnOntdubbeling(unittest.TestCase):
    def setUp(self):
        self.df_sofos = pd.DataFrame(
            [
                {
                    "SORTEERNAAM NL": "RNeasy Plus Universal Tissue Mini kit",
                    "CAS-NUMMER": "108-95-2",
                    "H-ZINNEN (TEKST)": "H301, H314",
                    "CMR": "Aangevinkt",
                    "IS MENGSEL": "Aangevinkt",
                },
                {
                    "SORTEERNAAM NL": "fenol",
                    "CAS-NUMMER": "108-95-2",
                    "H-ZINNEN (TEKST)": "H301, H311, H314, H331, H341, H373",
                    "CMR": "Aangevinkt",
                    "IS MENGSEL": "Uitgevinkt",
                },
                {
                    "SORTEERNAAM NL": "chloroform",
                    "CAS-NUMMER": "67-66-3",
                    "H-ZINNEN (TEKST)": "H302, H351, H361d",
                    "CMR": "Aangevinkt",
                    "IS MENGSEL": "Uitgevinkt",
                },
                {
                    "SORTEERNAAM NL": "ethanol",
                    "CAS-NUMMER": "64-17-5",
                    "H-ZINNEN (TEKST)": "H225, H319",
                    "CMR": "Uitgevinkt",
                    "IS MENGSEL": "Uitgevinkt",
                },
                {
                    "SORTEERNAAM NL": "dummy-stof",
                    "CAS-NUMMER": "00-00-0",
                    "H-ZINNEN (TEKST)": "Geen",
                    "CMR": "Uitgevinkt",
                    "IS MENGSEL": "Uitgevinkt",
                },
            ]
        )

        pci_rij = {
            "sleutel": "mengsel:phenol-chloroform-isoamyl-alcohol|carl-roth",
            "productnaam": "ROTI®-Phenol/Chloroform/Isoamyl alcohol",
            "type_product": "mengsel",
            "synoniemen": "Phenol/Chloroform/Isoamyl alcohol, fenol/chloroform/isoamylalcohol, SEVAG",
        }
        ethanol_rij = {
            "sleutel": "cas:64-17-5",
            "cas_nummer": "64-17-5",
            "productnaam": "Ethanol",
            "type_product": "zuivere_stof",
            "synoniemen": "EtOH, aa",
        }
        self.bibliotheek = {
            "zuivere_stoffen": {"64-17-5": ethanol_rij},
            "zuivere_synoniemen": [("64-17-5", "EtOH"), ("64-17-5", "aa")],
            "mengsels": {pci_rij["sleutel"]: pci_rij},
            "mengsels_op_naam": {},
        }

    def test_herkent_mengsel_varianten_en_ontdubbelt_losse_componenten(self):
        for zin in (
            "Voeg 500 uL Phenol/Chloroform/Isoamyl alcohol toe",
            "Voeg fenol / chloroform / isoamylalcohol toe",
            "Voeg SEVAG toe",
        ):
            with self.subTest(zin=zin):
                stoffen, mengsels = vind_stoffen_in_tekst(
                    zin,
                    self.df_sofos,
                    {},
                    msds_bibliotheek=self.bibliotheek,
                    return_mengsels=True,
                )
                self.assertEqual(len(mengsels), 1)
                self.assertEqual(mengsels[0]["productnaam"], "ROTI®-Phenol/Chloroform/Isoamyl alcohol")
                self.assertNotIn("fenol", stoffen)
                self.assertNotIn("chloroform", stoffen)

    def test_losse_chloroform_in_tweede_zin_wordt_wel_gevonden(self):
        tekst = "Voeg fenol/chloroform/isoamylalcohol toe. Was daarna met chloroform."
        stoffen, mengsels = vind_stoffen_in_tekst(
            tekst,
            self.df_sofos,
            {},
            msds_bibliotheek=self.bibliotheek,
            return_mengsels=True,
        )
        self.assertEqual(len(mengsels), 1)
        self.assertIn("chloroform", stoffen)
        self.assertNotIn("fenol", stoffen)

    def test_zuivere_stof_synoniem_en_korte_synoniemen_en_cas_ranking(self):
        # EtOH -> ethanol via CAS 64-17-5; 2-letterig 'aa' wordt genegeerd;
        # CAS 108-95-2 koppelt aan 'fenol' (niet aan RNeasy kit); 00-00-0 wordt genegeerd
        tekst = "Was de pellet met 500 uL EtOH en aa. Controleer CAS 108-95-2 en negeer 00-00-0."
        stoffen, mengsels = vind_stoffen_in_tekst(
            tekst,
            self.df_sofos,
            {},
            msds_bibliotheek=self.bibliotheek,
            return_mengsels=True,
        )
        self.assertEqual(mengsels, [])
        self.assertIn("ethanol", stoffen)
        self.assertIn("fenol", stoffen)
        self.assertNotIn("RNeasy Plus Universal Tissue Mini kit", stoffen)
        self.assertNotIn("dummy-stof", stoffen)

    def test_bouw_mengsel_regex_negeert_korter_dan_3_tekens(self):
        self.assertIsNone(bouw_mengsel_regex("aa"))
        self.assertIsNotNone(bouw_mengsel_regex("SEVAG"))
        self.assertEqual(parse_synoniemen("SEVAG, PCI, sevag"), ["SEVAG", "PCI"])


class TestMsdsReaderNieuweMetadata(unittest.TestCase):
    def test_extra_metadata_en_filtering_voorgestelde_synoniemen(self):
        mock_parsed = SdsAnalyseResultaat(
            productnaam="ROTI®-Phenol/Chloroform/Isoamyl alcohol",
            type_product="mengsel",
            cas_nummer=None,
            h_zinnen=["H301", "H314", "H351"],
            leverancier="  Carl Roth  ",
            catalogusnummer=" A156 ",
            revisiedatum=" 2025-12-19 ",
            voorgestelde_synoniemen=[
                "Phenol/Chloroform/Isoamyl alcohol",
                "fenol/chloroform/isoamylalcohol",
                "buffer",
                "oplossing",
                "ab",
                "Phenol/Chloroform/Isoamyl alcohol",
            ],
            componenten=[],
        )
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = SimpleNamespace(parsed=mock_parsed, text=None)

        with patch("modules.msds_reader.st.secrets") as mock_secrets, patch.dict(os.environ, {}, clear=True):
            mock_secrets.get.return_value = None
            res = analyseer_sds_pdf(b"%PDF-1.4 fake sds", client=mock_client)

        self.assertEqual(res.leverancier, "Carl Roth")
        self.assertEqual(res.catalogusnummer, "A156")
        self.assertEqual(res.revisiedatum, "2025-12-19")
        self.assertEqual(
            res.voorgestelde_synoniemen,
            ["Phenol/Chloroform/Isoamyl alcohol", "fenol/chloroform/isoamylalcohol"],
        )


class TestMeerdereLeveranciersEnConflicten(unittest.TestCase):
    def setUp(self):
        wis_msds_bibliotheek_cache()
        self.carl_roth_rij = {
            "sleutel": "mengsel:phenol-chloroform-isoamyl-alcohol|carl-roth",
            "cas_nummer": None,
            "productnaam": "ROTI®-Phenol/Chloroform/Isoamyl alcohol",
            "type_product": "mengsel",
            "leverancier": "Carl Roth",
            "revisiedatum": "2025-12-19",
            "bijgewerkt_op": "2025-12-20T10:00:00+00:00",
            "dampspanning_hpa": None,
            "vlampunt_c": 80.0,
            "h_zinnen_sds": "H301, H314, H351",
            "h_zinnen_afgeleid_uit_tekst": False,
            "synoniemen": "Phenol/Chloroform/Isoamyl alcohol, SEVAG",
            "componenten_json": [],
        }
        self.fisher_rij = {
            "sleutel": "mengsel:phenol-chloroform-isoamyl-alcohol|fisher-scientific",
            "cas_nummer": None,
            "productnaam": "Fisher BioReagents™ Phenol/Chloroform/Isoamyl Alcohol",
            "type_product": "mengsel",
            "leverancier": "Fisher Scientific",
            "revisiedatum": "2026-01-10",
            "bijgewerkt_op": "2026-01-11T10:00:00+00:00",
            "dampspanning_hpa": None,
            "vlampunt_c": None,
            "h_zinnen_sds": "H301, H314, H351",
            "h_zinnen_afgeleid_uit_tekst": True,
            "synoniemen": "Phenol/Chloroform/Isoamyl alcohol, SEVAG",
            "componenten_json": [],
        }
        # Fisher staat opzettelijk vóór Carl Roth in de database om ranking te verifiëren
        self.sb = _FakeSupabase(initial_rows=[self.fisher_rij, self.carl_roth_rij])
        self.bibliotheek = laad_msds_bibliotheek(self.sb)

    def test_gedeeld_synoniem_behoudt_beide_leveranciers_met_carl_roth_op_positie_0(self):
        sevag_lijst = self.bibliotheek["mengsels_op_naam_lijst"]["sevag"]
        self.assertEqual(len(sevag_lijst), 2)
        self.assertEqual(sevag_lijst[0]["leverancier"], "Carl Roth")
        self.assertEqual(sevag_lijst[1]["leverancier"], "Fisher Scientific")

        # Backwards-compatible mengsels_op_naam wijst naar best gerankte kandidaat (Carl Roth)
        self.assertEqual(self.bibliotheek["mengsels_op_naam"]["sevag"]["leverancier"], "Carl Roth")
        self.assertEqual(
            self.bibliotheek["mengsels_op_naam"]["phenol/chloroform/isoamylalcohol"]["leverancier"],
            "Carl Roth",
        )

        # Directe sorteerhelper-check
        gesorteerd = sorteer_mengsel_kandidaten([self.fisher_rij, self.carl_roth_rij])
        self.assertEqual(gesorteerd[0]["sleutel"], self.carl_roth_rij["sleutel"])

    def test_vind_synoniem_conflicten_meldt_andere_leverancier_en_negeert_eigen_sleutel(self):
        # Nieuwe of andere leverancier met synoniem SEVAG -> meldt beide bestaande leveranciers
        conflicten_nieuw = vind_synoniem_conflicten(
            self.bibliotheek,
            "UltraPure™ Phenol/Chloroform/Isoamyl alcohol",
            "SEVAG",
            eigen_sleutel="mengsel:phenol-chloroform-isoamyl-alcohol|invitrogen",
        )
        self.assertEqual(len(conflicten_nieuw), 2)
        leveranciers = {c["leverancier"] for c in conflicten_nieuw}
        self.assertEqual(leveranciers, {"Carl Roth", "Fisher Scientific"})

        # Bij update van Carl Roth zelf wordt Carl Roth genegeerd, maar Fisher wél gemeld
        conflicten_update = vind_synoniem_conflicten(
            self.bibliotheek,
            self.carl_roth_rij["productnaam"],
            "Phenol/Chloroform/Isoamyl alcohol, SEVAG",
            eigen_sleutel=self.carl_roth_rij["sleutel"],
        )
        self.assertEqual(len(conflicten_update), 1)
        self.assertEqual(conflicten_update[0]["leverancier"], "Fisher Scientific")
        self.assertIn("SEVAG", conflicten_update[0]["gedeelde_termen"])

    def test_exacte_fisher_match_kiest_fisher_en_sevag_protocolmatch_biedt_beide_aan(self):
        # Exacte productnaam van Fisher in Tab 2 kiest nog steeds Fisher (ondanks lagere datakwaliteit)
        match_fisher = zoek_bibliotheek_match_voor_stof(
            self.bibliotheek,
            {},
            "Fisher BioReagents™ Phenol/Chloroform/Isoamyl Alcohol",
        )
        self.assertIsNotNone(match_fisher)
        self.assertEqual(match_fisher["leverancier"], "Fisher Scientific")

        # Gedeeld synoniem SEVAG in Tab 2 zonder specifieke leverancier kiest meest complete SDS (Carl Roth)
        match_sevag = zoek_bibliotheek_match_voor_stof(self.bibliotheek, {}, "SEVAG")
        self.assertIsNotNone(match_sevag)
        self.assertEqual(match_sevag["leverancier"], "Carl Roth")

        # Protocolmatch op SEVAG groepeert beide leveranciers met Carl Roth als standaardkeuze (index 0)
        df_leeg = pd.DataFrame(columns=["SORTEERNAAM NL", "CAS-NUMMER", "H-ZINNEN (TEKST)", "CMR"])
        stoffen, mengsels = vind_stoffen_in_tekst(
            "Voeg 500 uL SEVAG toe aan het monster.",
            df_leeg,
            {},
            msds_bibliotheek=self.bibliotheek,
            return_mengsels=True,
        )
        self.assertEqual(stoffen, [])
        self.assertEqual(len(mengsels), 1)
        self.assertEqual(mengsels[0]["gematchte_tekst"], "SEVAG")
        self.assertEqual(mengsels[0]["rij"]["leverancier"], "Carl Roth")
        self.assertEqual(len(mengsels[0]["kandidaten"]), 2)
        self.assertEqual(
            [k["leverancier"] for k in mengsels[0]["kandidaten"]],
            ["Carl Roth", "Fisher Scientific"],
        )

    def test_bouw_som_rekenpercentages_melding(self):
        self.assertIsNone(bouw_som_rekenpercentages_melding([]))
        self.assertIsNone(bouw_som_rekenpercentages_melding([50.0, 50.0]))
        self.assertIsNone(bouw_som_rekenpercentages_melding([30.0, 40.0]))

        melding_115 = bouw_som_rekenpercentages_melding([50.0, 50.0, 15.0])
        self.assertIsNotNone(melding_115)
        self.assertIn("115%", melding_115)
        self.assertIn("worst-case bovengrenzen uit Rubriek 3", melding_115)

        melding_115_5 = bouw_som_rekenpercentages_melding([60.0, 55.5])
        self.assertIsNotNone(melding_115_5)
        self.assertIn("115,5%", melding_115_5)


if __name__ == "__main__":
    unittest.main()
