import io
import unittest

import pandas as pd
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from modules.nlp import extract_text_from_pdf, vind_stoffen_in_tekst
from modules.ui.tab_invoer import vul_lege_sds_defaults_aan


def _maak_pdf_met_gesplitste_tj_blokken() -> bytes:
    """Bouwt een minimale PDF met Acrobat-achtige gesplitste TJ-operatoren binnen woorden."""
    writer = PdfWriter()
    page = writer.add_blank_page(width=595, height=842)

    font_dict = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font_dict)
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
    )

    # Opeenvolgende TJ-operatoren zonder tussenspatie zoals Acrobat PDFMaker ze schrijft
    stream = DecodedStreamObject()
    stream.set_data(
        b"BT\n"
        b"/F1 12 Tf\n"
        b"72 720 Td\n"
        b"[(Add ) 0 (miche)] TJ\n"
        b"[(ltest_2 ) 0 (to the ) 0 (remaini)] TJ\n"
        b"[(ng) 0 ( sample.)] TJ\n"
        b"ET\n"
    )
    stream_ref = writer._add_object(stream)
    page[NameObject("/Contents")] = stream_ref

    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


class TestPdfExtractiePypdf(unittest.TestCase):
    def test_gesplitste_tj_blokken_zonder_kunstmatige_spaties(self):
        pdf_bytes = _maak_pdf_met_gesplitste_tj_blokken()
        tekst = extract_text_from_pdf(io.BytesIO(pdf_bytes))

        self.assertIn("micheltest_2", tekst)
        self.assertIn("remaining", tekst)
        self.assertNotIn("miche ltest_2", tekst)
        self.assertNotIn("remaini ng", tekst)


class TestBasisnaamFilterEnCasOntdubbeling(unittest.TestCase):
    def test_glass_beads_geen_basisnaam_match_maar_acetic_acid_wel(self):
        df = pd.DataFrame(
            [
                {
                    "SORTEERNAAM NL": "Glass beads, unwashed",
                    "SORTEERNAAM EN": "Glass beads, unwashed",
                    "CAS-NUMMER": "00-00-0",
                    "H-ZINNEN (TEKST)": "",
                    "CMR": "Uitgevinkt",
                    "is_handmatig": False,
                },
                {
                    "SORTEERNAAM NL": "azijnzuur",
                    "SORTEERNAAM EN": "acetic acid, glacial",
                    "CAS-NUMMER": "64-19-7",
                    "H-ZINNEN (TEKST)": "H226, H314",
                    "CMR": "Uitgevinkt",
                    "is_handmatig": False,
                },
            ]
        )

        # Verkorte tekst 'glass beads' mag NIET matchen op non-chemisch item zonder CAS/H-zinnen/CMR
        gevonden_kort = vind_stoffen_in_tekst("Add 2 glass beads and 5 ml acetic acid.", df)
        self.assertNotIn("Glass beads, unwashed", gevonden_kort)
        self.assertIn("azijnzuur", gevonden_kort)

        # Volledige letterlijke naam mag wél matchen
        gevonden_volledig = vind_stoffen_in_tekst("Add Glass beads, unwashed to the tube.", df)
        self.assertIn("Glass beads, unwashed", gevonden_volledig)

    def test_dubbele_sofos_cas_wordt_ontdubbeld_maar_handmatige_variant_blijft_behouden(self):
        df = pd.DataFrame(
            [
                {
                    "SORTEERNAAM NL": "2-propanol",
                    "SORTEERNAAM EN": "2-propanol",
                    "CAS-NUMMER": "67-63-0",
                    "H-ZINNEN (TEKST)": "H225",
                    "CMR": "Uitgevinkt",
                    "IS MENGSEL": "Uitgevinkt",
                    "is_handmatig": False,
                },
                {
                    "SORTEERNAAM NL": "ISOPROPANOL",
                    "SORTEERNAAM EN": "isopropyl alcohol",
                    "CAS-NUMMER": "67-63-0",
                    "H-ZINNEN (TEKST)": "H225, H319, H336",
                    "CMR": "Uitgevinkt",
                    "IS MENGSEL": "Uitgevinkt",
                    "is_handmatig": False,
                },
                {
                    "SORTEERNAAM NL": "retinoinezuur_oud",
                    "SORTEERNAAM EN": "retinoic acid",
                    "CAS-NUMMER": "302-79-4",
                    "H-ZINNEN (TEKST)": "H302",
                    "CMR": "Uitgevinkt",
                    "IS MENGSEL": "Uitgevinkt",
                    "is_handmatig": False,
                },
                {
                    "SORTEERNAAM NL": "tretinoin",
                    "SORTEERNAAM EN": "Retinoic acid",
                    "CAS-NUMMER": "302-79-4",
                    "H-ZINNEN (TEKST)": "H302, H315, H360",
                    "CMR": "Aangevinkt",
                    "IS MENGSEL": "Uitgevinkt",
                    "is_handmatig": False,
                },
                {
                    "SORTEERNAAM NL": "ethanol",
                    "SORTEERNAAM EN": "ethanol",
                    "CAS-NUMMER": "64-17-5",
                    "H-ZINNEN (TEKST)": "H225, H319",
                    "CMR": "Uitgevinkt",
                    "IS MENGSEL": "Uitgevinkt",
                    "is_handmatig": False,
                },
                {
                    "SORTEERNAAM NL": "70% ethanol",
                    "SORTEERNAAM EN": "",
                    "CAS-NUMMER": "64-17-5",
                    "H-ZINNEN (TEKST)": "H225, H319",
                    "CMR": "Uitgevinkt",
                    "IS MENGSEL": "Uitgevinkt",
                    "is_handmatig": True,
                },
            ]
        )

        protocol = (
            "Wash with 2-propanol (isopropyl alcohol), treat with retinoic acid and tretinoin, "
            "then rinse with ethanol and 70% ethanol."
        )
        gevonden = vind_stoffen_in_tekst(protocol, df)

        # Voor CAS 67-63-0: slechts één SOFOS-rij, namelijk de meest complete (ISOPROPANOL)
        self.assertIn("ISOPROPANOL", gevonden)
        self.assertNotIn("2-propanol", gevonden)

        # Voor CAS 302-79-4: slechts één SOFOS-rij, namelijk de CMR-rij (tretinoin)
        self.assertIn("tretinoin", gevonden)
        self.assertNotIn("retinoinezuur_oud", gevonden)

        # Voor CAS 64-17-5: zowel SOFOS ethanol als handmatige 70% ethanol blijven behouden!
        self.assertIn("ethanol", gevonden)
        self.assertIn("70% ethanol", gevonden)


class TestSdsSessieVangnetTab2(unittest.TestCase):
    def test_vult_lege_default_velden_aan_zonder_handmatige_waarden_te_overschrijven(self):
        # 1) Lege defaults (damp=0.0, vlampunt=None) worden direct bijgewerkt bij nieuw opgeslagen SDS
        state = {
            "damp_ethanol": 0.0,
            "vlampunt_ethanol": None,
        }
        bib_sds = {
            "sleutel": "cas:64-17-5",
            "dampspanning_hpa": 59.0,
            "vlampunt_c": 13.0,
        }
        gewijzigd = vul_lege_sds_defaults_aan(state, "ethanol", bib_sds)
        self.assertTrue(gewijzigd)
        self.assertEqual(state["damp_ethanol"], 59.0)
        self.assertEqual(state["vlampunt_ethanol"], 13.0)

        # 2) Handmatig ingevulde niet-default waarden (!= 0.0 / != None) worden NIET overschreven
        state_handmatig = {
            "damp_ethanol": 42.5,
            "vlampunt_ethanol": 18.0,
        }
        gewijzigd_handmatig = vul_lege_sds_defaults_aan(state_handmatig, "ethanol", bib_sds)
        self.assertFalse(gewijzigd_handmatig)
        self.assertEqual(state_handmatig["damp_ethanol"], 42.5)
        self.assertEqual(state_handmatig["vlampunt_ethanol"], 18.0)


if __name__ == "__main__":
    unittest.main()
