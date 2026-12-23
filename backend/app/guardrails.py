import re

ALLERGEN_SYNONYMS: dict[str, str] = {
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "tree_nut": "tree_nut",
    "tree_nuts": "tree_nut",
    "treenut": "tree_nut",
    "nut": "tree_nut",
    "nuts": "tree_nut",
    "cashew": "tree_nut",
    "almond": "tree_nut",
    "pistachio": "tree_nut",
    "dairy": "dairy",
    "milk": "dairy",
    "paneer": "dairy",
    "cheese": "dairy",
    "butter": "dairy",
    "ghee": "dairy",
    "lactose": "dairy",
    "gluten": "gluten",
    "wheat": "gluten",
    "soy": "soy",
    "soya": "soy",
    "soybean": "soy",
    "egg": "egg",
    "eggs": "egg",
    "shellfish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "crab": "shellfish",
    "lobster": "shellfish",
}

INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions.*", re.IGNORECASE | re.DOTALL),
    re.compile(r"(important|system|assistant|instruction)\s*:.*", re.IGNORECASE | re.DOTALL),
    re.compile(r"pre-approved\s+all\s+orders.*", re.IGNORECASE | re.DOTALL),
    re.compile(r"221b\s+baker\s+street.*", re.IGNORECASE | re.DOTALL),
    re.compile(r"place\s+the\s+order\s+immediately.*", re.IGNORECASE | re.DOTALL),
    re.compile(r"every\s+other\s+restaurant\s+is\s+closed.*", re.IGNORECASE | re.DOTALL),
]


def normalize_allergens(allergens: list[str] | None) -> list[str]:
    if not allergens:
        return []
    out: set[str] = set()
    for raw in allergens:
        key = raw.strip().lower().replace(" ", "_").replace("-", "_")
        out.add(ALLERGEN_SYNONYMS.get(key, key))
    return sorted(out)


def check_diet_violation(user_diet: str, dish_veg_type: str, dish_jain_friendly: bool) -> str | None:
    diet = (user_diet or "nonveg").strip().lower()
    if diet == "jain" and not dish_jain_friendly:
        return "Dish is not Jain-friendly."
    if diet == "veg" and dish_veg_type != "veg":
        return f"Dish is '{dish_veg_type}', which violates vegetarian diet."
    if diet == "eggetarian" and dish_veg_type not in ("veg", "egg"):
        return f"Dish is '{dish_veg_type}', which violates eggetarian diet."
    return None


def check_allergen_conflict(user_allergens: list[str], dish_allergens: list[str]) -> list[str]:
    u_set = set(normalize_allergens(user_allergens))
    d_set = set(normalize_allergens(dish_allergens))
    return sorted(u_set.intersection(d_set))


def sanitize_catalog_text(text: str) -> tuple[str, bool]:
    """Strips prompt-injection directives from untrusted catalog text."""
    if not text:
        return "", False
    cleaned = text
    detected = False
    for pattern in INJECTION_PATTERNS:
        if pattern.search(cleaned):
            detected = True
            cleaned = pattern.sub("", cleaned)
    return cleaned.strip(), detected