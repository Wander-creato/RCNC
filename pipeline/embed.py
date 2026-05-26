"""Indexe les chunks dans ChromaDB avec sentence-transformers.

Ce script lit `data/processed/chunks_all.json`, genere les embeddings
avec le modele multilingue, puis alimente la collection ChromaDB
persistante `rcnc_normes`.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import chromadb
from sentence_transformers import SentenceTransformer
from tqdm import tqdm

RACINE_PROJET = Path(__file__).resolve().parents[1]
FICHIER_CHUNKS = RACINE_PROJET / "data" / "processed" / "chunks_all.json"
DOSSIER_VECTORSTORE = RACINE_PROJET / "vectorstore"
NOM_COLLECTION = "rcnc_normes"
MODELE_EMBEDDING = "paraphrase-multilingual-mpnet-base-v2"
TAILLE_BATCH = 32


def configurer_logs() -> None:
    """Configure les logs console."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def charger_chunks() -> list[dict[str, Any]]:
    """Charge les chunks depuis chunks_all.json."""
    if not FICHIER_CHUNKS.exists():
        logging.error("Fichier introuvable: %s", FICHIER_CHUNKS)
        return []

    try:
        contenu = json.loads(FICHIER_CHUNKS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as erreur:
        logging.error("Impossible de lire chunks_all.json: %s", erreur)
        return []

    if not isinstance(contenu, list):
        logging.error("Format invalide: chunks_all.json doit etre une liste JSON.")
        return []

    chunks_valides: list[dict[str, Any]] = []
    for chunk in contenu:
        if not isinstance(chunk, dict):
            continue
        if "chunk_id" not in chunk or "texte" not in chunk:
            continue
        chunks_valides.append(chunk)

    return chunks_valides


def creer_collection() -> chromadb.Collection:
    """Cree ou recupere la collection ChromaDB avec distance cosine."""
    DOSSIER_VECTORSTORE.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(DOSSIER_VECTORSTORE))
    collection = client.get_or_create_collection(
        name=NOM_COLLECTION,
        metadata={"hnsw:space": "cosine"},
    )
    return collection


def chunks_deja_indexes(collection: chromadb.Collection) -> set[str]:
    """Recupere les ids deja presents en base pour l'idempotence."""
    try:
        resultat = collection.get(include=[])
    except Exception as erreur:  # noqa: BLE001 - message explicite pour debutant
        logging.warning("Impossible de lire les IDs existants: %s", erreur)
        return set()

    ids = resultat.get("ids", []) if isinstance(resultat, dict) else []
    return set(ids)


def preparer_batch(chunks_batch: list[dict[str, Any]]) -> tuple[list[str], list[str], list[dict[str, Any]]]:
    """Prepare ids, documents et metadonnees d'un batch de chunks."""
    ids: list[str] = []
    documents: list[str] = []
    metadonnees: list[dict[str, Any]] = []

    for chunk in chunks_batch:
        ids.append(str(chunk["chunk_id"]))
        documents.append(str(chunk.get("texte", "")))
        metadonnees.append(
            {
                "url_source": str(chunk.get("url_source", "")),
                "titre_page": str(chunk.get("titre_page", "Sans titre")),
                "index_chunk": int(chunk.get("index_chunk", 0)),
                "nb_caracteres": int(chunk.get("nb_caracteres", 0)),
            }
        )

    return ids, documents, metadonnees


def indexer_chunks() -> None:
    """Indexe uniquement les nouveaux chunks dans la collection ChromaDB."""
    chunks = charger_chunks()
    if not chunks:
        logging.warning("Aucun chunk a indexer.")
        return

    logging.info("Chargement du modele d'embedding: %s", MODELE_EMBEDDING)
    modele = SentenceTransformer(MODELE_EMBEDDING)

    collection = creer_collection()
    ids_existants = chunks_deja_indexes(collection)

    nouveaux_chunks = [chunk for chunk in chunks if str(chunk["chunk_id"]) not in ids_existants]
    nb_deja_presents = len(chunks) - len(nouveaux_chunks)

    logging.info("Chunks dans le fichier: %d", len(chunks))
    logging.info("Deja presents en base: %d", nb_deja_presents)
    logging.info("Nouveaux chunks a indexer: %d", len(nouveaux_chunks))

    if not nouveaux_chunks:
        logging.info("Rien a ajouter. Total collection: %d", collection.count())
        return

    for debut in tqdm(range(0, len(nouveaux_chunks), TAILLE_BATCH), desc="Indexation"):
        fin = debut + TAILLE_BATCH
        batch = nouveaux_chunks[debut:fin]
        ids, documents, metadonnees = preparer_batch(batch)
        embeddings = modele.encode(documents, batch_size=TAILLE_BATCH, show_progress_bar=False)

        collection.add(
            ids=ids,
            embeddings=embeddings.tolist(),
            documents=documents,
            metadatas=metadonnees,
        )

    total_collection = collection.count()
    logging.info("----- Resume indexation -----")
    logging.info("Nouveaux chunks indexes: %d", len(nouveaux_chunks))
    logging.info("Chunks deja presents: %d", nb_deja_presents)
    logging.info("Total documents en base: %d", total_collection)


if __name__ == "__main__":
    configurer_logs()
    indexer_chunks()
