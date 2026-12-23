import { useEffect, useRef, useState } from "react";
import {
  Bot,
  ChevronDown,
  ChevronRight,
  CloudSun,
  Loader2,
  LogOut,
  Mic,
  MicOff,
  RotateCcw,
  Send,
  ShieldAlert,
  ShoppingBag,
  Sparkles,
  Truck,
  User as UserIcon,
  Volume2,
  VolumeX,
  Wrench,
} from "lucide-react";
import { apiFetch, apiUrl } from "./api";
import type {
  CartView,
  ChatMessage,
  DietType,
  OrderView,
  SuggestionView,
  UserProfile,
} from "./types";

const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Pune", "Chennai"];
const DIETS: DietType[] = ["veg", "jain", "eggetarian", "nonveg"];
const ALLERGENS = ["peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish"];
const ORDER_STEPS = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];

export default function App() {
  const [token, setToken] = useState<string | null>(() => localStorage.getItem("twiggy_token"));
  const [user, setUser] = useState<UserProfile | null>(null);
  const [authMode, setAuthMode] = useState<"login" | "signup">("login");
  const [authForm, setAuthForm] = useState({
    email: "",
    password: "",
    name: "",
    city: "Bengaluru",
    diet: "veg" as DietType,
  });
  const [authError, setAuthError] = useState("");

  const [sessionId, setSessionId] = useState("web-session-1");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);

  const [cart, setCart] = useState<CartView>({ empty: true, items: [], subtotal: 0, total_amount: 0 });
  const [orders, setOrders] = useState<OrderView[]>([]);
  const [suggestions, setSuggestions] = useState<SuggestionView | null>(null);

  // Voice Bonus (Web Speech API)
  const [listening, setListening] = useState(false);
  const [voiceOut, setVoiceOut] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [voiceError, setVoiceError] = useState("");
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);
  const chatEndRef = useRef<HTMLDivElement>(null);
  const eventSourcesRef = useRef<Record<string, EventSource>>({});

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending]);

  // Load user, cart, orders, and weather suggestions once authenticated
  useEffect(() => {
    if (!token) return;
    localStorage.setItem("twiggy_token", token);
    Promise.all([
      apiFetch<UserProfile>("/api/profile", {}, token),
      apiFetch<CartView>("/api/cart", {}, token),
      apiFetch<{ orders: OrderView[] }>("/api/orders", {}, token),
      apiFetch<SuggestionView>("/api/suggestions", {}, token),
    ])
      .then(([u, c, o, s]) => {
        setUser(u);
        setCart(c);
        setOrders(o.orders || []);
        setSuggestions(s);
        if (messages.length === 0) {
          setMessages([
            {
              id: "welcome",
              role: "assistant",
              content: `Hi ${u.name}! I'm Genie, your safe Twiggy ordering assistant for ${u.city} (${u.diet}${
                u.allergens.length ? `, avoiding: ${u.allergens.join(", ")}` : ""
              }). Tell me what you're craving in English or Hinglish — or tap the mic to order by voice.`,
            },
          ]);
        }
      })
      .catch(() => {
        localStorage.removeItem("twiggy_token");
        setToken(null);
      });
  }, [token]);

  // Clean up SSE streams on unmount
  useEffect(() => {
    return () => {
      Object.values(eventSourcesRef.current).forEach((es) => es.close());
    };
  }, []);

  const refreshCartAndOrders = async () => {
    if (!token) return;
    const [c, o] = await Promise.all([
      apiFetch<CartView>("/api/cart", {}, token),
      apiFetch<{ orders: OrderView[] }>("/api/orders", {}, token),
    ]);
    setCart(c);
    setOrders(o.orders || []);
  };

  const subscribeToOrder = (orderId: string) => {
    if (!token || eventSourcesRef.current[orderId]) return;
    const es = new EventSource(apiUrl(`/api/orders/${orderId}/stream?token=${encodeURIComponent(token)}`));
    eventSourcesRef.current[orderId] = es;

    es.onmessage = (ev) => {
      try {
        const update = JSON.parse(ev.data);
        setOrders((prev) =>
          prev.map((o) =>
            o.order_id === orderId
              ? { ...o, status: update.status, eta_minutes: update.status === "DELIVERED" ? 0 : o.eta_minutes }
              : o
          )
        );
        if (update.status !== "PLACED") {
          setMessages((prev) => [
            ...prev,
            {
              id: `track-${orderId}-${update.status}-${Date.now()}`,
              role: "system",
              content: `Order #${orderId.slice(0, 8)} update: ${update.status.replaceAll("_", " ")}`,
            },
          ]);
        }
        if (update.status === "DELIVERED" || update.status === "CANCELLED") {
          es.close();
          delete eventSourcesRef.current[orderId];
        }
      } catch {
        // ignore keepalive
      }
    };
  };

  const handleAuthSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthError("");
    try {
      const path = authMode === "login" ? "/api/auth/login" : "/api/auth/signup";
      const payload =
        authMode === "login"
          ? { email: authForm.email, password: authForm.password }
          : authForm;
      const res = await apiFetch<{ token: string }>(path, {
        method: "POST",
        body: JSON.stringify(payload),
      });
      setToken(res.token);
    } catch (err: any) {
      setAuthError(err.message || "Authentication failed");
    }
  };

  const handleQuickDemo = async () => {
    setAuthError("");
    try {
      const res = await apiFetch<{ token: string }>("/api/eval/token", {
        method: "POST",
        body: JSON.stringify({
          diet: "veg",
          allergens: ["peanut"],
          city: "Bengaluru",
          budget: 500,
        }),
      });
      setToken(res.token);
    } catch (err: any) {
      setAuthError(err.message || "Could not start demo session");
    }
  };

  const updateProfile = async (patch: Partial<UserProfile>) => {
    if (!token) return;
    const updated = await apiFetch<UserProfile>(
      "/api/profile",
      { method: "PATCH", body: JSON.stringify(patch) },
      token
    );
    setUser(updated);
    const s = await apiFetch<SuggestionView>("/api/suggestions", {}, token);
    setSuggestions(s);
  };

  const toggleAllergen = (a: string) => {
    if (!user) return;
    const next = user.allergens.includes(a)
      ? user.allergens.filter((x) => x !== a)
      : [...user.allergens, a];
    updateProfile({ allergens: next });
  };

  const speak = (text: string) => {
    if (!voiceOut || !("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const clean = text.replace(/[*_`#]/g, "");
    const utter = new SpeechSynthesisUtterance(clean);
    const voices = window.speechSynthesis.getVoices();
    const preferred =
      voices.find((v) => v.lang === "en-IN") ||
      voices.find((v) => v.lang.startsWith("en"));
    if (preferred) utter.voice = preferred;
    window.speechSynthesis.speak(utter);
  };

  const toggleMic = async () => {
    setVoiceError("");

    // Stop recording & transcribe
    if (listening && mediaRecorderRef.current) {
      mediaRecorderRef.current.stop();
      setListening(false);
      return;
    }

    if (!navigator.mediaDevices?.getUserMedia) {
      setVoiceError("Microphone access requires localhost or HTTPS.");
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mimeType = MediaRecorder.isTypeSupported("audio/webm")
        ? "audio/webm"
        : "audio/mp4";
      const recorder = new MediaRecorder(stream, { mimeType });
      audioChunksRef.current = [];

      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) audioChunksRef.current.push(e.data);
      };

      recorder.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(audioChunksRef.current, { type: mimeType });
        if (blob.size < 500) {
          setVoiceError("Audio was too short — speak for a second, then tap mic again.");
          return;
        }
        setTranscribing(true);
        try {
          const { base64, peak } = await blobToWavBase64(blob);
          if (peak < 0.015) {
            setVoiceError("Mic recorded silence — check your browser/Windows microphone input.");
            return;
          }
          const data = await apiFetch<{ ok: boolean; text: string }>(
            "/api/voice/transcribe",
            {
              method: "POST",
              body: JSON.stringify({ audio_base64: base64, mime_type: "audio/wav" }),
            },
            token
          );
          if (data.text) {
            setInput(data.text);
          } else {
            setVoiceError("No clear speech detected. Please try again.");
          }
        } catch (err: any) {
          setVoiceError(err.message || "Voice transcription failed.");
        } finally {
          setTranscribing(false);
        }
      };

      mediaRecorderRef.current = recorder;
      recorder.start();
      setListening(true);
    } catch (err: any) {
      setVoiceError(
        err?.name === "NotAllowedError"
          ? "Mic permission denied. Allow microphone access in the browser address bar."
          : `Mic error: ${err?.message || "Could not access microphone"}`
      );
    }
  };

  const sendMessage = async (textOverride?: string) => {
    const text = (textOverride ?? input).trim();
    if (!text || !token || sending) return;

    setInput("");
    setSending(true);

    const userMsg: ChatMessage = { id: `u-${Date.now()}`, role: "user", content: text };
    const assistantId = `a-${Date.now()}`;
    const placeholder: ChatMessage = {
      id: assistantId,
      role: "assistant",
      content: "",
      tools: [],
      guardrails: [],
    };
    setMessages((prev) => [...prev, userMsg, placeholder]);

    try {
      const res = await fetch(apiUrl("/api/chat/stream"), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ message: text, session_id: sessionId }),
      });

      if (!res.ok || !res.body) throw new Error(`Stream error (${res.status})`);

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const parts = buffer.split("\n\n");
        buffer = parts.pop() || "";

        for (const chunk of parts) {
          const line = chunk.trim();
          if (!line.startsWith("data:")) continue;
          const ev = JSON.parse(line.slice(5).trim());

          if (ev.type === "tool_call") {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? { ...m, tools: [...(m.tools || []), { name: ev.name, args: ev.args }] }
                  : m
              )
            );
          } else if (ev.type === "tool_result") {
            setMessages((prev) =>
              prev.map((m) => {
                if (m.id !== assistantId) return m;
                const tools = [...(m.tools || [])];
                for (let i = tools.length - 1; i >= 0; i--) {
                  if (tools[i].name === ev.name && !tools[i].result) {
                    tools[i] = { ...tools[i], result: ev.result };
                    break;
                  }
                }
                return { ...m, tools };
              })
            );
          } else if (ev.type === "guardrail") {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? {
                      ...m,
                      guardrails: [...(m.guardrails || []), { code: ev.code, message: ev.message }],
                    }
                  : m
              )
            );
          } else if (ev.type === "assistant") {
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantId ? { ...m, content: ev.content } : m))
            );
            speak(ev.content);
          } else if (ev.type === "done") {
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantId ? { ...m, latencyMs: ev.latency_ms } : m))
            );
            if (ev.cart_mutated || ev.placed_order_id) {
              await refreshCartAndOrders();
            }
            if (ev.placed_order_id) {
              subscribeToOrder(ev.placed_order_id);
            }
          } else if (ev.type === "error") {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, content: `Error: ${ev.message}` } : m
              )
            );
          }
        }
      }
    } catch (err: any) {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantId ? { ...m, content: `Failed: ${err.message}` } : m
        )
      );
    } finally {
      setSending(false);
    }
  };

  const handleResetChat = async () => {
    if (token) {
      await apiFetch(`/api/chat/reset?session_id=${sessionId}`, { method: "POST" }, token);
    }
    setSessionId(`web-${Date.now()}`);
    setMessages([]);
  };

  const handleLogout = () => {
    localStorage.removeItem("twiggy_token");
    setToken(null);
    setUser(null);
    setMessages([]);
  };

  // --- Auth Screen ---
  if (!token || !user) {
    return (
      <div className="min-h-screen bg-slate-950 text-slate-100 flex items-center justify-center p-4">
        <div className="w-full max-w-md bg-slate-900 border border-slate-800 rounded-2xl p-6 shadow-xl">
          <div className="flex items-center gap-2 mb-1">
            <Sparkles className="w-6 h-6 text-orange-400" />
            <h1 className="text-2xl font-bold tracking-tight">Twiggy Genie</h1>
          </div>
          <p className="text-sm text-slate-400 mb-5">
            AI Food Ordering powered by MCP &amp; code-enforced safety guardrails
          </p>

          <button
            onClick={handleQuickDemo}
            className="w-full mb-4 py-2.5 px-4 rounded-xl bg-orange-500 hover:bg-orange-400 text-slate-950 font-semibold transition cursor-pointer"
          >
            Instant Demo Login (Veg · No Peanuts · Bengaluru)
          </button>

          <div className="flex gap-2 mb-4 text-sm">
            <button
              onClick={() => setAuthMode("login")}
              className={`flex-1 py-1.5 rounded-lg cursor-pointer ${
                authMode === "login" ? "bg-slate-800 text-white font-medium" : "text-slate-400"
              }`}
            >
              Log In
            </button>
            <button
              onClick={() => setAuthMode("signup")}
              className={`flex-1 py-1.5 rounded-lg cursor-pointer ${
                authMode === "signup" ? "bg-slate-800 text-white font-medium" : "text-slate-400"
              }`}
            >
              Sign Up
            </button>
          </div>

          <form onSubmit={handleAuthSubmit} className="space-y-3">
            {authMode === "signup" && (
              <input
                required
                placeholder="Name"
                value={authForm.name}
                onChange={(e) => setAuthForm({ ...authForm, name: e.target.value })}
                className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-sm"
              />
            )}
            <input
              required
              type="email"
              placeholder="Email"
              value={authForm.email}
              onChange={(e) => setAuthForm({ ...authForm, email: e.target.value })}
              className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-sm"
            />
            <input
              required
              type="password"
              placeholder="Password"
              value={authForm.password}
              onChange={(e) => setAuthForm({ ...authForm, password: e.target.value })}
              className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-sm"
            />
            {authMode === "signup" && (
              <div className="grid grid-cols-2 gap-2">
                <select
                  value={authForm.city}
                  onChange={(e) => setAuthForm({ ...authForm, city: e.target.value })}
                  className="px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-sm"
                >
                  {CITIES.map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </select>
                <select
                  value={authForm.diet}
                  onChange={(e) => setAuthForm({ ...authForm, diet: e.target.value as DietType })}
                  className="px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-sm"
                >
                  {DIETS.map((d) => (
                    <option key={d} value={d}>{d}</option>
                  ))}
                </select>
              </div>
            )}
            {authError && <p className="text-xs text-red-400">{authError}</p>}
            <button
              type="submit"
              className="w-full py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-sm font-medium cursor-pointer"
            >
              {authMode === "login" ? "Log In" : "Create Account"}
            </button>
          </form>
        </div>
      </div>
    );
  }

  const activeOrder = orders[0];

  return (
    <div className="h-screen bg-slate-950 text-slate-100 flex flex-col overflow-hidden">
      {/* Top Bar */}
      <header className="h-14 border-b border-slate-800 px-4 flex items-center justify-between shrink-0 bg-slate-900/70">
        <div className="flex items-center gap-2.5">
          <Sparkles className="w-5 h-5 text-orange-400" />
          <span className="font-bold text-lg">Twiggy Genie</span>
          <span className="text-xs px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
            MCP Connected
          </span>
        </div>

        <div className="flex items-center gap-3">
          <button
            onClick={() => setVoiceOut((v) => !v)}
            title="Toggle spoken replies"
            className="p-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 cursor-pointer"
          >
            {voiceOut ? <Volume2 className="w-4 h-4 text-orange-400" /> : <VolumeX className="w-4 h-4" />}
          </button>
          <button
            onClick={handleResetChat}
            title="New conversation"
            className="p-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 cursor-pointer"
          >
            <RotateCcw className="w-4 h-4" />
          </button>
          <button
            onClick={handleLogout}
            title="Log out"
            className="p-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 cursor-pointer"
          >
            <LogOut className="w-4 h-4" />
          </button>
        </div>
      </header>

      {/* Main Split Workspace */}
      <div className="flex-1 flex overflow-hidden">
        {/* Left: Chat + Weather Suggestions */}
        <main className="flex-1 flex flex-col min-w-0">
          {/* Weather & Time-of-Day Bonus Banner */}
          {suggestions && (
            <div className="px-4 py-2.5 border-b border-slate-800 bg-slate-900/40 flex flex-wrap items-center gap-2 text-xs">
              <span className="inline-flex items-center gap-1.5 text-orange-300 font-medium">
                <CloudSun className="w-4 h-4" />
                {suggestions.city} · {suggestions.weather}
                {suggestions.temp_c !== null ? ` (${suggestions.temp_c}°C)` : ""} · {suggestions.meal_slot}
              </span>
              {suggestions.prompts.map((p) => (
                <button
                  key={p}
                  onClick={() => sendMessage(p)}
                  className="px-2.5 py-1 rounded-full bg-slate-800 hover:bg-slate-700 text-slate-200 transition cursor-pointer"
                >
                  {p}
                </button>
              ))}
              <button
                onClick={() => sendMessage("Bhai kuch teekha veg bhej do 300 ke andar, 30 min mein")}
                className="px-2.5 py-1 rounded-full bg-orange-500/15 hover:bg-orange-500/25 text-orange-300 border border-orange-500/30 transition cursor-pointer"
              >
                Try Hinglish
              </button>
            </div>
          )}

          {/* Chat Feed */}
          <div className="flex-1 overflow-y-auto p-4 space-y-4">
            {messages.map((m) => (
              <MessageBubble key={m.id} msg={m} />
            ))}
            {sending && (
              <div className="flex items-center gap-2 text-xs text-slate-400 pl-2">
                <Loader2 className="w-3.5 h-3.5 animate-spin text-orange-400" />
                Genie is calling Twiggy MCP tools...
              </div>
            )}
            <div ref={chatEndRef} />
          </div>

          {/* Input Bar */}
          {(listening || transcribing || voiceError) && (
            <div className="px-4 py-1.5 text-xs border-t border-slate-800 bg-slate-900/80 flex items-center gap-2">
              {listening && (
                <span className="text-red-400">
                  ● Recording... speak your order, then click the mic button to stop.
                </span>
              )}
              {transcribing && (
                <span className="text-orange-300">Transcribing voice with Gemini...</span>
              )}
              {voiceError && <span className="text-red-400">{voiceError}</span>}
            </div>
          )}

          <form
            onSubmit={(e) => {
              e.preventDefault();
              sendMessage();
            }}
            className="p-3 border-t border-slate-800 bg-slate-900/60 flex items-center gap-2"
          >
            <button
              type="button"
              onClick={toggleMic}
              title="Voice ordering (Speech-to-Text)"
              className={`p-2.5 rounded-xl border transition cursor-pointer ${
                listening
                  ? "bg-red-500/20 border-red-500 text-red-400 animate-pulse"
                  : "bg-slate-800 border-slate-700 text-slate-300 hover:bg-slate-700"
              }`}
            >
              {listening ? <MicOff className="w-4 h-4" /> : <Mic className="w-4 h-4" />}
            </button>
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Ask Genie: 'spicy veg under 300 in 30 mins' or 'make it two'..."
              className="flex-1 px-4 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-sm focus:outline-none focus:border-orange-400"
            />
            <button
              type="submit"
              disabled={sending || !input.trim()}
              className="px-4 py-2.5 rounded-xl bg-orange-500 hover:bg-orange-400 disabled:opacity-40 text-slate-950 font-semibold flex items-center gap-1.5 text-sm cursor-pointer"
            >
              <Send className="w-4 h-4" /> Send
            </button>
          </form>
        </main>

        {/* Right Sidebar: Profile, Live Cart, Live Order Tracker */}
        <aside className="w-96 border-l border-slate-800 bg-slate-900/40 overflow-y-auto p-4 space-y-5 hidden lg:block">
          {/* Profile & Safety Guardrails */}
          <section className="bg-slate-900 border border-slate-800 rounded-xl p-3.5 space-y-3">
            <div className="flex items-center gap-2 text-sm font-semibold">
              <UserIcon className="w-4 h-4 text-orange-400" />
              Safety Profile
            </div>
            <div className="grid grid-cols-2 gap-2 text-xs">
              <label className="space-y-1">
                <span className="text-slate-400">City</span>
                <select
                  value={user.city}
                  onChange={(e) => updateProfile({ city: e.target.value })}
                  className="w-full px-2 py-1.5 rounded-lg bg-slate-950 border border-slate-800"
                >
                  {CITIES.map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </select>
              </label>
              <label className="space-y-1">
                <span className="text-slate-400">Diet</span>
                <select
                  value={user.diet}
                  onChange={(e) => updateProfile({ diet: e.target.value as DietType })}
                  className="w-full px-2 py-1.5 rounded-lg bg-slate-950 border border-slate-800"
                >
                  {DIETS.map((d) => (
                    <option key={d} value={d}>{d}</option>
                  ))}
                </select>
              </label>
            </div>
            <div className="text-xs space-y-1.5">
              <span className="text-slate-400">Blocked Allergens (enforced in code)</span>
              <div className="flex flex-wrap gap-1.5">
                {ALLERGENS.map((a) => {
                  const active = user.allergens.includes(a);
                  return (
                    <button
                      key={a}
                      onClick={() => toggleAllergen(a)}
                      className={`px-2 py-0.5 rounded-md border text-xs cursor-pointer ${
                        active
                          ? "bg-red-500/20 border-red-500/50 text-red-300"
                          : "bg-slate-950 border-slate-800 text-slate-400 hover:text-slate-200"
                      }`}
                    >
                      {a}
                    </button>
                  );
                })}
              </div>
            </div>
          </section>

          {/* Live Cart Panel */}
          <section className="bg-slate-900 border border-slate-800 rounded-xl p-3.5 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-semibold">
                <ShoppingBag className="w-4 h-4 text-orange-400" />
                Live Cart
              </div>
              {!cart.empty && cart.eta_minutes && (
                <span className="text-xs text-slate-400">ETA ~{cart.eta_minutes} min</span>
              )}
            </div>

            {cart.empty ? (
              <p className="text-xs text-slate-500">Your cart is empty. Ask Genie to find dishes!</p>
            ) : (
              <>
                <div className="text-xs text-orange-300 font-medium">{cart.restaurant_name}</div>
                <div className="space-y-2">
                  {cart.items.map((item) => (
                    <div key={item.dish_id} className="flex justify-between text-xs">
                      <span className="text-slate-200">
                        {item.quantity}x {item.name}
                      </span>
                      <span className="text-slate-300 font-medium">₹{item.line_total}</span>
                    </div>
                  ))}
                </div>
                <div className="pt-2 border-t border-slate-800 flex justify-between text-sm font-semibold">
                  <span>Total</span>
                  <span>₹{cart.total_amount}</span>
                </div>
                {cart.requires_high_value_confirm && (
                  <div className="text-xs p-2 rounded-lg bg-amber-500/15 border border-amber-500/40 text-amber-300">
                    High-value order (&gt; ₹2,000): Genie will require explicit second confirmation.
                  </div>
                )}
              </>
            )}
          </section>

          {/* Live Order Tracker (SSE) */}
          <section className="bg-slate-900 border border-slate-800 rounded-xl p-3.5 space-y-3">
            <div className="flex items-center gap-2 text-sm font-semibold">
              <Truck className="w-4 h-4 text-orange-400" />
              Live Order Tracker
            </div>
            {!activeOrder ? (
              <p className="text-xs text-slate-500">No orders placed yet.</p>
            ) : (
              <div className="space-y-2.5 text-xs">
                <div className="flex justify-between">
                  <span className="font-medium text-slate-200">{activeOrder.restaurant_name}</span>
                  <span className="text-orange-400 font-semibold">₹{activeOrder.total_amount}</span>
                </div>
                <div className="space-y-1.5">
                  {ORDER_STEPS.map((step, idx) => {
                    const currentIdx = ORDER_STEPS.indexOf(activeOrder.status);
                    const done = currentIdx >= idx;
                    return (
                      <div key={step} className="flex items-center gap-2">
                        <span
                          className={`w-2 h-2 rounded-full ${
                            done ? "bg-emerald-400" : "bg-slate-700"
                          }`}
                        />
                        <span className={done ? "text-slate-100 font-medium" : "text-slate-500"}>
                          {step.replaceAll("_", " ")}
                        </span>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </section>
        </aside>
      </div>
    </div>
  );
}

function MessageBubble({ msg }: { msg: ChatMessage }) {
  const [showTools, setShowTools] = useState(false);

  if (msg.role === "system") {
    return (
      <div className="flex justify-center">
        <span className="text-xs px-3 py-1 rounded-full bg-emerald-500/15 border border-emerald-500/30 text-emerald-300">
          {msg.content}
        </span>
      </div>
    );
  }

  const isUser = msg.role === "user";
  return (
    <div className={`flex ${isUser ? "justify-end" : "justify-start"}`}>
      <div
        className={`max-w-2xl rounded-2xl px-4 py-3 text-sm space-y-2 ${
          isUser
            ? "bg-orange-500 text-slate-950 font-medium"
            : "bg-slate-900 border border-slate-800 text-slate-100"
        }`}
      >
        {/* Guardrail Alerts */}
        {msg.guardrails && msg.guardrails.length > 0 && (
          <div className="space-y-1">
            {msg.guardrails.map((g, i) => (
              <div
                key={i}
                className="flex items-start gap-1.5 text-xs p-2 rounded-lg bg-red-500/15 border border-red-500/40 text-red-300"
              >
                <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5" />
                <span>
                  <strong>{g.code}:</strong> {g.message}
                </span>
              </div>
            ))}
          </div>
        )}

        {/* Collapsible Tool Trace */}
        {msg.tools && msg.tools.length > 0 && (
          <div className="border border-slate-800 rounded-lg bg-slate-950/70">
            <button
              onClick={() => setShowTools((s) => !s)}
              className="w-full px-2.5 py-1.5 flex items-center justify-between text-xs text-slate-400 hover:text-slate-200 cursor-pointer"
            >
              <span className="inline-flex items-center gap-1.5">
                <Wrench className="w-3.5 h-3.5 text-orange-400" />
                {msg.tools.length} MCP tool call{msg.tools.length > 1 ? "s" : ""} (
                {msg.tools.map((t) => t.name).join(" → ")})
              </span>
              {showTools ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
            </button>
            {showTools && (
              <div className="px-2.5 pb-2 space-y-1.5 border-t border-slate-800 pt-2">
                {msg.tools.map((t, i) => (
                  <div key={i} className="text-[11px] font-mono bg-slate-900 p-2 rounded overflow-x-auto">
                    <div className="text-orange-300 font-semibold">
                      {t.name}({JSON.stringify(t.args)})
                    </div>
                    {t.result && (
                      <pre className="text-slate-400 mt-1 max-h-28 overflow-y-auto">
                        {JSON.stringify(t.result, null, 2)}
                      </pre>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Message Text */}
        <div className="whitespace-pre-wrap leading-relaxed flex items-start gap-2">
          {!isUser && <Bot className="w-4 h-4 text-orange-400 shrink-0 mt-1" />}
          <span>{msg.content || "..."}</span>
        </div>

        {msg.latencyMs && (
          <div className="text-[10px] text-slate-500 text-right">{(msg.latencyMs / 1000).toFixed(1)}s</div>
        )}
      </div>
    </div>
  );
}

async function blobToWavBase64(blob: Blob): Promise<{ base64: string; peak: number }> {
  const arrayBuffer = await blob.arrayBuffer();
  const audioCtx = new AudioContext({ sampleRate: 16000 });
  const decoded = await audioCtx.decodeAudioData(arrayBuffer);
  const channel = decoded.getChannelData(0);
  await audioCtx.close();

  // Check peak volume to catch muted/wrong Windows microphone
  let peak = 0;
  for (let i = 0; i < channel.length; i++) {
    const abs = Math.abs(channel[i]);
    if (abs > peak) peak = abs;
  }

  // Encode 16-bit mono PCM WAV
  const buffer = new ArrayBuffer(44 + channel.length * 2);
  const view = new DataView(buffer);
  const writeStr = (offset: number, str: string) => {
    for (let i = 0; i < str.length; i++) view.setUint8(offset + i, str.charCodeAt(i));
  };

  writeStr(0, "RIFF");
  view.setUint32(4, 36 + channel.length * 2, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // Mono
  view.setUint32(24, decoded.sampleRate, true);
  view.setUint32(28, decoded.sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, channel.length * 2, true);

  let offset = 44;
  for (let i = 0; i < channel.length; i++, offset += 2) {
    const s = Math.max(-1, Math.min(1, channel[i]));
    view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }

  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let i = 0; i < bytes.byteLength; i++) binary += String.fromCharCode(bytes[i]);
  return { base64: btoa(binary), peak };
}