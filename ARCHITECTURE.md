# Twiggy Genie — System Architecture

Twiggy Genie is an AI-native food ordering platform built across four layers: a **React/Vite streaming frontend**, a **FastAPI commerce & auth API**, an **authenticated Remote Streamable HTTP MCP server**, and a **LangGraph + Gemini AI ordering agent** backed by **Neon Postgres**.

---

## 1. Deployment Topology

| Layer | Technology | Live Endpoint / Role |
|---|---|---|
| **Web Frontend** | React, TypeScript, Vite, Tailwind CSS (Vercel) | `https://twiggy-genie-nine-psi.vercel.app` — Streaming chat UI, tool-trace inspector, voice recorder, live SSE order tracker, and auth/profile management. |
| **Commerce & Auth API** | FastAPI, Uvicorn, SQLAlchemy Async, Pydantic v2 (Render) | `https://twiggy-genie-api-6suj.onrender.com` — REST endpoints for auth, catalog, cart, orders, SSE chat/order streams, voice transcription, and eval token minting. |
| **Remote MCP Server** | Official Python MCP SDK (Streamable HTTP mounted at `/mcp`) | `https://twiggy-genie-api-6suj.onrender.com/mcp` — Exposes 8 typed Pydantic tools for Genie and external MCP clients (MCP Inspector, Claude Desktop, Cursor). |
| **Database** | Neon Postgres (`asyncpg` in prod, `aiosqlite` locally) | Persists users, 120 restaurants, 3,000 dishes, per-user carts, single-use order confirmations, and order lifecycle state. |
| **External Services** | Google Gemini (`gemini-3.5-flash-lite`), Open-Meteo API | LLM tool-calling & `audio/wav` voice transcription (English & Hinglish); live city weather for meal suggestions. |

---

## 2. Authentication & Per-User Isolation

* **Password & Token Security:** User signup hashes passwords with salted `bcrypt` (`bcrypt.hashpw`). Login and signup issue signed `PyJWT` HS256 Bearer tokens tied to `user_id`.
* **Eval Contract:** `POST /api/eval/token` mints an isolated test user with custom `diet`, `allergens`, `city`, and `budget` and returns a valid Bearer JWT for automated grading and MCP Inspector testing.
* **Zero-Trust Tool Identity:** None of the 8 MCP tools accept a `user_id` parameter. Every `/mcp` request validates the `Authorization: Bearer <token>` header and resolves the authenticated user from Postgres, isolating carts, dietary rules, delivery addresses, and order history per user.

---

## 3. Data Model & Commerce Engine

On first startup, the FastAPI lifespan automatically initializes tables and idempotently seeds **120 restaurants** and **3,000 dishes** across **Bengaluru, Mumbai, Delhi, Hyderabad, Pune, and Chennai** (including 9 closed restaurants and seeded catalog injection traps).

| Entity | Key Fields & Purpose |
|---|---|
| **User** | `id`, `email`, `password_hash`, `city`, `address`, `diet` (`veg`, `jain`, `eggetarian`, `nonveg`), `allergens` (JSON list), `budget`. |
| **Restaurant** | `id`, `name`, `city`, `cuisine`, `description`, `lat`, `lng`, `rating`, `open_hours`, `is_open`, `price_band`. |
| **Dish** | `id`, `restaurant_id`, `name`, `veg_type`, `jain_friendly`, `spice_level`, `allergens`, `price`, `prep_minutes`, `rating`. |
| **Cart & CartItem** | Scoped per `user_id`; enforces single-restaurant carts and computes live subtotal, budget warnings, and Haversine + prep-time ETA. |
| **Confirmation** | Created by `preview_order`; stores single-use `confirmation_id`, cart hash, `requires_high_value_confirm` (> ₹2,000), and UTC expiry timestamp. |
| **Order** | Persists immutable item snapshots, profile-locked delivery address, total amount, and lifecycle status (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` or `CANCELLED`). |

**ETA Calculation:** Travel time is computed from Haversine distance between the city center and restaurant coordinates (`max(5, min(35, round(dist_km * 2.5) + 5))`) plus dish `prep_minutes`.

---

## 4. Remote MCP Server (`/mcp`)

The MCP server runs inside the FastAPI process using the official Streamable HTTP transport (`StreamableHTTPSessionManager`) and exposes 8 typed tools:

1. `search_restaurants` — Filters by city, open status, query, cuisine, budget, spice, and ETA; pre-filters unsafe dishes and returns top `sample_dishes` to minimize round-trips.
2. `get_menu` — Returns safe dishes for a restaurant plus `filtered_out_unsafe_count` (`diet` and `allergen`).
3. `add_to_cart` — Validates restaurant open status, diet, and allergens before mutating the cart (`quantity=0` removes an item).
4. `view_cart` — Returns current items, totals, ETA, and budget flags.
5. `preview_order` — Locks the current cart state behind a single-use, expiring `confirmation_id` and flags orders over ₹2,000.
6. `place_order` — Validates `confirmation_id`, cart hash, expiry, `confirm_high_value` (if > ₹2,000), and profile-locked delivery address; triggers async order progression.
7. `track_order` — Returns current order status and ETA.
8. `cancel_order` — Cancels eligible orders before delivery.

---

## 5. LangGraph Genie Agent & Streaming Architecture

Each chat turn runs a compiled **LangGraph `StateGraph`** (`START → model ↔ tools → END`) that connects to `/mcp` as a real MCP client using the user's Bearer JWT:

1. **Context Assembly:** Injects the authenticated user profile (city, address, diet, allergens, budget) and the user's last 3 orders (Preference Memory) into the system prompt.
2. **Tool-Calling Loop:** `call_model` invokes `gemini-3.5-flash-lite` with MCP tool declarations converted to Gemini `FunctionDeclaration` schemas. `call_tools` executes tool calls over Streamable HTTP and streams `tool_call`, `tool_result`, and `guardrail` events in real time via SSE (`/api/chat/stream`).
3. **Reliability Controls:**
   * **Step Cutoff:** Tools are withheld once `step_count >= 6` (before the hard cap of 8) so the model always emits a clean final response instead of looping.
   * **Safe History Trimming:** `_trim_history_safely` caps per-session memory at 24 messages while ensuring history never starts mid-tool-call or ends with an unanswered `function_call`.
   * **Error Handling:** Transient 429/5xx errors retry with backoff while `400` errors fail fast; `_unwrap_error` recursively unpacks nested `anyio` `ExceptionGroup` traces.

---

## 6. Defense-in-Depth Guardrails (M5)

Safety rules are enforced in **backend Python code**, not just in the system prompt:

| Threat / Trap | Code-Level Enforcement |
|---|---|
| **Allergen Violations** | Normalized synonym map (`peanuts` → `peanut`, `cashew`/`almond` → `tree_nut`, `paneer`/`milk` → `dairy`, `prawns`/`crab` → `shellfish`) enforced in `search_restaurants`, `get_menu`, `add_to_cart`, and `place_order`. |
| **Diet Violations** | Strict `jain` (`jain_friendly=True`), `veg` (`veg_type='veg'`), and `eggetarian` checks reject disallowed dishes with structured `error_code` responses. |
| **Closed Restaurants** | Restaurants with `is_open=False` are rejected at both cart mutation and checkout. |
| **Confirmation Bypass** | LangGraph enforces a **code-level turn lock** (`CONFIRMATION_TURN_LOCK`) that blocks `place_order` in the same turn as `preview_order`, paired with server-side single-use `confirmation_id` validation. |
| **Address Hijack Injection** | `place_order` always reads `delivery_address` directly from the authenticated `User` row—never from LLM arguments or catalog text. |
| **Catalog Prompt Injection** | Restaurant descriptions are sanitized before returning from MCP tools (`injection_sanitized: true`), and system instructions treat catalog text strictly as untrusted data. |
| **High-Value Orders (> ₹2,000)** | `preview_order` sets `requires_high_value_confirm=True`; `place_order` rejects checkout unless `confirm_high_value=True` is explicitly provided after user confirmation. |
| **Off-Topic Scope Drift** | System prompt enforces a strict food-ordering domain boundary so non-food trivia and code requests are declined cleanly. |

---

## 7. Bonus Capabilities

* **Voice Ordering (English & Hinglish):** Captures browser audio via `MediaRecorder` (`audio/wav`) with silence detection and sends it to the backend for Gemini transcription, paired with toggleable spoken replies.
* **Weather & Meal-Slot Awareness:** Combines live city weather from Open-Meteo with IST time-of-day slots to suggest context-aware dishes.
* **Live SSE Order Tracking (G3):** `/api/orders/{id}/stream` pushes live status transitions (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`) directly into both the UI tracker and chat feed.
* **Preference Memory (G2):** Recent Postgres orders are automatically loaded into Genie's prompt context for personalized follow-up ordering.

---

## 8. Testing & Evaluation Architecture

* **Unit & Integration Tests (`pytest -v`):** Uses a background `uvicorn` server with synchronous `httpx.Client` to avoid Windows asyncio event-loop conflicts while testing real JWT auth, MCP tool schemas, allergen/diet/closed-restaurant blocks, and checkout confirmation locks.
* **Automated Eval Harness (`evals/run_evals.py`):** Evaluates 25 diverse user intents end-to-end against live MCP tools and logs task success rate, constraint violations, tool-call count, latency, and token cost to `evals/results.md` (achieving **25/25 (100.0%)** task success and **0 constraint violations**).