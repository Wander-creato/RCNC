"""Scrape récursivement le site RCNC et sauvegarde les pages en texte.

Ce script parcourt les pages HTML de https://rcnc.gouv.nc, extrait le texte
lisible, puis sauvegarde chaque page dans `data/raw/` au format `.txt`.
Un fichier d'index JSON est maintenu pour permettre la reprise sans
retélécharger les pages déjà traitées.
"""

from __future__ import annotations

import hashlib
import json
import logging
import random
import re
import time
from collections import deque
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse, urlunparse

import requests
from bs4 import BeautifulSoup

URL_RACINE = "https://rcnc.gouv.nc"
DOMAINE_AUTORISE = "rcnc.gouv.nc"
DELAI_MIN_SECONDES = 1.0
DELAI_MAX_SECONDES = 2.0
TIMEOUT_REQUETE = 20
EXTENSIONS_A_IGNORER = {
    ".pdf",
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
    ".svg",
    ".zip",
    ".rar",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".ppt",
    ".pptx",
    ".mp4",
    ".mp3",
}

RACINE_PROJET = Path(__file__).resolve().parents[1]
DOSSIER_SORTIE = RACINE_PROJET / "data" / "raw"
FICHIER_INDEX = DOSSIER_SORTIE / "index_urls.json"


def configurer_logs() -> None:
    """Configure l'affichage des logs console."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def normaliser_url(url: str) -> str | None:
    """Normalise une URL pour éviter les doublons (fragments, slash final, etc.)."""
    if not url:
        return None

    parsee = urlparse(url.strip())
    if parsee.scheme not in {"http", "https"}:
        return None

    domaine = parsee.netloc.lower()
    chemin = re.sub(r"/{2,}", "/", parsee.path or "/")
    if chemin != "/" and chemin.endswith("/"):
        chemin = chemin[:-1]

    url_normalisee = urlunparse(
        (parsee.scheme.lower(), domaine, chemin, "", parsee.query, "")
    )
    return url_normalisee


def url_est_interne(url: str) -> bool:
    """Vérifie que l'URL appartient bien au domaine RCNC."""
    domaine = urlparse(url).netloc.lower()
    return domaine == DOMAINE_AUTORISE or domaine.endswith(f".{DOMAINE_AUTORISE}")


def extension_est_ignorée(url: str) -> bool:
    """Ignore les fichiers binaires/non-HTML pour rester sur des pages textuelles."""
    chemin = urlparse(url).path.lower()
    return any(chemin.endswith(ext) for ext in EXTENSIONS_A_IGNORER)


def creer_session_http() -> requests.Session:
    """Crée une session HTTP partagée avec un User-Agent explicite."""
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": (
                "RCNC-ai-scraper/1.0 "
                "(projet pedagogique; contact: developpeur-local)"
            )
        }
    )
    return session


def charger_index() -> dict[str, dict[str, Any]]:
    """Charge l'index JSON de reprise si présent."""
    if not FICHIER_INDEX.exists():
        return {}

    try:
        contenu = json.loads(FICHIER_INDEX.read_text(encoding="utf-8"))
        if isinstance(contenu, dict):
            return contenu
        logging.warning("Index illisible (format inattendu). Un nouvel index sera créé.")
    except (json.JSONDecodeError, OSError) as erreur:
        logging.warning("Impossible de lire l'index existant: %s", erreur)

    return {}


def sauvegarder_index(index: dict[str, dict[str, Any]]) -> None:
    """Sauvegarde l'index JSON sur disque."""
    FICHIER_INDEX.write_text(
        json.dumps(index, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )


def generer_nom_fichier(url: str) -> str:
    """Génère un nom de fichier stable à partir de l'URL."""
    chemin = urlparse(url).path.strip("/")
    base = chemin.split("/")[-1] if chemin else "accueil"
    base = re.sub(r"[^a-zA-Z0-9]+", "-", base).strip("-").lower() or "page"
    empreinte = hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]
    return f"{base}-{empreinte}.txt"


def extraire_infos_page(html: str, url_source: str) -> tuple[str, str, list[str]]:
    """Extrait titre, texte nettoyé, et liens internes depuis une page HTML."""
    soupe = BeautifulSoup(html, "html.parser")

    for balise in soupe(["script", "style", "noscript"]):
        balise.decompose()

    titre = (
        soupe.title.get_text(" ", strip=True)
        if soupe.title and soupe.title.get_text(strip=True)
        else "Sans titre"
    )

    texte_brut = soupe.get_text(separator="\n")
    lignes = [ligne.strip() for ligne in texte_brut.splitlines()]
    lignes_nettoyees = [ligne for ligne in lignes if ligne]
    texte_nettoye = "\n".join(lignes_nettoyees)

    liens_trouves: set[str] = set()
    for ancre in soupe.find_all("a", href=True):
        url_candidate = normaliser_url(urljoin(url_source, ancre["href"]))
        if not url_candidate:
            continue
        if not url_est_interne(url_candidate):
            continue
        if extension_est_ignorée(url_candidate):
            continue
        liens_trouves.add(url_candidate)

    return titre, texte_nettoye, sorted(liens_trouves)


def sauvegarder_page_txt(
    *,
    url: str,
    titre: str,
    texte: str,
    date_derniere_modif: str | None,
    date_scraping_utc: str,
) -> str:
    """Sauvegarde une page au format .txt avec métadonnées en en-tête."""
    nom_fichier = generer_nom_fichier(url)
    chemin_fichier = DOSSIER_SORTIE / nom_fichier
    contenu = (
        f"URL_SOURCE: {url}\n"
        f"TITRE_PAGE: {titre}\n"
        f"DATE_SCRAPING_UTC: {date_scraping_utc}\n"
        f"DATE_DERNIERE_MODIFICATION_HTTP: {date_derniere_modif or 'inconnue'}\n"
        "----- CONTENU -----\n"
        f"{texte}\n"
    )
    chemin_fichier.write_text(contenu, encoding="utf-8")
    return nom_fichier


def explorer_site() -> None:
    """Parcourt récursivement le site RCNC et sauvegarde les pages textuelles."""
    DOSSIER_SORTIE.mkdir(parents=True, exist_ok=True)
    index = charger_index()
    session = creer_session_http()

    file_urls: deque[str] = deque([normaliser_url(URL_RACINE) or URL_RACINE])
    urls_visitees_cette_session: set[str] = set()
    total_nouvelles_pages = 0
    total_erreurs = 0

    while file_urls:
        url_courante = file_urls.popleft()
        if not url_courante:
            continue
        if url_courante in urls_visitees_cette_session:
            continue
        urls_visitees_cette_session.add(url_courante)

        if not url_est_interne(url_courante) or extension_est_ignorée(url_courante):
            continue

        entree_index = index.get(url_courante)
        if entree_index:
            nom_fichier = entree_index.get("fichier", "")
            if nom_fichier and (DOSSIER_SORTIE / nom_fichier).exists():
                logging.info("Déjà sauvegardée (skip téléchargement): %s", url_courante)
                for lien in entree_index.get("liens_sortants", []):
                    if lien not in urls_visitees_cette_session:
                        file_urls.append(lien)
                continue

        logging.info("Téléchargement: %s", url_courante)
        try:
            reponse = session.get(url_courante, timeout=TIMEOUT_REQUETE)
        except requests.RequestException as erreur:
            total_erreurs += 1
            logging.warning("Erreur réseau sur %s: %s", url_courante, erreur)
            continue

        if reponse.status_code != 200:
            total_erreurs += 1
            logging.warning(
                "Réponse HTTP %s sur %s", reponse.status_code, url_courante
            )
            continue

        type_contenu = reponse.headers.get("Content-Type", "").lower()
        if "text/html" not in type_contenu and "application/xhtml+xml" not in type_contenu:
            logging.info("Contenu non HTML ignoré: %s (%s)", url_courante, type_contenu)
            continue

        url_finale = normaliser_url(reponse.url) or url_courante
        titre, texte, liens_sortants = extraire_infos_page(reponse.text, url_finale)

        for lien in liens_sortants:
            if lien not in urls_visitees_cette_session:
                file_urls.append(lien)

        date_scraping_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        nom_fichier = sauvegarder_page_txt(
            url=url_finale,
            titre=titre,
            texte=texte,
            date_derniere_modif=reponse.headers.get("Last-Modified"),
            date_scraping_utc=date_scraping_utc,
        )

        index[url_finale] = {
            "url": url_finale,
            "fichier": nom_fichier,
            "titre": titre,
            "date_scraping_utc": date_scraping_utc,
            "date_derniere_modification_http": reponse.headers.get("Last-Modified"),
            "liens_sortants": liens_sortants,
        }
        # Si URL initiale redirige vers une autre URL, on conserve l'alias.
        if url_finale != url_courante:
            index[url_courante] = {
                "url": url_finale,
                "fichier": nom_fichier,
                "titre": titre,
                "date_scraping_utc": date_scraping_utc,
                "date_derniere_modification_http": reponse.headers.get("Last-Modified"),
                "liens_sortants": liens_sortants,
            }

        sauvegarder_index(index)
        total_nouvelles_pages += 1
        logging.info(
            "Sauvegardé: %s | titre='%s' | liens internes=%d",
            nom_fichier,
            titre,
            len(liens_sortants),
        )

        delai = random.uniform(DELAI_MIN_SECONDES, DELAI_MAX_SECONDES)
        time.sleep(delai)

    logging.info("Scraping terminé.")
    logging.info("Nouvelles pages sauvegardées: %d", total_nouvelles_pages)
    logging.info("Pages indexées au total: %d", len(index))
    logging.info("Erreurs rencontrées: %d", total_erreurs)


if __name__ == "__main__":
    configurer_logs()
    explorer_site()
