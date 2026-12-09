import logging
import os
import time
from typing import List, Optional, Tuple

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

logger = logging.getLogger(__name__)

# Modeles gratuits OpenRouter, du meilleur au moins bon (benchmark du 09/12/2026 sur le prompt Ymeal :
# fiabilite, vitesse, respect du format, du regime et des ingredients interdits).
# On essaie le suivant si le precedent echoue (503/429/504, timeout) ou renvoie une reponse vide.
#   1. meta/muse-ember-1.1          : 4/4 reussites, ~5 s, tres bonne qualite
#   2. google/gemma-4-31b-it        : bonne qualite mais souvent sature (503/504)
#   3. particle-ai/particle-1       : correct, limite de debit frequente (429)
#   4. nvidia/nemotron-3-ultra      : fiable mais lent (~60 s), dernier recours
DEFAULT_MODELS = [
    "meta/muse-ember-1.1:free",
    "google/gemma-4-31b-it:free",
    "particle-ai/particle-1:free",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
]

# OPENROUTER_MODELS (liste separee par des virgules) remplace la liste par defaut.
_env_models = [m.strip() for m in os.getenv("OPENROUTER_MODELS", "").split(",") if m.strip()]
MODELS: List[str] = _env_models or DEFAULT_MODELS
MODEL = MODELS[0]  # conserve pour compatibilite

PER_MODEL_TIMEOUT_S = float(os.getenv("OPENROUTER_TIMEOUT_S", "45"))
TOTAL_BUDGET_S = float(os.getenv("OPENROUTER_TOTAL_BUDGET_S", "100"))
# Plusieurs de ces modeles "raisonnent" avant de repondre : sans budget suffisant
# et sans limiter ce raisonnement, la reponse finale arrive vide.
MAX_TOKENS = 1500
REASONING = {"effort": "low", "exclude": True}

_client: Optional[OpenAI] = None


def _get_client() -> OpenAI:
    global _client
    if _client is None:
        api_key = os.getenv("OPENROUTER_API_KEY")
        if not api_key:
            raise RuntimeError("OPENROUTER_API_KEY est manquante dans le fichier .env")

        _client = OpenAI(
            base_url="https://openrouter.ai/api/v1",
            api_key=api_key,
            # Pas de nouvel essai sur le meme modele : on bascule directement sur le suivant.
            max_retries=0,
        )

    return _client


def build_prompt(
    ingredients: List[str],
    servings: int,
    personal_context: str = "",
    diet: str = "",
    forbidden_ingredients: Optional[List[str]] = None,
    difficulty: str = "",
    dish_type: str = "",
    max_time_minutes: Optional[int] = None,
    use_fridge: bool = False,
) -> str:
    forbidden_ingredients = forbidden_ingredients or []

    ingredients_str = ", ".join(ingredients) if ingredients else "Aucun ingredient fourni"
    forbidden_str = ", ".join(forbidden_ingredients) if forbidden_ingredients else "Aucun"
    diet_str = diet.strip() if diet else "Aucun"
    context_str = personal_context.strip() if personal_context else "Aucun"
    difficulty_str = difficulty.strip() if difficulty else "Aucune"
    dish_type_str = dish_type.strip() if dish_type else "Aucun"
    time_str = f"{max_time_minutes} minutes" if max_time_minutes else "Aucune"
    fridge_str = "Oui" if use_fridge else "Non"

    return f"""
Tu es un assistant cuisine.

Contraintes obligatoires :
- Regime alimentaire : {diet_str}
- Ingredients interdits (allergenes/exclusions) : {forbidden_str}
- Nombre de personnes : {servings}
- Contexte personnel utilisateur : {context_str}
- Niveau de difficulte souhaite : {difficulty_str}
- Type de plat souhaite : {dish_type_str}
- Temps max souhaite : {time_str}
- Ingredients deja dans le frigo : {fridge_str}
- Utilise en priorite les ingredients disponibles.
- N'utilise JAMAIS un ingredient interdit.
- Si le regime impose une contrainte (ex: vegetarien => pas de viande/poisson ; halal => pas de porc/alcool), respecte-la strictement.
- Si une contrainte rend la recette impossible avec les ingredients disponibles, propose une alternative faisable en expliquant quoi acheter.

Ingredients disponibles :
{ingredients_str}

Format de reponse (respecte exactement ces sections) :

### Recette
- Nom :
- Temps total :
- Niveau :
- Portions : {servings}

### Ingredients (quantites pour {servings} personnes)
- ...

### Etapes
1) ...
2) ...

### A acheter (si manquant, max 10 items)
- item - quantite

### Estimation prix (indicatif)
- ingredient - prix estime
- ...
- Total recette - prix estime

Important :
- Prix : donne une estimation simple en euros (fourchette ou valeur approximative), sans inventer de source.
- Verifie que rien n'enfreint le regime ni les interdits.
Reponds en francais.
""".strip()


def generate_recipe(
    ingredients: List[str],
    servings: int,
    personal_context: str = "",
    diet: str = "",
    forbidden_ingredients: Optional[List[str]] = None,
    difficulty: str = "",
    dish_type: str = "",
    max_time_minutes: Optional[int] = None,
    use_fridge: bool = False,
) -> str:
    recipe, _model = generate_recipe_with_model(
        ingredients=ingredients,
        servings=servings,
        personal_context=personal_context,
        diet=diet,
        forbidden_ingredients=forbidden_ingredients,
        difficulty=difficulty,
        dish_type=dish_type,
        max_time_minutes=max_time_minutes,
        use_fridge=use_fridge,
    )
    return recipe


def generate_recipe_with_model(
    ingredients: List[str],
    servings: int,
    personal_context: str = "",
    diet: str = "",
    forbidden_ingredients: Optional[List[str]] = None,
    difficulty: str = "",
    dish_type: str = "",
    max_time_minutes: Optional[int] = None,
    use_fridge: bool = False,
) -> Tuple[str, str]:
    """Genere une recette en essayant les modeles dans l'ordre. Renvoie (recette, modele utilise)."""
    if servings <= 0:
        raise ValueError("Le nombre de personnes (servings) doit etre > 0.")

    prompt = build_prompt(
        ingredients=ingredients,
        servings=servings,
        personal_context=personal_context,
        diet=diet,
        forbidden_ingredients=forbidden_ingredients,
        difficulty=difficulty,
        dish_type=dish_type,
        max_time_minutes=max_time_minutes,
        use_fridge=use_fridge,
    )

    client = _get_client()
    started = time.monotonic()
    errors: List[str] = []

    for model in MODELS:
        remaining = TOTAL_BUDGET_S - (time.monotonic() - started)
        if remaining <= 5:
            errors.append(f"{model}: budget de temps epuise")
            break

        try:
            response = client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                max_tokens=MAX_TOKENS,
                temperature=0.7,
                timeout=min(PER_MODEL_TIMEOUT_S, remaining),
                extra_body={"reasoning": REASONING},
                extra_headers={
                    "HTTP-Referer": "http://localhost",
                    "X-Title": "Recettes - API",
                },
            )
            content = (response.choices[0].message.content or "").strip() if response.choices else ""
        except Exception as exc:  # 503 / 429 / 504 / timeout...
            errors.append(f"{model}: {str(exc)[:120]}")
            logger.warning("Modele %s en echec, bascule sur le suivant : %s", model, exc)
            continue

        if content:
            return content, model

        errors.append(f"{model}: reponse vide")
        logger.warning("Modele %s : reponse vide, bascule sur le suivant", model)

    raise RuntimeError(
        "Le service de generation de recettes est sature, reessaie dans un instant. "
        f"Details : {' | '.join(errors)}"
    )
