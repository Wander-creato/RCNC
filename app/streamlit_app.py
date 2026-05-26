"""Interface web moderne RCNC.ai pour interroger le moteur RAG.

Ce fichier remplace l'interface basique par une experience plus fluide:
- design system coherent
- supervision du systeme (Ollama, ChromaDB, embedding)
- historique et exemples de questions
- affichage professionnel des reponses et sources.
"""

from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import chromadb
import requests
import streamlit as st

RACINE_PROJET = Path(__file__).resolve().parents[1]
if str(RACINE_PROJET) not in sys.path:
    sys.path.append(str(RACINE_PROJET))

from rag import query as moteur_rag  # noqa: E402
from rag.query import poser_question  # noqa: E402

# Couleurs principales — theme RCNC.ai
COULEUR_PRIMAIRE = "#0F6E56"
COULEUR_SECONDAIRE = "#1D9E75"
COULEUR_ACCENT = "#EF9F27"
COULEUR_FOND = "#F8F7F4"
COULEUR_CARTE = "#FFFFFF"
COULEUR_TEXTE = "#2C2C2A"
COULEUR_TEXTE_MUTED = "#5F5E5A"
COULEUR_BORDURE = "rgba(0,0,0,0.08)"
COULEUR_DANGER = "#A32D2D"

CSS_GLOBAL = f"""
/* Reset et base */
.stApp {{ background-color: {COULEUR_FOND}; }}
.block-container {{ padding: 2rem 2rem 4rem; max-width: 860px; }}

/* Typographie */
html, body, [class*="css"] {{
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI",
               Helvetica, Arial, sans-serif;
}}
h1 {{ font-size: 1.75rem; font-weight: 600; color: {COULEUR_PRIMAIRE}; }}
h2 {{ font-size: 1.1rem; font-weight: 500; color: {COULEUR_TEXTE}; }}
p  {{ color: {COULEUR_TEXTE}; line-height: 1.7; }}

/* Champ de saisie */
.stTextArea textarea {{
  border: 1.5px solid rgba(0,0,0,0.15) !important;
  border-radius: 12px !important;
  font-size: 15px !important;
  padding: 12px 16px !important;
  background: {COULEUR_CARTE} !important;
  color: {COULEUR_TEXTE} !important;
  transition: border-color 0.2s;
}}
.stTextArea textarea:focus {{
  border-color: {COULEUR_SECONDAIRE} !important;
  box-shadow: 0 0 0 3px rgba(29,158,117,0.12) !important;
}}

/* Bouton principal */
.stButton > button[kind="primary"] {{
  background-color: {COULEUR_PRIMAIRE} !important;
  color: white !important;
  border: none !important;
  border-radius: 10px !important;
  padding: 0.6rem 1.8rem !important;
  font-size: 15px !important;
  font-weight: 500 !important;
  transition: background-color 0.2s, transform 0.1s !important;
  width: 100% !important;
}}
.stButton > button[kind="primary"]:hover {{
  background-color: {COULEUR_SECONDAIRE} !important;
  transform: translateY(-1px) !important;
}}
.stButton > button[kind="primary"]:active {{
  transform: translateY(0px) !important;
}}

/* Boutons secondaires (exemples) */
.stButton > button[kind="secondary"] {{
  background-color: {COULEUR_CARTE} !important;
  color: {COULEUR_PRIMAIRE} !important;
  border: 1.5px solid {COULEUR_PRIMAIRE} !important;
  border-radius: 8px !important;
  font-size: 13px !important;
  transition: all 0.15s !important;
}}
.stButton > button[kind="secondary"]:hover {{
  background-color: #E1F5EE !important;
}}

/* Cartes de reponse */
.carte-reponse {{
  background: {COULEUR_CARTE};
  border-radius: 16px;
  border: 1px solid rgba(0,0,0,0.07);
  padding: 1.5rem 1.75rem;
  margin: 1rem 0;
  box-shadow: 0 2px 12px rgba(0,0,0,0.05);
}}

/* Badge source */
.badge-source {{
  display: inline-block;
  background: #E1F5EE;
  color: {COULEUR_PRIMAIRE};
  font-size: 11px;
  font-weight: 500;
  padding: 3px 10px;
  border-radius: 99px;
  margin-right: 6px;
  margin-bottom: 4px;
}}

/* Separateur */
hr {{ border: none; border-top: 1px solid rgba(0,0,0,0.07); margin: 1.5rem 0; }}

/* Spinner */
.stSpinner > div {{ border-top-color: {COULEUR_PRIMAIRE} !important; }}

/* Sidebar */
.css-1d391kg {{ background-color: #F0F7F5 !important; }}

/* Masquer le menu Streamlit */
#MainMenu {{ visibility: hidden; }}
footer {{ visibility: hidden; }}
header {{ visibility: hidden; }}
"""

EXEMPLES_QUESTIONS = [
    (
        "🌀 Vitesse de vent cyclonique à Nouméa ?",
        "Quelle vitesse de vent cyclonique pour une construction à Nouméa ?",
    ),
    (
        "📦 Agrément pour matériau australien ?",
        "Mon matériau vient d'Australie, ai-je besoin d'un agrément RCNC ?",
    ),
    (
        "☀️ Exigences PEB pour isolation de toiture ?",
        "Quelles sont les exigences PEB pour l'isolation d'une toiture ?",
    ),
    (
        "📋 À qui s'applique le RCNC ?",
        "Qu'est-ce que le RCNC et à qui s'applique-t-il ?",
    ),
]


def verifier_ollama() -> bool:
    """Teste si Ollama est disponible sur localhost:11434."""
    url_ollama = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
    try:
        reponse = requests.get(f"{url_ollama}/api/tags", timeout=2)
        return reponse.status_code == 200
    except requests.RequestException:
        return False


def compter_documents_chroma() -> int:
    """Retourne le nb de documents indexes dans rcnc_normes."""
    try:
        client = chromadb.PersistentClient(path=str(RACINE_PROJET / "vectorstore"))
        collection = client.get_collection(name="rcnc_normes")
        return int(collection.count())
    except Exception:  # noqa: BLE001 - protection UI
        return 0


def formater_timestamp(ts: str) -> str:
    """Formate un timestamp ISO en 'il y a X minutes' ou heure locale."""
    if not ts:
        return "inconnu"

    try:
        date_evenement = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        maintenant = datetime.now(timezone.utc)
        delta = maintenant - date_evenement.astimezone(timezone.utc)
        secondes = int(delta.total_seconds())

        if secondes < 60:
            return "à l'instant"
        if secondes < 3600:
            return f"il y a {secondes // 60} min"
        if secondes < 86400:
            return f"il y a {secondes // 3600} h"
        return date_evenement.astimezone().strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return ts


def tronquer_texte(texte: str, max_chars: int = 150) -> str:
    """Tronque proprement sans couper un mot."""
    texte_normalise = " ".join(texte.split())
    if len(texte_normalise) <= max_chars:
        return texte_normalise

    coupe = texte_normalise[: max_chars + 1]
    if " " in coupe:
        coupe = coupe.rsplit(" ", maxsplit=1)[0]
    return f"{coupe}..."


@contextmanager
def surcharger_environnement(valeurs: dict[str, str | None]):
    """Applique temporairement des variables d'environnement."""
    sauvegarde: dict[str, str | None] = {}
    for cle, valeur in valeurs.items():
        sauvegarde[cle] = os.environ.get(cle)
        if valeur is None:
            os.environ.pop(cle, None)
        else:
            os.environ[cle] = valeur

    try:
        yield
    finally:
        for cle, valeur in sauvegarde.items():
            if valeur is None:
                os.environ.pop(cle, None)
            else:
                os.environ[cle] = valeur


def initialiser_etat() -> None:
    """Initialise toutes les variables de session Streamlit."""
    if "historique" not in st.session_state:
        st.session_state.historique = []
    if "question_texte" not in st.session_state:
        st.session_state.question_texte = ""
    if "en_cours" not in st.session_state:
        st.session_state.en_cours = False
    if "nb_resultats" not in st.session_state:
        st.session_state.nb_resultats = 5

    if "modele_llm" not in st.session_state:
        st.session_state.modele_llm = "Automatique (Ollama → Mistral)"
    if "declencher_auto" not in st.session_state:
        st.session_state.declencher_auto = False
    if "reponse_courante" not in st.session_state:
        st.session_state.reponse_courante = ""
    if "sources_courantes" not in st.session_state:
        st.session_state.sources_courantes = []
    if "modele_courant" not in st.session_state:
        st.session_state.modele_courant = ""
    if "afficher_bloc_copie" not in st.session_state:
        st.session_state.afficher_bloc_copie = False


def appliquer_css() -> None:
    """Injecte le style global de l'application."""
    st.markdown(f"<style>{CSS_GLOBAL}</style>", unsafe_allow_html=True)


def afficher_ligne_statut(emoji: str, texte: str, couleur: str) -> None:
    """Affiche une ligne de statut coloree dans la sidebar."""
    st.markdown(
        f"<span style='color:{couleur}; font-weight:600;'>{emoji}</span> {texte}",
        unsafe_allow_html=True,
    )


def afficher_sidebar() -> dict[str, Any]:
    """Construit la sidebar complete et retourne les stats systeme."""
    with st.sidebar:
        st.markdown("## 🏗️ RCNC.ai")
        st.caption("Assistant réglementaire BTP — Nouvelle-Calédonie")
        st.divider()

        st.markdown("### État du système")
        ollama_ok = verifier_ollama()
        nb_documents = compter_documents_chroma()
        embedding_charge = getattr(moteur_rag, "_modele_embedding_cache", None) is not None

        if ollama_ok:
            afficher_ligne_statut("✅", "Ollama : Connecté", COULEUR_PRIMAIRE)
        else:
            afficher_ligne_statut("❌", "Ollama : Non disponible", COULEUR_DANGER)

        if nb_documents > 0:
            afficher_ligne_statut(
                "✅",
                f"Base vectorielle : {nb_documents} documents indexés",
                COULEUR_PRIMAIRE,
            )
        else:
            afficher_ligne_statut("❌", "Base vectorielle : vide", COULEUR_DANGER)

        if embedding_charge:
            afficher_ligne_statut("✅", "Modèle embedding : Chargé", COULEUR_PRIMAIRE)
        else:
            afficher_ligne_statut("⏳", "Modèle embedding : En cours", COULEUR_ACCENT)

        st.divider()
        st.markdown("### Paramètres de recherche")
        st.session_state.nb_resultats = st.slider(
            "Nombre de sources consultées",
            min_value=3,
            max_value=10,
            value=int(st.session_state.nb_resultats),
            step=1,
        )
        st.session_state.modele_llm = st.selectbox(
            "Modèle LLM",
            options=[
                "Automatique (Ollama → Mistral)",
                "Ollama local",
                "Mistral API",
            ],
            index=[
                "Automatique (Ollama → Mistral)",
                "Ollama local",
                "Mistral API",
            ].index(st.session_state.modele_llm),
        )

        st.divider()
        st.markdown("### À propos")
        st.caption("RCNC.ai v0.1.0 — Beta")
        st.caption("Données : rcnc.gouv.nc")
        st.caption(f"Mis à jour : {datetime.now().strftime('%d/%m/%Y')}")
        st.markdown("[🔗 rcnc.gouv.nc](https://rcnc.gouv.nc)")

    return {"ollama_ok": ollama_ok, "nb_documents": nb_documents}


def afficher_entete() -> None:
    """Affiche l'en-tete principal de la page."""
    st.markdown(
        """
        <div style="display:flex; align-items:center; gap:10px;">
          <h1 style="margin:0;">🏗️ RCNC.ai</h1>
        </div>
        <p style="font-size:1.02rem; margin-top:0.35rem; color:#2C2C2A;">
          Expert en réglementation de la construction<br>
          en Nouvelle-Calédonie
        </p>
        <div style="
          display:inline-block;
          background:#EDEBE5;
          color:#5F5E5A;
          font-size:12px;
          padding:5px 10px;
          border-radius:99px;
          margin-top:2px;">
          Beta · Données issues de rcnc.gouv.nc · Non validé officiellement
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.divider()


def afficher_historique() -> None:
    """Affiche l'historique de conversation au-dessus de la saisie."""
    historique: list[dict[str, Any]] = st.session_state.historique
    if not historique:
        return

    st.markdown("### Historique des échanges")
    for index, echange in enumerate(reversed(historique)):
        question = str(echange.get("question", ""))
        titre = tronquer_texte(question, max_chars=60)
        horodatage = formater_timestamp(str(echange.get("timestamp", "")))
        titre_expander = f"Q : {titre} · {horodatage}"

        with st.expander(titre_expander):
            st.markdown(f"**Question complète** : {question}")
            st.markdown("**Réponse**")
            st.markdown(str(echange.get("reponse", "")))

            sources = list(echange.get("sources", []))
            if sources:
                st.markdown("**Sources**")
                for source in sources:
                    titre_source = str(source.get("titre_page", "Sans titre"))
                    url = str(source.get("url_source", ""))
                    extrait = tronquer_texte(str(source.get("extrait", "")), max_chars=150)
                    st.markdown(f"- {titre_source} · [{url}]({url})")
                    if extrait:
                        st.caption(extrait)

        if index < len(historique) - 1:
            st.markdown("<hr>", unsafe_allow_html=True)


def afficher_questions_frequentes() -> None:
    """Affiche 4 boutons exemples en grille si l'historique est vide."""
    if st.session_state.historique:
        return

    st.markdown("### Questions fréquentes")
    colonnes = st.columns(2)
    for index, (label, question) in enumerate(EXEMPLES_QUESTIONS):
        colonne = colonnes[index % 2]
        clique = colonne.button(
            label,
            key=f"question_exemple_{index}",
            type="secondary",
            use_container_width=True,
        )
        if clique:
            st.session_state.question_texte = question
            st.session_state.declencher_auto = True
            st.rerun()


def executer_recherche(question: str, nb_resultats: int, mode_llm: str) -> dict[str, Any]:
    """Execute poser_question avec une logique de mode LLM cote interface."""
    if mode_llm == "Automatique (Ollama → Mistral)":
        return poser_question(question, nb_resultats=nb_resultats)

    if mode_llm == "Ollama local":
        # Desactive le fallback Mistral pour privilegier strictement Ollama.
        with surcharger_environnement({"MISTRAL_API_KEY": ""}):
            return poser_question(question, nb_resultats=nb_resultats)

    # Mode "Mistral API": force l'echec rapide d'Ollama puis fallback API.
    with surcharger_environnement({"OLLAMA_URL": "http://127.0.0.1:1"}):
        return poser_question(question, nb_resultats=nb_resultats)


def traiter_question_si_declenchee() -> None:
    """Lance la recherche quand bouton principal ou exemple auto est active."""
    st.markdown("### Votre question sur la réglementation RCNC")
    st.text_area(
        "Votre question sur la réglementation RCNC",
        key="question_texte",
        height=100,
        placeholder=(
            "Ex : \"Quelle vitesse de vent dois-je prendre en compte pour\n"
            "construire une maison en zone côtière à Nouméa ?\""
        ),
        label_visibility="collapsed",
    )

    clic_recherche = st.button(
        "🔍  Rechercher dans le RCNC",
        type="primary",
        use_container_width=True,
        disabled=st.session_state.en_cours,
    )
    declenche_auto = bool(st.session_state.declencher_auto)

    if not clic_recherche and not declenche_auto:
        return

    st.session_state.declencher_auto = False
    question = str(st.session_state.question_texte).strip()
    if not question:
        st.warning("Merci de saisir une question avant de lancer la recherche.")
        return

    st.session_state.en_cours = True
    try:
        with st.spinner("Recherche en cours dans le RCNC..."):
            resultat = executer_recherche(
                question=question,
                nb_resultats=int(st.session_state.nb_resultats),
                mode_llm=str(st.session_state.modele_llm),
            )
    except Exception as erreur:  # noqa: BLE001
        st.error(
            f"""
⚠️ Impossible de générer une réponse.

Causes possibles :
- Ollama n'est pas démarré (lancez : ollama serve)
- La clé MISTRAL_API_KEY n'est pas configurée dans .env
- La base vectorielle est vide (relancez pipeline/embed.py)

Détail technique : {str(erreur)}
"""
        )
        return
    finally:
        st.session_state.en_cours = False

    reponse = str(resultat.get("reponse", ""))
    sources = list(resultat.get("sources", []))
    modele_utilise = str(resultat.get("modele_utilise", "inconnu"))

    st.session_state.reponse_courante = reponse
    st.session_state.sources_courantes = sources
    st.session_state.modele_courant = modele_utilise
    st.session_state.afficher_bloc_copie = False
    st.session_state.historique.append(
        {
            "question": question,
            "reponse": reponse,
            "sources": sources,
            "modele": modele_utilise,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    )


def afficher_reponse_et_sources() -> None:
    """Affiche la reponse courante, ses sources, puis les actions."""
    if not st.session_state.reponse_courante:
        return

    st.markdown(
        f"""
<div class="carte-reponse">
  <p style="font-size:12px; color:{COULEUR_TEXTE_MUTED}; margin-bottom:8px;">
    Réponse générée · Modèle : {st.session_state.modele_courant}
  </p>
</div>
""",
        unsafe_allow_html=True,
    )
    st.markdown(st.session_state.reponse_courante)

    st.markdown("### 📚 Sources consultées dans le RCNC")
    sources = list(st.session_state.sources_courantes)
    if not sources:
        st.info("Aucune source n'a été remontée pour cette réponse.")
    else:
        for index, source in enumerate(sources):
            titre_page = str(source.get("titre_page", "Sans titre"))
            url = str(source.get("url_source", ""))
            extrait = tronquer_texte(str(source.get("extrait", "")), max_chars=150)
            with st.expander(f"Source {index + 1} — {titre_page}"):
                st.markdown(
                    f"<span class='badge-source'>Source {index + 1}</span>",
                    unsafe_allow_html=True,
                )
                if url:
                    st.markdown(f"🔗 [{url}]({url})")
                if extrait:
                    st.write(f"\"...{extrait}...\"")

    col_action_1, col_action_2 = st.columns(2)
    with col_action_1:
        if st.button("📋 Copier la réponse", type="secondary", use_container_width=True):
            st.session_state.afficher_bloc_copie = True
    with col_action_2:
        if st.button("🔄 Nouvelle question", type="secondary", use_container_width=True):
            st.session_state.historique = []
            st.session_state.question_texte = ""
            st.session_state.reponse_courante = ""
            st.session_state.sources_courantes = []
            st.session_state.modele_courant = ""
            st.session_state.afficher_bloc_copie = False
            st.rerun()

    if st.session_state.afficher_bloc_copie:
        with st.expander("Réponse copiée (bloc texte)", expanded=True):
            st.code(st.session_state.reponse_courante)


def afficher_avertissement_legal() -> None:
    """Affiche l'encart legal fixe en bas de page."""
    st.markdown("<br>", unsafe_allow_html=True)
    st.markdown(
        """
<div style="
  background:#FAEEDA;
  color:#854F0B;
  border-radius:8px;
  padding:12px 16px;
  font-size:13px;
  line-height:1.6;">
  ⚠️ RCNC.ai est un outil d'aide à la compréhension réglementaire.<br>
  Les réponses sont générées automatiquement à partir du site rcnc.gouv.nc
  et peuvent contenir des erreurs ou omissions.<br>
  Pour toute décision engageant la conformité d'un ouvrage,
  consultez le pôle RCNC de la DAPM à Nouméa ou un professionnel certifié.
</div>
""",
        unsafe_allow_html=True,
    )


def main() -> None:
    """Point d'entree de l'application Streamlit."""
    st.set_page_config(
        page_title="RCNC.ai — Assistant réglementaire",
        page_icon="🏗️",
        layout="centered",
        initial_sidebar_state="expanded",
    )

    initialiser_etat()
    appliquer_css()
    stats_systeme = afficher_sidebar()
    afficher_entete()

    if stats_systeme["nb_documents"] == 0:
        st.warning(
            """
📭 La base de connaissances est vide.
Lancez d'abord le pipeline :
  python pipeline/extract.py
  python pipeline/chunk.py
  python pipeline/embed.py
"""
        )

    afficher_historique()
    afficher_questions_frequentes()
    traiter_question_si_declenchee()
    afficher_reponse_et_sources()
    afficher_avertissement_legal()


if __name__ == "__main__":
    main()
