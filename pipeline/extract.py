"""Transforme les pages brutes en JSON structures exploitables.

Ce script lit les fichiers .txt de `data/raw/`, extrait les metadonnees
et nettoie le texte pour produire un fichier JSON par page dans
`data/processed/`.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from pathlib import Path
from typing import Any

RACINE_PROJET = Path(__file__).resolve().parents[1]
DOSSIER_RAW = RACINE_PROJET / "data" / "raw"
DOSSIER_PROCESSED = RACINE_PROJET / "data" / "processed"
SEUIL_CARACTERES_UTILES = 100

REGEX_MULTIESPACES = re.compile(r"[ \t]+")
REGEX_LIGNES_VIDES_MULTIPLES = re.compile(r"\n{3,}")
REGEX_CHAMP = re.compile(r"^\s*([A-Z_]+)\s*:\s*(.*?)\s*$")


def configurer_logs() -> None:
    """Configure les logs console."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def supprimer_caracteres_controle(texte: str) -> str:
    """Supprime les caracteres de controle invisibles sauf retour ligne."""
    caracteres_autorises = []
    for caractere in texte:
        if caractere in {"\n", "\t"}:
            caracteres_autorises.append(caractere)
            continue
        categorie = unicodedata.category(caractere)
        if categorie.startswith("C"):
            continue
        caracteres_autorises.append(caractere)
    return "".join(caracteres_autorises)


def ligne_est_punctuation(ligne: str) -> bool:
    """Retourne True si une ligne ne contient que ponctuation/tirets."""
    ligne_test = ligne.strip()
    if not ligne_test:
        return False
    if any(caractere.isalnum() for caractere in ligne_test):
        return False
    return True


def nettoyer_texte(texte_brut: str) -> str:
    """Nettoie le texte sans alterer les references techniques."""
    texte_sans_controle = supprimer_caracteres_controle(texte_brut)
    lignes = texte_sans_controle.splitlines()

    lignes_nettoyees: list[str] = []
    for ligne in lignes:
        ligne_normalisee = REGEX_MULTIESPACES.sub(" ", ligne).strip()
        if ligne_est_punctuation(ligne_normalisee):
            continue
        lignes_nettoyees.append(ligne_normalisee)

    texte = "\n".join(lignes_nettoyees)
    texte = REGEX_LIGNES_VIDES_MULTIPLES.sub("\n\n", texte)
    return texte.strip()


def extraire_metadonnees_entete(entete: str) -> dict[str, str]:
    """Extrait les metadonnees depuis l'entete du fichier brut."""
    metadonnees: dict[str, str] = {}

    # Cas principal: un champ par ligne (format du scraper).
    for ligne in entete.splitlines():
        match = REGEX_CHAMP.match(ligne)
        if not match:
            continue
        cle, valeur = match.groups()
        metadonnees[cle] = valeur.strip()

    # Cas secondaire: champs possiblement sur une seule ligne.
    if "URL_SOURCE" not in metadonnees:
        url_match = re.search(r"URL_SOURCE\s*:\s*(\S+)", entete)
        if url_match:
            metadonnees["URL_SOURCE"] = url_match.group(1).strip()

    if "TITRE_PAGE" not in metadonnees and "TITRE" not in metadonnees:
        titre_match = re.search(
            r"(?:TITRE_PAGE|TITRE)\s*:\s*(.*?)(?:\s+[A-Z_]+\s*:|$)", entete
        )
        if titre_match:
            metadonnees["TITRE_PAGE"] = titre_match.group(1).strip()

    if "DATE_SCRAPING_UTC" not in metadonnees and "DATE_SCRAPING" not in metadonnees:
        date_match = re.search(r"(?:DATE_SCRAPING_UTC|DATE_SCRAPING)\s*:\s*(\S+)", entete)
        if date_match:
            metadonnees["DATE_SCRAPING_UTC"] = date_match.group(1).strip()

    if (
        "DATE_DERNIERE_MODIFICATION_HTTP" not in metadonnees
        and "LAST_MODIFIED" not in metadonnees
    ):
        last_modif_match = re.search(
            r"(?:DATE_DERNIERE_MODIFICATION_HTTP|LAST_MODIFIED)\s*:\s*(.*?)(?:\s+[A-Z_]+\s*:|$)",
            entete,
        )
        if last_modif_match:
            metadonnees["DATE_DERNIERE_MODIFICATION_HTTP"] = (
                last_modif_match.group(1).strip()
            )

    return metadonnees


def parser_fichier_brut(contenu_fichier: str) -> tuple[dict[str, str], str]:
    """Separe entete et contenu, puis retourne metadonnees + texte brut."""
    separateur = "----- CONTENU -----"
    if separateur in contenu_fichier:
        entete, texte_brut = contenu_fichier.split(separateur, maxsplit=1)
    else:
        # Format alternatif: metadonnees suivies d'une ligne vide.
        morceaux = contenu_fichier.split("\n\n", maxsplit=1)
        if len(morceaux) == 2:
            entete, texte_brut = morceaux
        else:
            entete, texte_brut = "", contenu_fichier

    metadonnees = extraire_metadonnees_entete(entete)
    return metadonnees, texte_brut.strip()


def construire_document_structure(
    *,
    metadonnees: dict[str, str],
    texte_propre: str,
    nom_fichier_source: str,
) -> dict[str, Any]:
    """Construit la structure JSON de sortie attendue."""
    return {
        "url": metadonnees.get("URL_SOURCE", ""),
        "titre": metadonnees.get("TITRE_PAGE", metadonnees.get("TITRE", "Sans titre")),
        "date_scraping": metadonnees.get(
            "DATE_SCRAPING_UTC", metadonnees.get("DATE_SCRAPING", "inconnue")
        ),
        "last_modified": metadonnees.get(
            "DATE_DERNIERE_MODIFICATION_HTTP",
            metadonnees.get("LAST_MODIFIED", "inconnue"),
        ),
        "texte_propre": texte_propre,
        "nb_caracteres": len(texte_propre),
        "nom_fichier_source": nom_fichier_source,
    }


def traiter_tous_les_fichiers() -> None:
    """Traite tous les .txt de data/raw et genere les JSON dans data/processed."""
    DOSSIER_PROCESSED.mkdir(parents=True, exist_ok=True)

    if not DOSSIER_RAW.exists():
        logging.error("Le dossier source est introuvable: %s", DOSSIER_RAW)
        return

    fichiers_txt = sorted(
        chemin for chemin in DOSSIER_RAW.glob("*.txt") if chemin.name != "index_urls.json"
    )

    nb_traites = 0
    nb_ignores = 0
    nb_deja_existants = 0

    for fichier_txt in fichiers_txt:
        chemin_sortie = DOSSIER_PROCESSED / f"{fichier_txt.stem}.json"
        if chemin_sortie.exists():
            nb_deja_existants += 1
            logging.info("Deja existant, ignore: %s", chemin_sortie.name)
            continue

        try:
            contenu = fichier_txt.read_text(encoding="utf-8")
        except OSError as erreur:
            nb_ignores += 1
            logging.warning("Lecture impossible (%s): %s", fichier_txt.name, erreur)
            continue

        metadonnees, texte_brut = parser_fichier_brut(contenu)
        texte_propre = nettoyer_texte(texte_brut)

        nb_avant = len(texte_brut)
        nb_apres = len(texte_propre)
        nb_utiles = len(re.sub(r"\s+", "", texte_propre))

        logging.info(
            "Traitement %s | caracteres avant=%d apres=%d utiles=%d",
            fichier_txt.name,
            nb_avant,
            nb_apres,
            nb_utiles,
        )

        if nb_utiles < SEUIL_CARACTERES_UTILES:
            nb_ignores += 1
            logging.info(
                "Ignore (texte trop court < %d utiles): %s",
                SEUIL_CARACTERES_UTILES,
                fichier_txt.name,
            )
            continue

        document = construire_document_structure(
            metadonnees=metadonnees,
            texte_propre=texte_propre,
            nom_fichier_source=fichier_txt.name,
        )

        try:
            chemin_sortie.write_text(
                json.dumps(document, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError as erreur:
            nb_ignores += 1
            logging.warning("Ecriture impossible (%s): %s", chemin_sortie.name, erreur)
            continue

        nb_traites += 1

    logging.info("----- Resume extraction -----")
    logging.info("Fichiers traites: %d", nb_traites)
    logging.info("Fichiers ignores: %d", nb_ignores)
    logging.info("Fichiers deja existants: %d", nb_deja_existants)
    logging.info("Total .txt detectes: %d", len(fichiers_txt))


if __name__ == "__main__":
    configurer_logs()
    traiter_tous_les_fichiers()
