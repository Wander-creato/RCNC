"""
scraper/scrape_rcnc.py
======================

Rôle du fichier
---------------
Premier maillon de la pipeline RCNC.ai : ce script parcourt récursivement
le site officiel https://rcnc.gouv.nc et sauvegarde dans ``data/raw/`` :

* le contenu textuel de chaque page HTML rencontrée (fichier ``.txt``) ;
* les documents PDF référencés depuis le site (fichier ``.pdf``).

Chaque ressource sauvegardée est accompagnée de métadonnées
(URL source, titre, date de récupération, content-type) afin que les étapes
suivantes (``pipeline/extract.py``, ``pipeline/chunk.py``…) puissent les
exploiter sans rescraper.

Caractéristiques principales
----------------------------
* Reste strictement dans le domaine ``rcnc.gouv.nc`` (les liens externes
  sont ignorés).
* Respecte un délai aléatoire (1 à 2 secondes par défaut) entre deux
  requêtes pour ne pas saturer le serveur.
* Reprise automatique : un index JSON garde la trace des URLs déjà
  téléchargées ; relancer le script ne re-télécharge rien.
* Gestion explicite des erreurs (timeout, 404, 5xx) avec log lisible.

Lancement
---------
    python scraper/scrape_rcnc.py

Options utiles (voir ``--help``) :
    --start-url   URL de départ (par défaut https://rcnc.gouv.nc)
    --max-pages   Limite de pages à crawler (utile pour tester)
    --delay-min   Délai minimum entre deux requêtes (en secondes)
    --delay-max   Délai maximum entre deux requêtes (en secondes)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import random
import sys
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable
from urllib.parse import urldefrag, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# Constantes de configuration
# ---------------------------------------------------------------------------

# Domaine cible. On refusera tout lien dont le host ne se termine pas par
# cette valeur (cela autorise les sous-domaines éventuels du même site).
DOMAINE_CIBLE = "rcnc.gouv.nc"

# URL de départ par défaut. On peut la surcharger en ligne de commande.
URL_DEPART_DEFAUT = "https://rcnc.gouv.nc"

# Dossiers de sortie. Les chemins sont relatifs à la racine du projet
# (le script doit être lancé depuis la racine ``rcnc-ai/``).
RACINE_PROJET = Path(__file__).resolve().parent.parent
DOSSIER_RAW = RACINE_PROJET / "data" / "raw"
FICHIER_INDEX = DOSSIER_RAW / "_index.json"

# User-Agent explicite : on s'identifie clairement, c'est plus poli envers
# le serveur et certains pare-feu refusent les requêtes anonymes.
USER_AGENT = (
    "RCNC.ai-scraper/0.1 "
    "(+https://github.com/; assistant réglementaire BTP Nouvelle-Calédonie)"
)

# Délai par défaut entre deux requêtes (secondes). On tire un nombre
# aléatoire dans [DELAI_MIN, DELAI_MAX] pour éviter un schéma trop régulier.
DELAI_MIN_DEFAUT = 1.0
DELAI_MAX_DEFAUT = 2.0

# Timeout HTTP (secondes). Évite qu'une page lente bloque tout le crawl.
TIMEOUT_HTTP = 20

# Taille maximale d'un téléchargement (octets) - garde-fou contre les
# fichiers trop gros. 50 Mo couvre largement les PDF normatifs.
TAILLE_MAX_OCTETS = 50 * 1024 * 1024

# Extensions et types MIME que l'on accepte de télécharger.
TYPES_HTML = {"text/html", "application/xhtml+xml"}
TYPES_PDF = {"application/pdf"}

# Schémas d'URL à ignorer d'office.
SCHEMAS_INTERDITS = {"mailto", "tel", "javascript", "ftp"}


# ---------------------------------------------------------------------------
# Mise en place du logger
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("rcnc.scraper")


# ---------------------------------------------------------------------------
# Petites fonctions utilitaires
# ---------------------------------------------------------------------------


def normaliser_url(url: str) -> str:
    """Nettoie une URL avant comparaison : retire le fragment ``#…`` et
    enlève les éventuels espaces. On NE supprime pas la query string : sur
    de nombreux sites institutionnels, ``?page=2`` désigne une page
    réellement différente.
    """
    url = url.strip()
    url, _fragment = urldefrag(url)
    return url


def url_dans_domaine(url: str) -> bool:
    """Renvoie ``True`` si l'URL pointe vers le domaine cible (ou un de ses
    sous-domaines) et utilise un schéma HTTP/HTTPS.
    """
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").lower()
    return host == DOMAINE_CIBLE or host.endswith("." + DOMAINE_CIBLE)


def empreinte_url(url: str) -> str:
    """Calcule une empreinte courte et stable pour une URL.

    Cette empreinte (16 caractères hexadécimaux) sert de nom de fichier sur
    disque. Avantages : pas de problème de caractères spéciaux, longueur
    bornée, et collisions extrêmement improbables.
    """
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]


def charger_index() -> dict:
    """Charge l'index JSON des pages déjà sauvegardées.

    L'index a la forme suivante :
        {
            "<empreinte>": {
                "url": "...",
                "fichier": "abcd...txt",
                "titre": "...",
                "type": "html" | "pdf",
                "date_recuperation": "2026-05-26T10:00:00+00:00"
            },
            ...
        }
    """
    if not FICHIER_INDEX.exists():
        return {}
    try:
        with FICHIER_INDEX.open("r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError:
        logger.warning(
            "Index JSON corrompu (%s) - on repart d'un index vide.",
            FICHIER_INDEX,
        )
        return {}


def sauvegarder_index(index: dict) -> None:
    """Écrit l'index JSON sur disque de façon atomique (écriture dans un
    fichier temporaire puis renommage), pour éviter de corrompre l'index si
    le script est interrompu en pleine écriture (Ctrl-C par exemple).
    """
    FICHIER_INDEX.parent.mkdir(parents=True, exist_ok=True)
    tmp = FICHIER_INDEX.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, indent=2, sort_keys=True)
    tmp.replace(FICHIER_INDEX)


def maintenant_iso() -> str:
    """Horodatage courant au format ISO 8601 (UTC) - utile pour les méta."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Cœur : téléchargement et parsing
# ---------------------------------------------------------------------------


def creer_session() -> requests.Session:
    """Crée une session HTTP avec un User-Agent explicite. Réutiliser la
    même session permet aussi de bénéficier du keep-alive HTTP, ce qui
    accélère le crawl.
    """
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Accept-Language": "fr,fr-FR;q=0.9,en;q=0.5",
        }
    )
    return session


def extraire_titre(soup: BeautifulSoup) -> str:
    """Récupère le titre d'une page HTML (balise ``<title>`` ou premier
    ``<h1>`` à défaut). Renvoie ``"(sans titre)"`` si rien n'est trouvé.
    """
    if soup.title and soup.title.string:
        return soup.title.string.strip()
    h1 = soup.find("h1")
    if h1 and h1.get_text(strip=True):
        return h1.get_text(strip=True)
    return "(sans titre)"


def extraire_texte_visible(soup: BeautifulSoup) -> str:
    """Renvoie le texte « lisible » d'une page HTML.

    On retire d'abord les balises non textuelles (``<script>``, ``<style>``,
    ``<noscript>``) puis on récupère le texte en remplaçant les sauts de
    ligne implicites. Le nettoyage plus profond (suppression du menu, du
    pied de page, etc.) sera effectué dans ``pipeline/extract.py`` ; ici on
    cherche juste à conserver une trace fidèle du contenu brut.
    """
    for balise in soup(["script", "style", "noscript"]):
        balise.decompose()
    texte = soup.get_text(separator="\n")
    lignes = [ligne.strip() for ligne in texte.splitlines()]
    return "\n".join(ligne for ligne in lignes if ligne)


def extraire_liens(soup: BeautifulSoup, url_base: str) -> list[str]:
    """Extrait tous les liens (``<a href=...>``) d'une page, résout les
    chemins relatifs par rapport à l'URL de base, normalise et filtre :

    * on garde uniquement le domaine cible ;
    * on retire les schémas type ``mailto:``, ``javascript:``…
    """
    liens: list[str] = []
    for balise in soup.find_all("a", href=True):
        href = balise["href"].strip()
        if not href:
            continue
        schema = urlparse(href).scheme.lower()
        if schema in SCHEMAS_INTERDITS:
            continue
        url_absolue = normaliser_url(urljoin(url_base, href))
        if url_dans_domaine(url_absolue):
            liens.append(url_absolue)
    return liens


def telecharger(
    session: requests.Session, url: str
) -> tuple[bytes, str] | None:
    """Télécharge le contenu brut d'une URL.

    Renvoie un couple ``(contenu_brut, content_type)`` en cas de succès,
    ``None`` en cas d'erreur (la fonction journalise déjà le problème).

    On utilise ``stream=True`` + ``iter_content`` pour pouvoir couper
    proprement un téléchargement qui dépasserait ``TAILLE_MAX_OCTETS``.
    """
    try:
        reponse = session.get(url, timeout=TIMEOUT_HTTP, stream=True)
    except requests.Timeout:
        logger.warning("Timeout sur %s", url)
        return None
    except requests.RequestException as exc:
        logger.warning("Erreur réseau sur %s : %s", url, exc)
        return None

    if reponse.status_code != 200:
        logger.info("HTTP %s ignoré : %s", reponse.status_code, url)
        reponse.close()
        return None

    content_type = reponse.headers.get("Content-Type", "").split(";")[0].strip().lower()

    morceaux: list[bytes] = []
    taille = 0
    for morceau in reponse.iter_content(chunk_size=8192):
        if not morceau:
            continue
        taille += len(morceau)
        if taille > TAILLE_MAX_OCTETS:
            logger.warning(
                "Fichier trop volumineux (>%d Mo) ignoré : %s",
                TAILLE_MAX_OCTETS // (1024 * 1024),
                url,
            )
            reponse.close()
            return None
        morceaux.append(morceau)
    reponse.close()

    return b"".join(morceaux), content_type


# ---------------------------------------------------------------------------
# Écriture sur disque
# ---------------------------------------------------------------------------


def ecrire_page_html(
    url: str, titre: str, texte: str, content_type: str
) -> Path:
    """Écrit une page HTML extraite sous forme d'un fichier ``.txt``
    structuré : un en-tête de métadonnées « clé: valeur », une ligne
    séparateur ``---``, puis le texte de la page.

    Ce format est volontairement simple : il est lisible à l'œil dans un
    éditeur de texte, et trivial à reparser depuis ``pipeline/extract.py``.
    """
    DOSSIER_RAW.mkdir(parents=True, exist_ok=True)
    chemin = DOSSIER_RAW / f"{empreinte_url(url)}.txt"
    entete = (
        f"url: {url}\n"
        f"titre: {titre}\n"
        f"content_type: {content_type}\n"
        f"date_recuperation: {maintenant_iso()}\n"
        "---\n"
    )
    chemin.write_text(entete + texte, encoding="utf-8")
    return chemin


def ecrire_pdf(url: str, contenu: bytes) -> Path:
    """Sauvegarde un PDF en binaire et écrit un petit fichier ``.meta.json``
    à côté pour conserver l'URL d'origine (le PDF lui-même n'embarque pas
    cette info).
    """
    DOSSIER_RAW.mkdir(parents=True, exist_ok=True)
    nom = empreinte_url(url)
    chemin_pdf = DOSSIER_RAW / f"{nom}.pdf"
    chemin_meta = DOSSIER_RAW / f"{nom}.pdf.meta.json"

    chemin_pdf.write_bytes(contenu)
    meta = {
        "url": url,
        "content_type": "application/pdf",
        "date_recuperation": maintenant_iso(),
    }
    chemin_meta.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return chemin_pdf


# ---------------------------------------------------------------------------
# Boucle principale de crawl (BFS)
# ---------------------------------------------------------------------------


def crawler(
    urls_depart: Iterable[str],
    delai_min: float,
    delai_max: float,
    max_pages: int | None,
) -> None:
    """Parcours en largeur (BFS) du site à partir des URLs de départ.

    Pourquoi BFS et pas DFS ? Sur un site institutionnel, BFS explore
    d'abord les pages proches de l'accueil (souvent les plus importantes),
    ce qui donne un index plus utile même si on interrompt le crawl tôt.
    """
    session = creer_session()
    index = charger_index()

    # Ensemble des URLs déjà vues (file d'attente + index existant).
    deja_vues: set[str] = {entree["url"] for entree in index.values()}
    file_attente: deque[str] = deque()

    for url in urls_depart:
        url_n = normaliser_url(url)
        if url_n not in deja_vues:
            file_attente.append(url_n)
            deja_vues.add(url_n)

    nb_telecharges = 0
    nb_existants = len(index)
    logger.info(
        "Démarrage du crawl - %d URL(s) en file, %d déjà en base.",
        len(file_attente),
        nb_existants,
    )

    try:
        while file_attente:
            if max_pages is not None and nb_telecharges >= max_pages:
                logger.info(
                    "Limite --max-pages atteinte (%d) - arrêt propre.",
                    max_pages,
                )
                break

            url = file_attente.popleft()
            empreinte = empreinte_url(url)

            # Reprise : si l'URL est déjà indexée, on saute (mais on aurait
            # tout de même pu vouloir re-suivre ses liens). Pour rester
            # simple, on considère ici qu'un crawl complet précédent a déjà
            # suivi ces liens.
            if empreinte in index:
                continue

            logger.info("[%d] GET %s", nb_telecharges + 1, url)

            resultat = telecharger(session, url)
            if resultat is None:
                # Petit délai même en cas d'erreur, pour ne pas marteler le
                # serveur si une série d'URLs casse d'affilée.
                time.sleep(random.uniform(delai_min, delai_max))
                continue

            contenu, content_type = resultat

            if content_type in TYPES_HTML:
                # Décodage du HTML : on laisse BeautifulSoup deviner
                # l'encodage, ce qui marche dans 99 % des cas.
                soup = BeautifulSoup(contenu, "html.parser")
                titre = extraire_titre(soup)
                texte = extraire_texte_visible(soup)
                ecrire_page_html(url, titre, texte, content_type)

                index[empreinte] = {
                    "url": url,
                    "fichier": f"{empreinte}.txt",
                    "titre": titre,
                    "type": "html",
                    "date_recuperation": maintenant_iso(),
                }

                # On enfile les nouveaux liens découverts.
                nouveaux = 0
                for lien in extraire_liens(soup, url_base=url):
                    if lien not in deja_vues:
                        deja_vues.add(lien)
                        file_attente.append(lien)
                        nouveaux += 1
                logger.info(
                    "  -> %s (%d nouveaux liens, file: %d)",
                    titre[:80],
                    nouveaux,
                    len(file_attente),
                )

            elif content_type in TYPES_PDF:
                ecrire_pdf(url, contenu)
                index[empreinte] = {
                    "url": url,
                    "fichier": f"{empreinte}.pdf",
                    "titre": url.rsplit("/", 1)[-1] or "(pdf)",
                    "type": "pdf",
                    "date_recuperation": maintenant_iso(),
                }
                logger.info("  -> PDF sauvegardé (%d octets)", len(contenu))

            else:
                logger.info(
                    "  -> type %s ignoré (ni HTML ni PDF)", content_type or "?"
                )
                # On note tout de même l'URL dans l'index pour ne pas la
                # redemander à la prochaine exécution.
                index[empreinte] = {
                    "url": url,
                    "fichier": None,
                    "titre": None,
                    "type": content_type or "inconnu",
                    "date_recuperation": maintenant_iso(),
                }

            nb_telecharges += 1

            # Sauvegarde régulière de l'index : si on perd le processus
            # (Ctrl-C, coupure réseau), on conserve l'essentiel.
            if nb_telecharges % 10 == 0:
                sauvegarder_index(index)
                logger.info(
                    "Index sauvegardé (%d entrées au total).", len(index)
                )

            # Politesse : on ne tape pas le serveur en boucle serrée.
            time.sleep(random.uniform(delai_min, delai_max))

    except KeyboardInterrupt:
        logger.warning("Interruption clavier - sauvegarde de l'index.")
    finally:
        sauvegarder_index(index)
        logger.info(
            "Fin du crawl : %d pages téléchargées cette session, "
            "%d entrées au total dans l'index.",
            nb_telecharges,
            len(index),
        )


# ---------------------------------------------------------------------------
# Entrée en ligne de commande
# ---------------------------------------------------------------------------


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Scraper du site RCNC (https://rcnc.gouv.nc).",
    )
    parser.add_argument(
        "--start-url",
        default=URL_DEPART_DEFAUT,
        help=f"URL de départ du crawl (par défaut : {URL_DEPART_DEFAUT}).",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=None,
        help="Nombre maximal de pages à télécharger (utile pour tester).",
    )
    parser.add_argument(
        "--delay-min",
        type=float,
        default=DELAI_MIN_DEFAUT,
        help="Délai minimum entre deux requêtes (secondes).",
    )
    parser.add_argument(
        "--delay-max",
        type=float,
        default=DELAI_MAX_DEFAUT,
        help="Délai maximum entre deux requêtes (secondes).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.delay_min < 0 or args.delay_max < args.delay_min:
        logger.error(
            "Délais invalides : delay-min=%.2f, delay-max=%.2f",
            args.delay_min,
            args.delay_max,
        )
        return 2

    DOSSIER_RAW.mkdir(parents=True, exist_ok=True)
    logger.info("Dossier de sortie : %s", DOSSIER_RAW)

    crawler(
        urls_depart=[args.start_url],
        delai_min=args.delay_min,
        delai_max=args.delay_max,
        max_pages=args.max_pages,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
