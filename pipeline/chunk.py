"""Decoupe les pages nettoyees en chunks pour le RAG.

Ce script lit les fichiers JSON de `data/processed/` (hors chunks_all.json),
decoupe chaque texte en morceaux de taille cible, puis genere
`data/processed/chunks_all.json`.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from statistics import mean
from typing import Any

RACINE_PROJET = Path(__file__).resolve().parents[1]
DOSSIER_PROCESSED = RACINE_PROJET / "data" / "processed"
FICHIER_CHUNKS = DOSSIER_PROCESSED / "chunks_all.json"

TOKENS_CIBLE = 400
TOKENS_MAX = 600
TOKENS_OVERLAP = 50

CARACTERES_PAR_TOKEN = 4
TAILLE_CIBLE = TOKENS_CIBLE * CARACTERES_PAR_TOKEN  # ~1600
TAILLE_MAX = TOKENS_MAX * CARACTERES_PAR_TOKEN  # ~2400
TAILLE_OVERLAP = TOKENS_OVERLAP * CARACTERES_PAR_TOKEN  # ~200


def configurer_logs() -> None:
    """Configure les logs console."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def chercher_coupure_paragraphe(texte: str, debut: int, fin_min: int, fin_max: int) -> int:
    """Cherche une coupure sur double saut de ligne, sinon renvoie -1."""
    zone = texte[debut:fin_max]
    position_locale = zone.rfind("\n\n", max(0, fin_min - debut))
    if position_locale == -1:
        return -1
    return debut + position_locale + 2


def choisir_position_fin(texte: str, debut: int) -> int:
    """Choisit la fin ideale d'un chunk, en priorisant les paragraphes."""
    longueur = len(texte)
    fin_cible = min(debut + TAILLE_CIBLE, longueur)
    fin_max = min(debut + TAILLE_MAX, longueur)

    if fin_max >= longueur:
        return longueur

    fin_paragraphe = chercher_coupure_paragraphe(texte, debut, fin_cible, fin_max)
    if fin_paragraphe != -1 and fin_paragraphe > debut:
        return fin_paragraphe

    # Deuxieme chance: chercher un paragraphe juste avant la cible.
    zone_avant = texte[debut:fin_cible]
    position_locale = zone_avant.rfind("\n\n")
    if position_locale != -1:
        fin_avant = debut + position_locale + 2
        if fin_avant > debut:
            return fin_avant

    # Fallback: coupure arbitraire au max.
    return fin_max


def decouper_texte_en_chunks(texte: str) -> list[str]:
    """Decoupe le texte en respectant taille cible/max et overlap."""
    texte = texte.strip()
    if not texte:
        return []

    morceaux: list[str] = []
    debut = 0
    longueur = len(texte)

    while debut < longueur:
        fin = choisir_position_fin(texte, debut)
        chunk = texte[debut:fin].strip()
        if chunk:
            morceaux.append(chunk)

        if fin >= longueur:
            break

        nouveau_debut = max(0, fin - TAILLE_OVERLAP)
        if nouveau_debut <= debut:
            nouveau_debut = fin
        debut = nouveau_debut

    return morceaux


def construire_chunk_id(cle_source: str, index_chunk: int) -> str:
    """Construit un identifiant de chunk stable base sur source + index."""
    empreinte = hashlib.sha1(cle_source.encode("utf-8")).hexdigest()[:10]
    return f"rcnc_{empreinte}_chunk_{index_chunk:03d}"


def charger_pages_traitees() -> list[dict[str, Any]]:
    """Charge tous les JSON de pages nettoyees."""
    if not DOSSIER_PROCESSED.exists():
        logging.error("Dossier introuvable: %s", DOSSIER_PROCESSED)
        return []

    pages: list[dict[str, Any]] = []
    for chemin in sorted(DOSSIER_PROCESSED.glob("*.json")):
        if chemin.name == "chunks_all.json":
            continue
        try:
            contenu = json.loads(chemin.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as erreur:
            logging.warning("JSON ignore (%s): %s", chemin.name, erreur)
            continue
        if not isinstance(contenu, dict):
            logging.warning("Format inattendu ignore: %s", chemin.name)
            continue
        pages.append(contenu)
    return pages


def generer_tous_les_chunks() -> None:
    """Genere les chunks globaux et ecrit chunks_all.json."""
    pages = charger_pages_traitees()
    chunks_globaux: list[dict[str, Any]] = []
    tailles_chunks: list[int] = []

    for page in pages:
        texte = str(page.get("texte_propre", "")).strip()
        if not texte:
            continue

        url_source = str(page.get("url", ""))
        nom_fichier_source = str(page.get("nom_fichier_source", "source-inconnue"))
        cle_source = url_source if url_source else nom_fichier_source
        titre_page = str(page.get("titre", "Sans titre"))

        morceaux = decouper_texte_en_chunks(texte)
        total_chunks = len(morceaux)

        for index, morceau in enumerate(morceaux, start=1):
            chunk_id = construire_chunk_id(cle_source, index)
            chunk = {
                "chunk_id": chunk_id,
                "url_source": url_source,
                "titre_page": titre_page,
                "texte": morceau,
                "nb_caracteres": len(morceau),
                "index_chunk": index,
                "total_chunks_page": total_chunks,
            }
            chunks_globaux.append(chunk)
            tailles_chunks.append(len(morceau))

        logging.info(
            "Page chunkee: '%s' | chunks=%d",
            titre_page,
            total_chunks,
        )

    DOSSIER_PROCESSED.mkdir(parents=True, exist_ok=True)
    FICHIER_CHUNKS.write_text(
        json.dumps(chunks_globaux, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    moyenne = mean(tailles_chunks) if tailles_chunks else 0
    logging.info("----- Resume chunking -----")
    logging.info("Pages traitees: %d", len(pages))
    logging.info("Chunks total: %d", len(chunks_globaux))
    logging.info("Taille moyenne des chunks (caracteres): %.1f", moyenne)
    logging.info("Fichier de sortie: %s", FICHIER_CHUNKS)


if __name__ == "__main__":
    configurer_logs()
    generer_tous_les_chunks()
