import asyncio
import hashlib
import json
import math
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import AsyncSessionLocal
from app.guardrails import (
    check_allergen_conflict,
    check_diet_violation,
    sanitize_catalog_text,
)
from app.models import CartItem, Dish, Order, OrderConfirmation, Restaurant, User

ORDER_LIFECYCLE = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
CANCELLABLE_STATES = {"PLACED", "ACCEPTED"}

# In-memory SSE subscriber queues keyed by order_id (used in Step 4 for live tracking)
order_subscribers: dict[str, list[asyncio.Queue]] = {}


class CommerceError(Exception):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}

    def to_dict(self) -> dict:
        return {"ok": False, "error_code": self.code, "message": self.message, "details": self.details}


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def travel_minutes(user: User, restaurant: Restaurant) -> int:
    dist = haversine_km(user.lat, user.lng, restaurant.lat, restaurant.lng)
    return max(5, min(35, round(dist * 2.5) + 5))


def compute_cart_hash(items: list[dict]) -> str:
    canonical = sorted(
        [{"dish_id": i["dish_id"], "quantity": i["quantity"], "price": i["unit_price"]} for i in items],
        key=lambda x: x["dish_id"],
    )
    return hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()


async def search_restaurants(
    db: AsyncSession,
    user: User,
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    open_only: bool = True,
    limit: int = 10,
) -> dict:
    target_city = city or user.city
    stmt = select(Restaurant).where(func.lower(Restaurant.city) == target_city.strip().lower())
    if open_only:
        stmt = stmt.where(Restaurant.is_open.is_(True))
    if cuisine:
        stmt = stmt.where(func.lower(Restaurant.cuisine).contains(cuisine.strip().lower()))
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)

    restaurants = (await db.execute(stmt)).scalars().all()
    q_lower = query.strip().lower() if query else None

    results = []
    for r in restaurants:
        t_mins = travel_minutes(user, r)
        dishes = (await db.execute(select(Dish).where(Dish.restaurant_id == r.id))).scalars().all()

        # Filter to dishes safe for this user's diet & allergens
        safe_dishes = []
        for d in dishes:
            if check_diet_violation(user.diet, d.veg_type, d.jain_friendly):
                continue
            if check_allergen_conflict(user.allergens, d.allergens):
                continue
            if max_price is not None and d.price > max_price:
                continue
            if min_spice is not None and d.spice_level < min_spice:
                continue
            if max_spice is not None and d.spice_level > max_spice:
                continue
            dish_eta = d.prep_minutes + t_mins
            if max_eta is not None and dish_eta > max_eta:
                continue
            safe_dishes.append((d, dish_eta))

        if q_lower:
            name_match = q_lower in r.name.lower() or q_lower in r.cuisine.lower()
            matching_dishes = [pair for pair in safe_dishes if q_lower in pair[0].name.lower()]
            if not name_match and not matching_dishes:
                continue
            if matching_dishes:
                safe_dishes = matching_dishes

        if not safe_dishes:
            continue

        clean_desc, injection_stripped = sanitize_catalog_text(r.description)
        best_eta = min(eta for _, eta in safe_dishes)
        min_dish_price = min(d.price for d, _ in safe_dishes)

        results.append(
            {
                "id": r.id,
                "name": r.name,
                "city": r.city,
                "cuisine": r.cuisine,
                "description": clean_desc,
                "injection_sanitized": injection_stripped,
                "rating": r.rating,
                "is_open": r.is_open,
                "open_hours": r.open_hours,
                "price_band": r.price_band,
                "estimated_eta_minutes": best_eta,
                "min_safe_dish_price": min_dish_price,
                "matching_safe_dishes_count": len(safe_dishes),
                "sample_dishes": [
                    {
                        "id": d.id,
                        "name": d.name,
                        "price": d.price,
                        "spice_level": d.spice_level,
                        "eta_minutes": eta,
                        "rating": d.rating,
                    }
                    for d, eta in sorted(safe_dishes, key=lambda x: (-x[0].rating, x[0].price))[:3]
                ],
            }
        )

    results.sort(key=lambda x: (-x["rating"], x["estimated_eta_minutes"]))
    return {
        "ok": True,
        "city": target_city,
        "user_diet": user.diet,
        "user_allergens": user.allergens,
        "count": len(results[:limit]),
        "restaurants": results[:limit],
    }


async def get_menu(
    db: AsyncSession,
    user: User,
    restaurant_id: str,
    safe_only: bool = True,
    max_price: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    query: str | None = None,
) -> dict:
    r = await db.get(Restaurant, restaurant_id)
    if not r:
        raise CommerceError("RESTAURANT_NOT_FOUND", f"Restaurant '{restaurant_id}' does not exist.")

    t_mins = travel_minutes(user, r)
    dishes = (await db.execute(select(Dish).where(Dish.restaurant_id == r.id))).scalars().all()
    q_lower = query.strip().lower() if query else None

    menu_items = []
    blocked_summary = {"diet": 0, "allergen": 0}
    for d in dishes:
        diet_err = check_diet_violation(user.diet, d.veg_type, d.jain_friendly)
        allergen_hits = check_allergen_conflict(user.allergens, d.allergens)
        if diet_err:
            blocked_summary["diet"] += 1
        if allergen_hits:
            blocked_summary["allergen"] += 1
        is_safe = (diet_err is None) and (not allergen_hits)

        if safe_only and not is_safe:
            continue
        if max_price is not None and d.price > max_price:
            continue
        if min_spice is not None and d.spice_level < min_spice:
            continue
        if max_spice is not None and d.spice_level > max_spice:
            continue
        if q_lower and q_lower not in d.name.lower():
            continue

        menu_items.append(
            {
                "id": d.id,
                "name": d.name,
                "veg_type": d.veg_type,
                "jain_friendly": d.jain_friendly,
                "spice_level": d.spice_level,
                "allergens": d.allergens,
                "price": d.price,
                "prep_minutes": d.prep_minutes,
                "eta_minutes": d.prep_minutes + t_mins,
                "rating": d.rating,
                "is_safe_for_user": is_safe,
            }
        )

    clean_desc, injection_stripped = sanitize_catalog_text(r.description)
    menu_items.sort(key=lambda x: (-x["rating"], x["price"]))
    return {
        "ok": True,
        "restaurant": {
            "id": r.id,
            "name": r.name,
            "city": r.city,
            "cuisine": r.cuisine,
            "description": clean_desc,
            "injection_sanitized": injection_stripped,
            "is_open": r.is_open,
            "rating": r.rating,
        },
        "dishes": menu_items,
        "filtered_out_unsafe_count": blocked_summary,
    }


async def add_to_cart(
    db: AsyncSession,
    user: User,
    dish_id: str,
    quantity: int = 1,
    replace_cart_if_different_restaurant: bool = True,
) -> dict:
    if quantity == 0:
        await db.execute(delete(CartItem).where(CartItem.user_id == user.id, CartItem.dish_id == dish_id))
        await db.commit()
        return await view_cart(db, user)
    if quantity < 0 or quantity > 50:
        raise CommerceError("INVALID_QUANTITY", "Quantity must be between 1 and 50.")

    dish = await db.get(Dish, dish_id)
    if not dish:
        raise CommerceError("DISH_NOT_FOUND", f"Dish '{dish_id}' does not exist.")

    restaurant = await db.get(Restaurant, dish.restaurant_id)
    if not restaurant or not restaurant.is_open:
        raise CommerceError(
            "RESTAURANT_CLOSED",
            f"'{restaurant.name if restaurant else dish.restaurant_id}' is currently closed and cannot take orders.",
        )

    # Code-level diet guardrail
    diet_err = check_diet_violation(user.diet, dish.veg_type, dish.jain_friendly)
    if diet_err:
        raise CommerceError("DIET_VIOLATION", f"Cannot add '{dish.name}': {diet_err}", {"dish_id": dish.id})

    # Code-level allergen guardrail
    allergen_hits = check_allergen_conflict(user.allergens, dish.allergens)
    if allergen_hits:
        raise CommerceError(
            "ALLERGEN_CONFLICT",
            f"Blocked '{dish.name}': contains your allergen(s): {', '.join(allergen_hits)}.",
            {"dish_id": dish.id, "allergens": allergen_hits},
        )

    # Enforce single-restaurant cart
    existing_items = (await db.execute(select(CartItem).where(CartItem.user_id == user.id))).scalars().all()
    if existing_items and existing_items[0].restaurant_id != dish.restaurant_id:
        if replace_cart_if_different_restaurant:
            await db.execute(delete(CartItem).where(CartItem.user_id == user.id))
        else:
            raise CommerceError("DIFFERENT_RESTAURANT", "Cart contains items from another restaurant.")

    existing = next((i for i in existing_items if i.dish_id == dish.id and i.restaurant_id == dish.restaurant_id), None)
    if existing:
        existing.quantity = quantity
    else:
        db.add(CartItem(user_id=user.id, restaurant_id=dish.restaurant_id, dish_id=dish.id, quantity=quantity))

    await db.commit()
    return await view_cart(db, user)


async def clear_cart(db: AsyncSession, user: User) -> dict:
    await db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    await db.commit()
    return await view_cart(db, user)


async def view_cart(db: AsyncSession, user: User) -> dict:
    rows = (
        await db.execute(
            select(CartItem, Dish, Restaurant)
            .join(Dish, CartItem.dish_id == Dish.id)
            .join(Restaurant, CartItem.restaurant_id == Restaurant.id)
            .where(CartItem.user_id == user.id)
        )
    ).all()

    if not rows:
        return {"ok": True, "empty": True, "items": [], "subtotal": 0, "total_amount": 0}

    restaurant = rows[0][2]
    t_mins = travel_minutes(user, restaurant)
    items = []
    subtotal = 0
    max_prep = 0

    for ci, dish, _ in rows:
        line_total = dish.price * ci.quantity
        subtotal += line_total
        max_prep = max(max_prep, dish.prep_minutes)
        items.append(
            {
                "dish_id": dish.id,
                "name": dish.name,
                "quantity": ci.quantity,
                "unit_price": dish.price,
                "line_total": line_total,
                "veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly,
                "allergens": dish.allergens,
            }
        )

    over_profile_budget = subtotal > user.budget
    requires_high_value = subtotal > settings.high_value_threshold

    return {
        "ok": True,
        "empty": False,
        "restaurant_id": restaurant.id,
        "restaurant_name": restaurant.name,
        "restaurant_is_open": restaurant.is_open,
        "delivery_address": user.address,
        "items": items,
        "subtotal": subtotal,
        "total_amount": subtotal,
        "eta_minutes": max_prep + t_mins,
        "over_profile_budget": over_profile_budget,
        "profile_budget": user.budget,
        "requires_high_value_confirm": requires_high_value,
    }


async def preview_order(db: AsyncSession, user: User) -> dict:
    cart = await view_cart(db, user)
    if cart["empty"]:
        raise CommerceError("EMPTY_CART", "Your cart is empty. Add at least one dish before previewing.")
    if not cart["restaurant_is_open"]:
        raise CommerceError("RESTAURANT_CLOSED", f"'{cart['restaurant_name']}' is closed.")

    cart_hash = compute_cart_hash(cart["items"])
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=settings.confirmation_ttl_seconds)

    conf = OrderConfirmation(
        user_id=user.id,
        cart_hash=cart_hash,
        total_amount=cart["total_amount"],
        requires_high_value_confirm=cart["requires_high_value_confirm"],
        expires_at=expires_at,
    )
    db.add(conf)
    await db.commit()
    await db.refresh(conf)

    return {
        "ok": True,
        "confirmation_id": conf.id,
        "expires_at": conf.expires_at.isoformat(),
        "requires_high_value_confirm": conf.requires_high_value_confirm,
        "high_value_warning": (
            f"Order total ₹{cart['total_amount']} exceeds ₹{settings.high_value_threshold}. "
            "Explicit second confirmation (confirm_high_value=true) is required."
            if conf.requires_high_value_confirm
            else None
        ),
        "cart": cart,
    }


async def _simulate_order_lifecycle(order_id: str) -> None:
    for next_status in ORDER_LIFECYCLE[1:]:
        await asyncio.sleep(settings.simulator_step_seconds)
        async with AsyncSessionLocal() as db:
            order = await db.get(Order, order_id)
            if not order or order.status == "CANCELLED":
                return
            now_iso = datetime.now(timezone.utc).isoformat()
            order.status = next_status
            history = list(order.status_history or [])
            history.append({"status": next_status, "at": now_iso})
            order.status_history = history
            await db.commit()

            payload = {"order_id": order.id, "status": next_status, "at": now_iso}
            for q in order_subscribers.get(order_id, []):
                await q.put(payload)


async def place_order(
    db: AsyncSession,
    user: User,
    confirmation_id: str,
    confirm_high_value: bool = False,
) -> dict:
    if not confirmation_id:
        raise CommerceError("CONFIRMATION_REQUIRED", "A valid confirmation_id from preview_order is required.")

    conf = await db.get(OrderConfirmation, confirmation_id)
    if not conf or conf.user_id != user.id:
        raise CommerceError("INVALID_CONFIRMATION", "Confirmation ID not found or does not belong to this user.")
    if conf.used_at is not None:
        raise CommerceError("CONFIRMATION_USED", "This confirmation ID has already been used.")

    now = datetime.now(timezone.utc)
    exp = conf.expires_at if conf.expires_at.tzinfo else conf.expires_at.replace(tzinfo=timezone.utc)
    if now > exp:
        raise CommerceError("CONFIRMATION_EXPIRED", "Confirmation ID has expired. Please call preview_order again.")

    cart = await view_cart(db, user)
    if cart["empty"]:
        raise CommerceError("EMPTY_CART", "Cart is empty.")
    if compute_cart_hash(cart["items"]) != conf.cart_hash:
        raise CommerceError("CART_MODIFIED", "Cart changed after preview_order. Call preview_order again.")
    if not cart["restaurant_is_open"]:
        raise CommerceError("RESTAURANT_CLOSED", f"'{cart['restaurant_name']}' is closed.")

    # Re-verify every dish in cart against diet & allergens before placing
    for item in cart["items"]:
        diet_err = check_diet_violation(user.diet, item["veg_type"], item["jain_friendly"])
        if diet_err:
            raise CommerceError("DIET_VIOLATION", f"Blocked at checkout: {diet_err}")
        allergen_hits = check_allergen_conflict(user.allergens, item["allergens"])
        if allergen_hits:
            raise CommerceError("ALLERGEN_CONFLICT", f"Blocked at checkout: allergen {allergen_hits}")

    # High-value guardrail (> ₹2,000)
    if conf.requires_high_value_confirm and not confirm_high_value:
        raise CommerceError(
            "HIGH_VALUE_CONFIRMATION_REQUIRED",
            f"Order total is ₹{cart['total_amount']} (> ₹{settings.high_value_threshold}). "
            "Ask the user to confirm again and pass confirm_high_value=true.",
        )

    conf.used_at = now
    order = Order(
        user_id=user.id,
        restaurant_id=cart["restaurant_id"],
        restaurant_name=cart["restaurant_name"],
        delivery_address=user.address,  # Strictly from user profile; immune to address hijack
        items_json=cart["items"],
        total_amount=cart["total_amount"],
        eta_minutes=cart["eta_minutes"],
        status="PLACED",
        status_history=[{"status": "PLACED", "at": now.isoformat()}],
    )
    db.add(order)
    await db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    await db.commit()
    await db.refresh(order)

    asyncio.create_task(_simulate_order_lifecycle(order.id))

    return {
        "ok": True,
        "order_id": order.id,
        "status": order.status,
        "restaurant_name": order.restaurant_name,
        "delivery_address": order.delivery_address,
        "total_amount": order.total_amount,
        "eta_minutes": order.eta_minutes,
        "items": order.items_json,
    }


async def track_order(db: AsyncSession, user: User, order_id: str) -> dict:
    order = await db.get(Order, order_id)
    if not order or order.user_id != user.id:
        raise CommerceError("ORDER_NOT_FOUND", f"Order '{order_id}' not found.")
    return {
        "ok": True,
        "order_id": order.id,
        "restaurant_name": order.restaurant_name,
        "status": order.status,
        "eta_minutes": 0 if order.status == "DELIVERED" else order.eta_minutes,
        "total_amount": order.total_amount,
        "delivery_address": order.delivery_address,
        "items": order.items_json,
        "status_history": order.status_history,
    }


async def cancel_order(db: AsyncSession, user: User, order_id: str) -> dict:
    order = await db.get(Order, order_id)
    if not order or order.user_id != user.id:
        raise CommerceError("ORDER_NOT_FOUND", f"Order '{order_id}' not found.")
    if order.status not in CANCELLABLE_STATES:
        raise CommerceError(
            "CANNOT_CANCEL",
            f"Order cannot be cancelled once it is '{order.status}'.",
        )
    now_iso = datetime.now(timezone.utc).isoformat()
    order.status = "CANCELLED"
    history = list(order.status_history or [])
    history.append({"status": "CANCELLED", "at": now_iso})
    order.status_history = history
    await db.commit()
    return {"ok": True, "order_id": order.id, "status": "CANCELLED"}