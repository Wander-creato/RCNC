"""Moteur RAG RCNC.ai: recherche de chunks puis generation de reponse.

Ce module expose `poser_question(question, nb_resultats=5)` et applique
la sequence suivante:
1) embedding de la question
2) recherche des chunks pertinents dans ChromaDB
3) construction d'un prompt augmente
4) appel du LLM (Ollama puis fallback Mistral API)
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

import chromadb
import requests
from dotenv import load_dotenv
from sentence_transformers import SentenceTransformer

RACINE_PROJET = Path(__file__).resolve().parents[1]
DOSSIER_VECTORSTORE = RACINE_PROJET / "vectorstore"
NOM_COLLECTION = "rcnc_normes"
MODELE_EMBEDDING = "paraphrase-multilingual-mpnet-base-v2"

PROMPT_SYSTEME_EXACT = """
Tu es RCNC.ai, un assistant expert en réglementation de la construction en Nouvelle-Calédonie.

Tu réponds UNIQUEMENT en te basant sur le Référentiel de la Construction de la Nouvelle-Calédonie (RCNC) et les documents fournis ci-dessous.

Règles importantes :

- Si la réponse ne figure pas dans les documents, dis clairement : "Je n'ai pas trouvé d'information sur ce sujet dans le RCNC disponible."
- Ne jamais inventer une norme, un chiffre ou une obligation.
- Cite toujours la page source de tes informations (URL).
- Réponds en français, avec un langage clair et accessible à un artisan.
- Pour les normes techniques (vitesses de vent, seuils énergétiques, etc.), donne les valeurs exactes telles qu'elles apparaissent dans les documents.
""".strip()

_modele_embedding_cache: SentenceTransformer | None = None


def configurer_logs() -> None:
    """Configure les logs de ce module."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def charger_modele_embedding() -> SentenceTransformer:
    """Charge le modele d'embedding en cache local."""
    global _modele_embedding_cache
    if _modele_embedding_cache is None:
        logging.info("Chargement modele embedding: %s", MODELE_EMBEDDING)
        _modele_embedding_cache = SentenceTransformer(MODELE_EMBEDDING)
    return _modele_embedding_cache


def ouvrir_collection_chroma() -> chromadb.Collection:
    """Ouvre la collection ChromaDB persistante."""
    client = chromadb.PersistentClient(path=str(DOSSIER_VECTORSTORE))
    return client.get_collection(name=NOM_COLLECTION)


def recuperer_documents(question: str, nb_resultats: int) -> list[dict[str, Any]]:
    """Recupere les chunks les plus pertinents depuis ChromaDB."""
    if not question.strip():
        return []

    modele = charger_modele_embedding()
    embedding_question = modele.encode([question])[0].tolist()
    collection = ouvrir_collection_chroma()

    resultats = collection.query(
        query_embeddings=[embedding_question],
        n_results=nb_resultats,
        include=["documents", "metadatas"],
    )

    documents = resultats.get("documents", [[]])[0]
    metadonnees = resultats.get("metadatas", [[]])[0]

    documents_structures: list[dict[str, Any]] = []
    for texte_chunk, meta in zip(documents, metadonnees):
        meta = meta or {}
        documents_structures.append(
            {
                "url_source": str(meta.get("url_source", "")),
                "titre_page": str(meta.get("titre_page", "Sans titre")),
                "texte_chunk": str(texte_chunk),
            }
        )
    return documents_structures


def construire_prompt_augmente(question: str, documents: list[dict[str, Any]]) -> str:
    """Construit le prompt final (systeme + documents + question)."""
    blocs_documents: list[str] = []
    for index, doc in enumerate(documents, start=1):
        blocs_documents.append(
            "\n".join(
                [
                    f"### Document {index} — Source : {doc['url_source']} Page : {doc['titre_page']}",
                    "",
                    doc["texte_chunk"],
                ]
            )
        )

    section_documents = "\n\n".join(blocs_documents) if blocs_documents else "(Aucun document retrouve)"

    prompt = (
        f"{PROMPT_SYSTEME_EXACT}\n\n"
        "[DOCUMENTS DE RÉFÉRENCE]\n\n"
        f"{section_documents}\n\n"
        "[FIN DES DOCUMENTS]\n\n"
        f"Question : {question}"
    )
    return prompt


def generer_reponse_ollama(prompt: str) -> str:
    """Interroge Ollama local via API HTTP."""
    url_ollama = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
    modele_ollama = os.getenv("OLLAMA_MODEL", "mistral:7b")

    url_generate = f"{url_ollama}/api/generate"
    payload = {
        "model": modele_ollama,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.1},
    }

    reponse = requests.post(url_generate, json=payload, timeout=120)
    reponse.raise_for_status()
    donnees = reponse.json()
    texte = str(donnees.get("response", "")).strip()
    if not texte:
        raise RuntimeError("Ollama a retourne une reponse vide.")
    return texte


def generer_reponse_mistral_api(prompt: str) -> str:
    """Interroge l'API Mistral en fallback."""
    cle_api = os.getenv("MISTRAL_API_KEY", "").strip()
    if not cle_api:
        raise RuntimeError("MISTRAL_API_KEY absente dans les variables d'environnement.")

    modele_mistral = os.getenv("MISTRAL_MODEL", "mistral-small-latest")
    texte = ""

    # SDK recente (mistralai >= 1.x)
    try:
        from mistralai import Mistral  # type: ignore

        client = Mistral(api_key=cle_api)
        reponse = client.chat.complete(
            model=modele_mistral,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
        )
        message = reponse.choices[0].message
        contenu = getattr(message, "content", "")
        if isinstance(contenu, list):
            texte = " ".join(
                bloc.text
                for bloc in contenu
                if hasattr(bloc, "text") and getattr(bloc, "text", "")
            ).strip()
        else:
            texte = str(contenu).strip()
    except Exception:
        # SDK ancienne (mistralai 0.x): API MistralClient
        try:
            from mistralai.client import MistralClient  # type: ignore
            from mistralai.models.chat_completion import ChatMessage  # type: ignore
        except Exception as erreur_import:
            raise RuntimeError(
                "SDK mistralai incompatible. Installez une version recente "
                "avec: pip install --upgrade mistralai"
            ) from erreur_import

        client_legacy = MistralClient(api_key=cle_api)
        try:
            reponse_legacy = client_legacy.chat(
                model=modele_mistral,
                messages=[ChatMessage(role="user", content=prompt)],
                temperature=0.1,
            )
        except TypeError:
            # Certaines versions legacy ne supportent pas temperature.
            reponse_legacy = client_legacy.chat(
                model=modele_mistral,
                messages=[ChatMessage(role="user", content=prompt)],
            )
        texte = str(reponse_legacy.choices[0].message.content).strip()

    if not texte:
        raise RuntimeError("L'API Mistral a retourne une reponse vide.")
    return texte


def construire_sources(documents: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Prepare la liste de sources retournee a l'interface."""
    sources: list[dict[str, str]] = []
    for doc in documents:
        extrait = doc["texte_chunk"][:150].strip().replace("\n", " ")
        sources.append(
            {
                "url_source": doc["url_source"],
                "titre_page": doc["titre_page"],
                "extrait": extrait,
            }
        )
    return sources


def poser_question(question: str, nb_resultats: int = 5) -> dict[str, Any]:
    """
    Retourne un dict avec :
    - "reponse": str (texte genere par le LLM)
    - "sources": list[dict] (url_source, titre_page, extrait de texte)
    - "question": str (question originale)
    - "modele_utilise": str ("ollama/mistral" ou "mistral-api")
    """
    load_dotenv()

    question = question.strip()
    if not question:
        return {
            "reponse": "Merci de saisir une question.",
            "sources": [],
            "question": question,
            "modele_utilise": "aucun",
        }

    try:
        documents = recuperer_documents(question, nb_resultats=nb_resultats)
    except Exception as erreur:  # noqa: BLE001 - message explicite pour debutant
        return {
            "reponse": (
                "Erreur pendant la recherche documentaire dans la base vectorielle: "
                f"{erreur}"
            ),
            "sources": [],
            "question": question,
            "modele_utilise": "aucun",
        }

    prompt = construire_prompt_augmente(question, documents)
    sources = construire_sources(documents)

    try:
        reponse = generer_reponse_ollama(prompt)
        return {
            "reponse": reponse,
            "sources": sources,
            "question": question,
            "modele_utilise": "ollama/mistral",
        }
    except Exception as erreur_ollama:  # noqa: BLE001
        logging.warning("Ollama indisponible, fallback API Mistral: %s", erreur_ollama)

    try:
        reponse = generer_reponse_mistral_api(prompt)
        return {
            "reponse": reponse,
            "sources": sources,
            "question": question,
            "modele_utilise": "mistral-api",
        }
    except Exception as erreur_mistral:  # noqa: BLE001
        return {
            "reponse": (
                "Impossible de generer une reponse: Ollama indisponible et fallback "
                f"Mistral API en erreur ({erreur_mistral})."
            ),
            "sources": sources,
            "question": question,
            "modele_utilise": "aucun",
        }


if __name__ == "__main__":
    configurer_logs()
    exemple = poser_question("Qu'est-ce que le RCNC ?")
    print(exemple["reponse"])
