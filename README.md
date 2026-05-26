# RCNC.ai

**Assistant IA pour la réglementation du BTP en Nouvelle-Calédonie**

RCNC.ai est un assistant en langage naturel qui répond à des questions sur
le **Référentiel de la Construction de la Nouvelle-Calédonie** (~1 700
normes et 450 textes spécifiques au territoire : normes para-cycloniques,
PEB tropicale, agréments matériaux, adaptations des Eurocodes…).

Les réponses sont **systématiquement sourcées** : pour chaque réponse,
l'utilisateur voit le titre des pages utilisées et le lien vers le texte
officiel sur [rcnc.gouv.nc](https://rcnc.gouv.nc).

> ⚠️ Les réponses sont basées sur le RCNC public. Elles n'engagent pas la
> responsabilité du projet : **consultez un professionnel pour validation**
> sur tout projet réel.

---

## Architecture

```
rcnc-ai/
├── data/
│   ├── raw/          # pages HTML / PDF bruts récupérés par le scraper
│   └── processed/    # texte nettoyé, chunké, prêt à indexer
├── vectorstore/      # base ChromaDB persistante (embeddings + métadonnées)
├── scraper/
│   └── scrape_rcnc.py    # Étape 1 — collecte du contenu de rcnc.gouv.nc
├── pipeline/
│   ├── extract.py        # Étape 2a — nettoyage + extraction métadonnées
│   ├── chunk.py          # Étape 2b — découpage sémantique en chunks
│   └── embed.py          # Étape 3 — embeddings + indexation ChromaDB
├── rag/
│   └── query.py          # Étape 4 — RAG : question -> réponse sourcée
├── app/
│   └── streamlit_app.py  # Étape 5 — interface web
├── requirements.txt
└── README.md
```

Stack technique :

| Composant            | Choix                                                    |
| -------------------- | -------------------------------------------------------- |
| Scraping             | `requests` + `beautifulsoup4`                            |
| Extraction PDF       | `pdfplumber`                                             |
| Embeddings           | `sentence-transformers` (`paraphrase-multilingual-mpnet-base-v2`) |
| Base vectorielle     | `chromadb` (persistante sur disque)                      |
| LLM                  | Ollama + `mistral:7b` (local) — fallback API Mistral     |
| Interface            | Streamlit                                                |

---

## Installation

Python **3.11+** requis.

```bash
# 1. Récupérer le code
git clone <repo>
cd rcnc-ai

# 2. (Recommandé) Créer un environnement virtuel
python -m venv .venv
source .venv/bin/activate     # Windows : .venv\Scripts\activate

# 3. Installer les dépendances
pip install -r requirements.txt
```

Si vous utilisez le LLM local : installez **[Ollama](https://ollama.com/)**
puis :

```bash
ollama pull mistral:7b
```

Pour le fallback API Mistral, créez un fichier `.env` à la racine :

```bash
MISTRAL_API_KEY=sk-...
```

---

## Utilisation (Phase 1)

```bash
# Étape 1 — Scraping du site officiel (~quelques dizaines de minutes selon le réseau)
python scraper/scrape_rcnc.py

# Étape 2 — Extraction + chunking  (à venir)
python pipeline/extract.py
python pipeline/chunk.py

# Étape 3 — Embeddings + indexation ChromaDB  (à venir)
python pipeline/embed.py

# Étape 5 — Lancer l'interface web  (à venir)
streamlit run app/streamlit_app.py
```

### Options utiles du scraper

```bash
# Limiter à 20 pages pour tester rapidement la mise en place
python scraper/scrape_rcnc.py --max-pages 20

# Crawl plus poli (délai 2-4 s entre deux requêtes)
python scraper/scrape_rcnc.py --delay-min 2 --delay-max 4

# Partir d'une sous-section précise
python scraper/scrape_rcnc.py --start-url https://rcnc.gouv.nc/peb
```

Le scraper est **idempotent** : si vous l'interrompez (Ctrl-C) et le
relancez, il reprend là où il s'était arrêté grâce à
`data/raw/_index.json`.

---

## État d'avancement

- [x] Étape 1 — Scraper récursif `scraper/scrape_rcnc.py`
- [ ] Étape 2a — `pipeline/extract.py`
- [ ] Étape 2b — `pipeline/chunk.py`
- [ ] Étape 3  — `pipeline/embed.py`
- [ ] Étape 4  — `rag/query.py`
- [ ] Étape 5  — `app/streamlit_app.py`

---

## Conventions de code

- Tout en **français** (commentaires, variables, fonctions).
- Chaque fichier commence par un **docstring** expliquant son rôle.
- **Pas de clé API en dur** : tout passe par des variables d'environnement
  via `python-dotenv`.
- Code volontairement simple — c'est aussi un projet d'apprentissage.
