"""Interface Streamlit de RCNC.ai.

Cette application permet de poser des questions en langage naturel
sur le RCNC, puis affiche une reponse sourcee issue du moteur RAG.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import streamlit as st

RACINE_PROJET = Path(__file__).resolve().parents[1]
if str(RACINE_PROJET) not in sys.path:
    sys.path.append(str(RACINE_PROJET))

from rag.query import poser_question  # noqa: E402


EXEMPLES_QUESTIONS = [
    "Quelle vitesse de vent cyclonique pour une construction a Noumea ?",
    "Mon materiau vient d'Australie, ai-je besoin d'un agrement RCNC ?",
    "Quelles sont les exigences PEB pour l'isolation d'une toiture ?",
    "Qu'est-ce que le RCNC et a qui s'applique-t-il ?",
]


def initialiser_etat_session() -> None:
    """Initialise les variables persistantes de l'interface."""
    if "historique" not in st.session_state:
        st.session_state.historique = []
    if "question_en_cours" not in st.session_state:
        st.session_state.question_en_cours = False
    if "question_texte" not in st.session_state:
        st.session_state.question_texte = ""


def afficher_entete() -> None:
    """Affiche le titre et les informations principales."""
    st.title("RCNC.ai")
    st.subheader(
        "Assistant réglementaire — Référentiel de la Construction de la Nouvelle-Calédonie"
    )
    st.caption("Version beta — Données issues de rcnc.gouv.nc")


def afficher_historique() -> None:
    """Affiche les echanges precedents de la session."""
    historique: list[dict[str, Any]] = st.session_state.historique
    if not historique:
        return

    st.markdown("### Historique de la session")
    for echange in reversed(historique):
        with st.container(border=True):
            st.markdown(f"**Question :** {echange['question']}")
            st.markdown(echange["reponse"])

            sources = echange.get("sources", [])
            if sources:
                st.caption("Sources (resume) :")
                for source in sources:
                    titre = source.get("titre_page", "Sans titre")
                    url = source.get("url_source", "")
                    extrait = source.get("extrait", "")
                    st.markdown(f"- {titre} — {url}")
                    if extrait:
                        st.caption(extrait[:150])


def afficher_exemples_si_vide() -> None:
    """Affiche des questions exemples cliquables au demarrage."""
    if st.session_state.historique:
        return

    st.markdown("### Exemples de questions")
    colonnes = st.columns(2)
    for index, question_exemple in enumerate(EXEMPLES_QUESTIONS):
        colonne = colonnes[index % 2]
        if colonne.button(question_exemple, key=f"exemple_{index}", use_container_width=True):
            st.session_state.question_texte = question_exemple


def afficher_sources(sources: list[dict[str, str]]) -> None:
    """Affiche la section de sources consultees."""
    st.markdown("### Sources consultees")
    if not sources:
        st.info("Aucune source exploitable n'a ete retournee.")
        return

    for source in sources:
        titre = source.get("titre_page", "Sans titre")
        url = source.get("url_source", "")
        extrait = source.get("extrait", "")

        with st.container(border=True):
            st.markdown(f"**{titre}**")
            st.markdown(f"[{url}]({url})")
            st.caption(extrait[:150])


def lancer_recherche(question: str) -> dict[str, Any]:
    """Execute la requete RAG avec gestion simple des erreurs."""
    try:
        return poser_question(question)
    except Exception as erreur:  # noqa: BLE001 - message explicite pour debutant
        return {
            "reponse": f"Erreur pendant la generation de la reponse: {erreur}",
            "sources": [],
            "question": question,
            "modele_utilise": "aucun",
        }


def afficher_formulaire_principal() -> None:
    """Affiche la zone de saisie et declenche le traitement."""
    st.markdown("### Votre question")
    question = st.text_area(
        "Posez votre question sur la réglementation RCNC...",
        key="question_texte",
        height=120,
    )

    bouton_clique = st.button(
        "Poser la question",
        disabled=st.session_state.question_en_cours,
        use_container_width=True,
    )

    if not bouton_clique:
        return

    question = question.strip()
    if not question:
        st.warning("Merci de saisir une question avant de lancer la recherche.")
        return

    st.session_state.question_en_cours = True
    with st.spinner("Recherche en cours dans le RCNC..."):
        resultat = lancer_recherche(question)
    st.session_state.question_en_cours = False

    reponse = str(resultat.get("reponse", ""))
    sources = list(resultat.get("sources", []))
    modele = str(resultat.get("modele_utilise", "inconnu"))

    with st.container(border=True):
        st.markdown("### Reponse")
        st.markdown(reponse)
        st.caption(f"Modele utilise : {modele}")

    afficher_sources(sources)

    st.session_state.historique.append(
        {
            "question": question,
            "reponse": reponse,
            "sources": sources,
        }
    )


def afficher_pied_page() -> None:
    """Affiche l'avertissement legal en bas de page."""
    st.divider()
    st.warning(
        "RCNC.ai est un outil d'aide à la compréhension. Pour toute décision "
        "engageant la conformité d'un ouvrage, consultez le pôle RCNC de la "
        "DAPM ou un professionnel certifié."
    )


def main() -> None:
    """Point d'entree Streamlit."""
    st.set_page_config(page_title="RCNC.ai", layout="wide")
    initialiser_etat_session()
    afficher_entete()
    afficher_historique()
    afficher_exemples_si_vide()
    afficher_formulaire_principal()
    afficher_pied_page()


if __name__ == "__main__":
    main()
