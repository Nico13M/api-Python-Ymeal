# api-Python-Ymeal

API Python du projet **Ymeal** : génération de recettes personnalisées par IA à partir des ingrédients disponibles, et outils d'import / d'inspection de la base de données PostgreSQL.

- **Framework** : FastAPI (servi par Gunicorn + Uvicorn)
- **LLM** : via [OpenRouter](https://openrouter.ai) (client `openai`), modèle par défaut `google/gemma-4-31b-it:free`
- **Base de données** : PostgreSQL (SQLAlchemy + psycopg)
- **Déploiement** : Scalingo (`Procfile`)

## Structure

```
.
├── app.py                 # Application FastAPI (routes /api/*)
├── recipe_service.py      # Construction du prompt + appel OpenRouter
├── import_ingredients.py  # Import CSV OpenFoodFacts -> table public.ingredient
├── db_schema_inspect.py   # Affiche schémas, tables, colonnes et clés étrangères
├── DB_SCHEMA.md           # Documentation du schéma de la BDD
├── requirements.txt       # Dépendances Python
├── Procfile               # Commande de démarrage (Scalingo)
└── .env.exemple           # Modèle des variables d'environnement
```

## Installation

Prérequis : Python 3.10+.

```bash
git clone <url-du-repo>
cd api-Python-Ymeal

python3 -m venv myenv
source myenv/bin/activate      # Windows : myenv\Scripts\activate

pip install -r requirements.txt
```

## Configuration

Copier le fichier d'exemple puis renseigner les valeurs :

```bash
cp .env.exemple .env
```

| Variable             | Obligatoire | Description                                                                      |
|----------------------|-------------|----------------------------------------------------------------------------------|
| `OPENROUTER_API_KEY` | Oui (API)   | Clé API OpenRouter ([obtenir une clé](https://openrouter.ai/keys))              |
| `OPENROUTER_MODELS`  | Non         | Modèles essayés dans l'ordre, séparés par des virgules ; on passe au suivant si l'un échoue ou répond vide. Défaut : `DEFAULT_MODELS` dans `recipe_service.py` (`meta/muse-ember-1.1:free` en premier) |
| `DATABASE_URL`       | Oui (scripts BDD) | URL PostgreSQL, ex. `postgresql://user:password@localhost:5432/ymeal`. Les préfixes `postgres://` sont convertis automatiquement. |

> Le fichier `.env` est ignoré par Git : ne jamais y committer de secrets.

## Lancer l'API

En développement (rechargement automatique) :

```bash
uvicorn app:app --reload
```

Comme en production :

```bash
gunicorn -k uvicorn.workers.UvicornWorker app:app
```

L'API est disponible sur http://localhost:8000 et la documentation interactive (Swagger) sur http://localhost:8000/docs.

## Endpoints

### `GET /api/health`

Vérifie que l'API répond.

```json
{ "status": "ok" }
```

### `POST /api/predict`

Génère une recette en français (nom, ingrédients, étapes, liste de courses, estimation de prix).

**Corps de la requête**

| Champ                   | Type        | Défaut  | Description                                               |
|-------------------------|-------------|---------|-----------------------------------------------------------|
| `ingredient_search`     | string      | `""`    | Ingrédients saisis librement, séparés par des virgules    |
| `ingredients_selected`  | string[]    | `[]`    | Ingrédients sélectionnés                                  |
| `frigo`                 | bool        | `false` | Les ingrédients sont déjà dans le frigo                   |
| `nombre_personne`       | int (1–20)  | `2`     | Nombre de portions                                        |
| `difficulte`            | string      | `""`    | Niveau souhaité (ex. `facile`)                            |
| `type_plat`             | string      | `""`    | Type de plat (ex. `plat principal`, `dessert`)            |
| `temps_minutes`         | int (1–300) | `null`  | Temps maximum de préparation                              |
| `contexte_personnel`    | string      | `""`    | Contexte libre (ex. `repas rapide après le sport`)        |
| `regime`                | string      | `""`    | Régime alimentaire (ex. `végétarien`, `halal`)            |
| `ingredients_interdits` | string[]    | `[]`    | Allergènes / ingrédients à exclure                        |

Au moins un ingrédient (via `ingredient_search` ou `ingredients_selected`) est requis. Les doublons sont supprimés.

**Exemple**

```bash
curl -X POST http://localhost:8000/api/predict \
  -H "Content-Type: application/json" \
  -d '{
        "ingredient_search": "tomate, oignon",
        "ingredients_selected": ["pâtes", "parmesan"],
        "nombre_personne": 4,
        "difficulte": "facile",
        "temps_minutes": 30,
        "regime": "végétarien",
        "ingredients_interdits": ["noix"]
      }'
```

**Réponse**

```json
{
  "recipe": "### Recette\n- Nom : ...",
  "model": "google/gemma-4-31b-it:free"
}
```

**Codes d'erreur**

| Code  | Cause                                                          |
|-------|----------------------------------------------------------------|
| `400` | Aucun ingrédient fourni ou paramètre invalide                  |
| `422` | Corps de requête invalide (validation Pydantic)                |
| `500` | `OPENROUTER_API_KEY` manquante                                 |
| `502` | Erreur lors de l'appel au LLM                                  |

### Frontend

Les routes `/`, `/styles.css` et `/script.js` servent les fichiers statiques d'un dossier `frontend/` situé **à côté** de ce dépôt (`../frontend`). Ces routes ne fonctionnent que si ce dossier existe.

## Scripts base de données

Ces scripts utilisent la variable `DATABASE_URL`.

### Inspecter le schéma

```bash
python db_schema_inspect.py
```

Affiche la base connectée, les tables, colonnes et clés étrangères. Le schéma actuel est documenté dans [DB_SCHEMA.md](DB_SCHEMA.md).

### Importer les ingrédients

Importe un CSV OpenFoodFacts nettoyé dans `public.ingredient` (upsert sur `slug`).

```bash
# Aperçu sans écrire en base
python import_ingredients.py --dry-run

# Import (CSV par défaut : ../data/openfoodfacts_clean.csv)
python import_ingredients.py

# Avec un CSV spécifique
python import_ingredients.py --csv chemin/vers/fichier.csv
```

## Déploiement (Scalingo)

Le `Procfile` lance l'application :

```
web: gunicorn -k uvicorn.workers.UvicornWorker app:app
```

Définir les variables d'environnement sur Scalingo (`DATABASE_URL` est fournie automatiquement par l'addon PostgreSQL) :

```bash
scalingo --app <nom-app> env-set OPENROUTER_API_KEY=sk-or-v1-...
# Optionnel : sans OPENROUTER_MODELS, la liste par defaut du code est utilisee
scalingo --app <nom-app> env-unset OPENROUTER_MODEL
```
