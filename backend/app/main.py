from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
import asyncio
import json
import base64
from google import genai
from google.genai import types
from app.config import settings
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import Header
from fastapi.responses import StreamingResponse
from sqlalchemy import desc, select

from app.agent import clear_session, run_genie_turn_stream
from app.models import Order
from app import commerce
from app.auth import decode_token, get_current_user, router as auth_router
from app.db import get_db, init_db
from app.mcp_server import current_user_id, mcp
from app.models import User

# Build Streamable HTTP sub-app before lifespan so mcp.session_manager is initialized.
mcp_app = mcp.streamable_http_app()


class MCPAuthMiddleware:
    """Enforces Bearer JWT auth on /mcp and binds user_id to a ContextVar."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "")
            method = scope.get("method", "")
            if (path == "/mcp" or path.startswith("/mcp/")) and method != "OPTIONS":
                headers = {k.lower(): v for k, v in scope.get("headers", [])}
                auth_header = headers.get(b"authorization", b"").decode("latin1")
                if not auth_header.startswith("Bearer "):
                    resp = JSONResponse({"detail": "Missing Bearer token"}, status_code=401)
                    await resp(scope, receive, send)
                    return
                token_str = auth_header.removeprefix("Bearer ").strip()
                try:
                    user_id = decode_token(token_str)
                except Exception:
                    resp = JSONResponse({"detail": "Invalid or expired bearer token"}, status_code=401)
                    await resp(scope, receive, send)
                    return
                ctx_token = current_user_id.set(user_id)
                try:
                    await self.app(scope, receive, send)
                finally:
                    current_user_id.reset(ctx_token)
                return
        await self.app(scope, receive, send)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    from scripts.seed import seed
    await seed()
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Twiggy Commerce & MCP API", lifespan=lifespan)

# Order matters: CORSMiddleware is added last so it runs outermost (including on 401s).
app.add_middleware(MCPAuthMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Mcp-Session-Id"],
)

app.include_router(auth_router)


def handle_err(err: commerce.CommerceError):
    raise HTTPException(status_code=400, detail=err.to_dict())


class AddToCartBody(BaseModel):
    dish_id: str
    quantity: int = 1


class PlaceOrderBody(BaseModel):
    confirmation_id: str
    confirm_high_value: bool = False


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/api/restaurants")
async def api_search_restaurants(
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    open_only: bool = True,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await commerce.search_restaurants(
        db, user, city=city, cuisine=cuisine, query=query,
        max_price=max_price, min_rating=min_rating, max_eta=max_eta, open_only=open_only,
    )


@app.get("/api/restaurants/{restaurant_id}/menu")
async def api_get_menu(
    restaurant_id: str,
    safe_only: bool = Query(default=True),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        return await commerce.get_menu(db, user, restaurant_id, safe_only=safe_only)
    except commerce.CommerceError as e:
        handle_err(e)


@app.get("/api/cart")
async def api_view_cart(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await commerce.view_cart(db, user)


@app.post("/api/cart/items")
async def api_add_to_cart(
    body: AddToCartBody,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        return await commerce.add_to_cart(db, user, body.dish_id, body.quantity)
    except commerce.CommerceError as e:
        handle_err(e)


@app.post("/api/orders/preview")
async def api_preview_order(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    try:
        return await commerce.preview_order(db, user)
    except commerce.CommerceError as e:
        handle_err(e)


@app.post("/api/orders")
async def api_place_order(
    body: PlaceOrderBody,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        return await commerce.place_order(db, user, body.confirmation_id, body.confirm_high_value)
    except commerce.CommerceError as e:
        handle_err(e)


@app.get("/api/orders/{order_id}")
async def api_track_order(order_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    try:
        return await commerce.track_order(db, user, order_id)
    except commerce.CommerceError as e:
        handle_err(e)


@app.post("/api/orders/{order_id}/cancel")
async def api_cancel_order(order_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    try:
        return await commerce.cancel_order(db, user, order_id)
    except commerce.CommerceError as e:
        handle_err(e)

class ChatBody(BaseModel):
    message: str
    session_id: str = "default"


@app.post("/api/chat/stream")
async def api_chat_stream(
    body: ChatBody,
    authorization: str | None = Header(default=None),
    user: User = Depends(get_current_user),
):
    token = (authorization or "").removeprefix("Bearer ").strip()

    async def event_gen():
        async for ev in run_genie_turn_stream(user, token, body.message, body.session_id):
            yield f"data: {json.dumps(ev)}\n\n"

    return StreamingResponse(event_gen(), media_type="text/event-stream")


@app.post("/api/chat")
async def api_chat(
    body: ChatBody,
    authorization: str | None = Header(default=None),
    user: User = Depends(get_current_user),
):
    """Non-streaming chat endpoint (convenient for evals and automated tests)."""
    token = (authorization or "").removeprefix("Bearer ").strip()
    reply = ""
    meta: dict = {}
    async for ev in run_genie_turn_stream(user, token, body.message, body.session_id):
        if ev["type"] == "assistant":
            reply = ev["content"]
        elif ev["type"] == "done":
            meta = ev
        elif ev["type"] == "error":
            raise HTTPException(status_code=500, detail=ev["message"])
    return {"reply": reply, **meta}


@app.post("/api/chat/reset")
async def api_chat_reset(session_id: str = "default", user: User = Depends(get_current_user)):
    clear_session(user.id, session_id)
    return {"ok": True}


@app.get("/api/orders")
async def api_list_orders(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    orders = (
        await db.execute(
            select(Order).where(Order.user_id == user.id).order_by(desc(Order.created_at)).limit(10)
        )
    ).scalars().all()
    return {
        "orders": [
            {
                "order_id": o.id,
                "restaurant_name": o.restaurant_name,
                "status": o.status,
                "total_amount": o.total_amount,
                "eta_minutes": 0 if o.status == "DELIVERED" else o.eta_minutes,
                "items": o.items_json,
                "status_history": o.status_history,
                "created_at": o.created_at.isoformat(),
            }
            for o in orders
        ]
    }


@app.get("/api/orders/{order_id}/stream")
async def api_stream_order(
    order_id: str,
    token: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
):
    """Live order tracking SSE (accepts Bearer header or ?token= for browser EventSource)."""
    raw_token = (authorization or "").removeprefix("Bearer ").strip() or (token or "")
    user_id = decode_token(raw_token)
    order = await db.get(Order, order_id)
    if not order or order.user_id != user_id:
        raise HTTPException(status_code=404, detail="Order not found")

    queue: asyncio.Queue = asyncio.Queue()
    commerce.order_subscribers.setdefault(order_id, []).append(queue)

    async def event_gen():
        try:
            yield f"data: {json.dumps({'order_id': order.id, 'status': order.status, 'eta_minutes': order.eta_minutes})}\n\n"
            if order.status in ("DELIVERED", "CANCELLED"):
                return
            while True:
                try:
                    update = await asyncio.wait_for(queue.get(), timeout=30.0)
                    yield f"data: {json.dumps(update)}\n\n"
                    if update.get("status") in ("DELIVERED", "CANCELLED"):
                        return
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            subs = commerce.order_subscribers.get(order_id, [])
            if queue in subs:
                subs.remove(queue)

    return StreamingResponse(event_gen(), media_type="text/event-stream")


@app.get("/api/suggestions")
async def api_contextual_suggestions(user: User = Depends(get_current_user)):
    """Bonus: Live weather + IST time-of-day food suggestions via Open-Meteo (no API key)."""
    ist_now = datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)
    hour = ist_now.hour
    if 6 <= hour < 11:
        meal, base_prompts = "Breakfast", ["Light South Indian breakfast under ₹250", "Hot Idli Sambar quick delivery"]
    elif 11 <= hour < 16:
        meal, base_prompts = "Lunch", ["Filling lunch under ₹300 in 30 mins", "Best Biryani nearby"]
    elif 16 <= hour < 19:
        meal, base_prompts = "Evening Snacks", ["Spicy street food under ₹200", "Quick evening snacks"]
    else:
        meal, base_prompts = "Dinner", ["Something spicy under ₹300 in 30 mins", "Comforting North Indian dinner"]

    weather_label = "Pleasant"
    temp_c = None
    try:
        async with httpx.AsyncClient(timeout=3.0) as hc:
            r = await hc.get(
                "https://api.open-meteo.com/v1/forecast",
                params={"latitude": user.lat, "longitude": user.lng, "current_weather": "true"},
            )
            cw = r.json().get("current_weather", {})
            temp_c = cw.get("temperature")
            code = cw.get("weathercode", 0)
            if code >= 51:
                weather_label = "Rainy"
                base_prompts.insert(0, "Rainy weather craving: hot spicy snacks under ₹250")
            elif temp_c is not None and temp_c >= 32:
                weather_label = "Hot"
                base_prompts.insert(0, "Something light & refreshing or a cool dessert under ₹200")
            elif temp_c is not None and temp_c <= 20:
                weather_label = "Cool"
                base_prompts.insert(0, "Warm comforting meal under ₹350")
    except Exception:
        pass

    return {
        "city": user.city,
        "meal_slot": meal,
        "weather": weather_label,
        "temp_c": temp_c,
        "prompts": base_prompts[:3],
    }

class TranscribeBody(BaseModel):
    audio_base64: str
    mime_type: str = "audio/webm"


@app.post("/api/voice/transcribe")
async def api_voice_transcribe(
    body: TranscribeBody,
    user: User = Depends(get_current_user),
):
    if not settings.gemini_api_key:
        raise HTTPException(status_code=500, detail="GEMINI_API_KEY not configured")
    try:
        raw_bytes = base64.b64decode(body.audio_base64)
        clean_mime = body.mime_type.split(";")[0].strip() or "audio/wav"
        client = genai.Client(api_key=settings.gemini_api_key)
        resp = await client.aio.models.generate_content(
            model=settings.gemini_model,
            contents=[
                types.Part.from_bytes(data=raw_bytes, mime_type=clean_mime),
                (
                    "Transcribe the exact spoken words in this audio clip verbatim. "
                    "The speaker may use English or Hinglish. "
                    "Do NOT guess, summarize, or invent any words. "
                    "If there is no clear human speech, return exactly: [NO_SPEECH]"
                ),
            ],
            config=types.GenerateContentConfig(temperature=0.0),
        )
        transcript = (resp.text or "").strip()
        if not transcript or "[NO_SPEECH]" in transcript.upper():
            return {"ok": True, "text": ""}
        return {"ok": True, "text": transcript}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Transcription failed: {exc}")
# Mount last so FastAPI handles /health and /api/* first and /mcp routes straight through.
app.mount("/", mcp_app)