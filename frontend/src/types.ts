export type DietType = "veg" | "jain" | "eggetarian" | "nonveg";

export interface UserProfile {
  id: string;
  email: string;
  name: string;
  city: string;
  address: string;
  diet: DietType;
  allergens: string[];
  budget: number;
}

export interface ToolTrace {
  name: string;
  args: Record<string, unknown>;
  result?: Record<string, unknown>;
}

export interface GuardrailAlert {
  code: string;
  message: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  tools?: ToolTrace[];
  guardrails?: GuardrailAlert[];
  latencyMs?: number;
}

export interface CartItemView {
  dish_id: string;
  name: string;
  quantity: number;
  unit_price: number;
  line_total: number;
  veg_type: string;
  jain_friendly: boolean;
  allergens: string[];
}

export interface CartView {
  empty: boolean;
  restaurant_id?: string;
  restaurant_name?: string;
  delivery_address?: string;
  items: CartItemView[];
  subtotal: number;
  total_amount: number;
  eta_minutes?: number;
  over_profile_budget?: boolean;
  requires_high_value_confirm?: boolean;
}

export interface OrderView {
  order_id: string;
  restaurant_name: string;
  status: string;
  total_amount: number;
  eta_minutes: number;
  items: CartItemView[];
}

export interface SuggestionView {
  city: string;
  meal_slot: string;
  weather: string;
  temp_c: number | null;
  prompts: string[];
}