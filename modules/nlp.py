import re
import pandas as pd
import PyPDF2


def extract_text_from_pdf(uploaded_file):
    text = ""
    try:
        pdf_reader = PyPDF2.PdfReader(uploaded_file)
        for page in pdf_reader.pages:
            page_text = page.extract_text()
            if page_text:
                text += page_text + "\n"
    except Exception:
        pass
    return text


def vind_stoffen_in_tekst(text, df_chemicalien, extra_handmatige_dict=None):
    if extra_handmatige_dict is None:
        extra_handmatige_dict = {}

    gevonden_stoffen = []
    text_lower = text.lower()

    alle_stofnamen = list(df_chemicalien['SORTEERNAAM NL'].dropna().unique()) + list(extra_handmatige_dict.keys())
    for stof in alle_stofnamen:
        stof_str = str(stof).strip()
        if len(stof_str) > 2:
            pattern = r'\b' + re.escape(stof_str.lower()) + r'\b'
            if re.search(pattern, text_lower):
                gevonden_stoffen.append(stof_str)
            elif stof_str.lower() == "aceton" and "acetone" in text_lower:
                gevonden_stoffen.append(stof_str)

    cas_col = None
    for col in df_chemicalien.columns:
        if 'cas' in col.lower():
            cas_col = col
            break

    cas_patroon = r'\b\d{2,7}-\d{2}-\d\b'
    gevonden_cas_in_tekst = set(re.findall(cas_patroon, text))

    if gevonden_cas_in_tekst:
        for cas in gevonden_cas_in_tekst:
            cas_clean = cas.strip()

            if cas_col:
                for _, row in df_chemicalien.iterrows():
                    db_val = row.get(cas_col)
                    if pd.notnull(db_val) and str(db_val).strip() == cas_clean:
                        stof_naam = row.get('SORTEERNAAM NL')
                        if pd.notnull(stof_naam):
                            gevonden_stoffen.append(str(stof_naam).strip())

            for naam, data in extra_handmatige_dict.items():
                for k, v in data.items():
                    if 'cas' in k.lower() and str(v).strip() == cas_clean:
                        gevonden_stoffen.append(naam)

    return list(set(gevonden_stoffen))
