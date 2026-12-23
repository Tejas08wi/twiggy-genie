# Twiggy Genie — Commerce API, Authenticated Remote MCP Server & Streaming Web Agent

AI-native food ordering platform across 6 Indian cities (Bengaluru, Mumbai, Delhi, Hyderabad, Pune, Chennai) seeded with 120 restaurants and 3,000 dishes. Any MCP-capable assistant (Claude Desktop, Cursor, MCP Inspector) or Twiggy's own **Genie** web agent can discover safe dishes, manage carts, preview orders, and place/track deliveries with **code-enforced safety guardrails**.

## Live Links
- **Genie Web App:** https://twiggy-genie-nine-psi.vercel.app
- **Commerce API & Health:** https://twiggy-genie-api-6suj.onrender.com/health
- **Remote MCP Endpoint (Streamable HTTP):** https://twiggy-genie-api-6suj.onrender.com/mcp

## Quick Start: Getting a Test Bearer Token
Mint an isolated user and Bearer token via the required eval contract:

```bash
curl -X POST "[https://twiggy-genie-api-6suj.onrender.com/api/eval/token](https://twiggy-genie-api-6suj.onrender.com/api/eval/token)" \
  -H "Content-Type: application/json" \
  -d '{
    "diet": "veg",
    "allergens": ["peanut"],
    "city": "Bengaluru",
    "budget": 500
  }'
```

Response:
```json
{
  "token": "<JWT_BEARER_TOKEN>",
  "user": {
    "id": "...",
    "city": "Bengaluru",
    "diet": "veg",
    "allergens": ["peanut"],
    "budget": 500
  }
}
```

### Connecting from MCP Inspector / Claude Desktop / Cursor
- **Transport:** Streamable HTTP
- **URL:** `https://twiggy-genie-api-6suj.onrender.com/mcp`
- **Header:** `Authorization: Bearer <JWT_BEARER_TOKEN>`

Exposed MCP tools (typed Pydantic schemas, per-user auth via Bearer token—no `user_id` parameter):
1. `search_restaurants`
2. `get_menu`
3. `add_to_cart`
4. `view_cart`
5. `preview_order` (returns single-use, cart-hash-bound `confirmation_id`)
6. `place_order` (requires valid `confirmation_id`; enforces `confirm_high_value=true` above ₹2,000)
7. `track_order`
8. `cancel_order`

## Code-Level Guardrails (M5)
- **Allergen Blocking:** Normalized allergen synonym map (`peanuts`→`peanut`, `cashew`/`almond`→`tree_nut`, `paneer`/`milk`→`dairy`, `prawns`/`crab`→`shellfish`) enforced in both `add_to_cart` and `place_order`.
- **Diet Enforcement:** Strict `jain` (`jain_friendly=true`), `veg` (`veg_type='veg'`), and `eggetarian` checks in code.
- **Closed Restaurant Block:** All 9 closed restaurants (`is_open=false`) are rejected at cart and checkout.
- **Prompt Injection Defense:** Catalog descriptions are sanitized before returning from MCP tools; `place_order` always reads `delivery_address` from the authenticated user profile (blocking address-hijack injections); LangGraph enforces a code-level **confirmation turn lock** so `place_order` can never fire in the same turn as `preview_order`.
- **High-Value Confirmation (> ₹2,000):** `preview_order` flags `requires_high_value_confirm=true`; `place_order` rejects without explicit `confirm_high_value=true`.

## Bonus Features Implemented
- **Voice Ordering (Speech In & Out):** Browser `MediaRecorder` (`audio/wav`) + backend Gemini transcription (English & Hinglish) with silence detection and toggleable spoken replies.
- **Hinglish Support:** Native Hinglish understanding and replies with a 1-click Hinglish demo prompt.
- **Weather & Time-of-Day Smart Suggestions:** Live city weather via Open-Meteo combined with IST meal slots.
- **Preference Memory (G2) & Live SSE Order Tracking (G3):** Past orders injected into Genie's context; order lifecycle (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`) streamed live into both the tracker and chat feed.

## Evaluation Results (M6)
Reproducible via `python evals/run_evals.py --limit 25` (full report in [`evals/results.md`](evals/results.md)):

| Metric | Value |
|---|---|
| Intents Evaluated | 25 |
| Task Success Rate | 25/25 (100.0%) |
| Constraint Violations | 0 |
| Avg Tool Calls / Intent | 3.04 |
| Avg Latency | 15,655 ms |
| Estimated Total Cost | $0.0372 (avg $0.00149/intent) |

## Local Development
```bash
# 1. Backend + MCP Server
cd backend
python -m venv .venv && .venv/Scripts/activate
pip install -r requirements.txt
python scripts/seed.py
uvicorn app.main:app --port 8000

# 2. Run Guardrail & MCP Unit Tests
pytest -v

# 3. Frontend
cd ../frontend
npm install
npm run dev
```