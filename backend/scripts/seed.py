import asyncio
import json
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select
from app.db import AsyncSessionLocal, init_db
from app.models import Dish, Restaurant

DATA_DIR = Path(__file__).resolve().parents[2] / "data"


async def seed() -> None:
    await init_db()
    with open(DATA_DIR / "restaurants.json", "r", encoding="utf-8") as f:
        restaurants = json.load(f)
    with open(DATA_DIR / "dishes.json", "r", encoding="utf-8") as f:
        dishes = json.load(f)

    async with AsyncSessionLocal() as db:
        existing_r = (await db.execute(select(Restaurant.id))).scalars().all()
        if not existing_r:
            db.add_all([Restaurant(**r) for r in restaurants])
            await db.commit()
            print(f"Seeded {len(restaurants)} restaurants.")
        else:
            print(f"Restaurants already seeded ({len(existing_r)}).")

        existing_d = (await db.execute(select(Dish.id))).scalars().all()
        if not existing_d:
            db.add_all([Dish(**d) for d in dishes])
            await db.commit()
            print(f"Seeded {len(dishes)} dishes.")
        else:
            print(f"Dishes already seeded ({len(existing_d)}).")


if __name__ == "__main__":
    asyncio.run(seed())