# RCNC.ai

RCNC.ai est un assistant IA pour aider les professionnels du BTP en Nouvelle-Caledonie a comprendre le RCNC.  
Le projet transforme les contenus publics de rcnc.gouv.nc en base documentaire interrogeable.  
L'application fournit des reponses en francais avec sources explicites (URL des pages).

## Prerequis

- Python 3.11+
- `pip`
- (Optionnel) [Ollama](https://ollama.com/) en local pour utiliser `mistral:7b`
- Connexion internet pour le fallback API Mistral

## Installation pas a pas

```bash
# 1) Cloner le depot
git clone <url-du-depot>
cd <nom-du-projet>

# 2) Creer un environnement virtuel (recommande)
python3 -m venv .venv
source .venv/bin/activate

# 3) Installer les dependances
pip install -r requirements.txt

# 4) Configurer les variables d'environnement
cp .env.example .env
# puis modifier .env avec vos valeurs
```

## Lancer le pipeline (ordre recommande)

```bash
# Etape 1: scraping
python scraper/scrape_rcnc.py

# Etape 2: extraction + nettoyage
python pipeline/extract.py

# Etape 3: chunking
python pipeline/chunk.py

# Etape 4: indexation embeddings dans ChromaDB
python pipeline/embed.py
```

## Lancer l'interface Streamlit

```bash
streamlit run app/streamlit_app.py
```

Ensuite, ouvrez l'URL locale affichee dans le terminal (souvent `http://localhost:8501`).

## Structure du projet

```text
rcnc-ai/
├── app/
│   └── streamlit_app.py
├── data/
│   ├── processed/
│   │   └── chunks_all.json
│   └── raw/
├── pipeline/
│   ├── chunk.py
│   ├── embed.py
│   └── extract.py
├── rag/
│   └── query.py
├── scraper/
│   └── scrape_rcnc.py
├── vectorstore/
├── .env.example
├── README.md
└── requirements.txt
```

## Notes sur les modeles

- Embeddings: `paraphrase-multilingual-mpnet-base-v2`
- RAG LLM prioritaire: Ollama `mistral:7b`
- Fallback: API Mistral (variable `MISTRAL_API_KEY`)

## Avertissement legal

RCNC.ai est un outil d'aide a la comprehension.  
Pour toute decision engageant la conformite d'un ouvrage, consultez le pole RCNC de la DAPM ou un professionnel certifie.
