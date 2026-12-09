import re
import requests
import streamlit as st

AFVAL_CATEGORIEEN = [
    "Categorie 1: Zuren anorganische stoffen in oplossing (pH < 7)",
    "Categorie 2: Alkalische anorganische stoffen in oplossing (pH > 7)",
    "Categorie 3: Halogeenvrije organische stoffen",
    "Categorie 4: Halogeen bevattende organische stoffen",
    "Categorie 5: Bijzondere afval stoffen (kwik, zware metalen, batterijen, spuitbussen)",
    "Categorie 6: Afvalstoffen met buitengewone risico's (ontplofbaar zoals pikrinezuur)",
    "Categorie 7: Onbekend! overleg met Dylan",
]

EXPLOSIEF_HZINNEN = ['H200', 'H201', 'H202', 'H203', 'H204', 'H205', 'H240', 'H241']
ORGANISCH_HZINNEN = ['H225', 'H226']


@st.cache_data(ttl=86400)
def bepaal_afvalcategorie(stofnaam, h_zinnen, cas_nummer):
    naam = str(stofnaam).lower()
    h = str(h_zinnen).upper()

    if any(hx in h for hx in EXPLOSIEF_HZINNEN) or any(
        x in naam for x in ['pikrinezuur', 'picric', 'azide', 'trinitro', 'perchloraat', 'peroxide']
    ):
        return "Categorie 6: Afvalstoffen met buitengewone risico's (ontplofbaar zoals pikrinezuur)"

    if cas_nummer and str(cas_nummer).strip() not in ['Onbekend', '', 'nan']:
        cas_clean = str(cas_nummer).strip()
        url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{cas_clean}/property/MolecularFormula/JSON"
        try:
            response = requests.get(url, timeout=3)
            if response.status_code == 200:
                data = response.json()
                formule = data['PropertyTable']['Properties'][0]['MolecularFormula']
                elementen = set(re.findall(r'[A-Z][a-z]?', formule))

                zware_metalen = {'Hg', 'Pb', 'Cd', 'Cr', 'As', 'Ag', 'Cu', 'Ni', 'Co', 'Zn', 'Ba', 'U'}
                if elementen.intersection(zware_metalen):
                    return "Categorie 5: Bijzondere afval stoffen (kwik, zware metalen, batterijen, spuitbussen)"

                if 'C' in elementen and 'H' in elementen:
                    halogenen = {'F', 'Cl', 'Br', 'I'}
                    if elementen.intersection(halogenen):
                        return "Categorie 4: Halogeen bevattende organische stoffen"
                    else:
                        return "Categorie 3: Halogeenvrije organische stoffen"
        except Exception:
            pass

    if any(term in naam for term in ['kwik', 'mercury', 'batterij', 'accu', 'spuitbus', 'aerosol', 'tl-lamp', 'zware metaal']):
        return "Categorie 5: Bijzondere afval stoffen (kwik, zware metalen, batterijen, spuitbussen)"

    zuren = ['zuur', 'acid', 'hcl', 'hno3', 'h2so4', 'h3po4', 'zoutzuur', 'salpeterzuur', 'zwavelzuur', 'fosforzuur']
    if any(z in naam for z in zuren) and 'organisch' not in naam and 'acetic' not in naam and 'citric' not in naam:
        return "Categorie 1: Zuren anorganische stoffen in oplossing (pH < 7)"

    basen = ['hydroxide', 'sodium hydroxide', 'kaliumhydroxide', 'ammoniak', 'ammonia', 'natriumhydroxide', 'koh', 'naoh']
    if any(b in naam for b in basen):
        return "Categorie 2: Alkalische anorganische stoffen in oplossing (pH > 7)"

    halogeen_termen = [
        'chloro', 'bromo', 'fluoro', 'iodo', 'chloor', 'broom', 'jood',
        'dichloormethaan', 'dichloromethane', 'chloroform', 'trichloorethyleen',
    ]
    if any(ht in naam for ht in halogeen_termen):
        return "Categorie 4: Halogeen bevattende organische stoffen"

    organisch_termen = [
        'ethanol', 'methanol', 'acetone', 'aceton', 'isopropanol', 'butanol',
        'ethylde', 'hexane', 'heptaan', 'tolueen', 'xyleen', 'dmso', 'acetonitrile', 'ethylacetate',
    ]
    if any(ot in naam for ot in organisch_termen) or any(hx in h for hx in ORGANISCH_HZINNEN):
        return "Categorie 3: Halogeenvrije organische stoffen"

    return "Categorie 7: Onbekend! overleg met Dylan"
