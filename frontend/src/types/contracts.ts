export type Diet = "veg" | "jain" | "eggetarian" | "nonveg";
export type FoodDiet = "veg" | "egg" | "meat";
export type Spice = "mild" | "medium" | "hot";

export type OrderStatus =
  | "PLACED"
  | "ACCEPTED"
  | "PREPARING"
  | "OUT_FOR_DELIVERY"
  | "DELIVERED"
  | "CANCELLED";

export type AgentState =
  | "IDLE"
  | "DISCOVERING"
  | "NEEDS_CLARIFICATION"
  | "CART_ACTIVE"
  | "AWAITING_CONFIRMATION"
  | "AWAITING_HIGH_VALUE_CONFIRMATION"
  | "PLACING"
  | "TRACKING"
  | "COMPLETED"
  | "DEGRADED"
  | "ERROR";

export interface Problem {
  allowed?: false;
  code: string;
  message: string;
  retryable?: boolean;
}

export interface Profile {
  id: string;
  diet: Diet;
  allergens: string[];
  city: string;
  budget: string | number | null;
  address: string | null;
  latitude: number | null;
  longitude: number | null;
  version: number;
  evaluation: boolean;
}

export interface ProfileUpdate {
  diet: Diet;
  allergens: string[];
  city: string;
  budget: number;
  address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
}

export interface SignupRequest {
  email: string;
  password: string;
  profile: ProfileUpdate;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface SessionTokens {
  access_token: string;
  refresh_token: string;
  token_type: "bearer";
  expires_in: number;
}

export interface RestaurantView {
  restaurant_id: string;
  name: string;
  city: string;
  cuisine: string;
  rating: number | null;
  available: boolean;
}

export interface DishView {
  dish_id: string;
  name: string;
  price_minor: number;
  diet: FoodDiet | null;
  jain: boolean | null;
  allergens: string[] | null;
  spice: Spice | null;
  spice_level?: number | null;
  available: boolean;
  prep_minutes: number | null;
  eta_minutes: number | null;
}

export interface CartLine extends DishView {
  quantity: number;
  line_total_minor: number;
}

export interface Constraints {
  diet?: Diet | null;
  allergens?: string[];
  max_budget?: string | number | null;
  max_eta_minutes?: number | null;
  spice?: Spice | null;
  max_spice_level?: number | null;
}

export interface CartView {
  cart_id: string;
  version: number;
  restaurant: RestaurantView | null;
  items: CartLine[];
  subtotal_minor: number;
  total_minor: number;
  eta_minutes: number | null;
  constraints: Constraints;
  warnings: Problem[];
}

export interface OrderLine {
  dish_id: string;
  name: string;
  quantity: number;
  unit_price_minor: number;
}

export interface StatusChange {
  status: OrderStatus;
  at: string;
}

export interface OrderView {
  order_id: string;
  restaurant_id: string;
  restaurant_name: string;
  status: OrderStatus;
  total_minor: number;
  eta_minutes: number | null;
  created_at: string;
  items: OrderLine[];
  history: StatusChange[];
  simulated: true;
}

export interface EventView {
  id: string;
  sequence: number;
  resource_id: string;
  kind: string;
  version: number;
  at: string;
  correlation_id: string | null;
  payload: Record<string, string | number | boolean>;
}

export interface Frequency {
  id: string;
  order_count: number;
}

export interface Preferences {
  profile: {
    diet: Diet;
    allergens: string[];
    city: string;
    budget: string | number | null;
  };
  sample_orders: number;
  frequent_dishes: Frequency[];
  frequent_restaurants: Frequency[];
  typical_total_minor: number | null;
  observed_through: string | null;
  provenance: "delivered_orders";
}

export interface WeatherContext {
  temperature_c: number;
  precipitation_mm: number;
  humidity_pct?: number | null;
  condition: string;
  source?: string;
}

export interface EligibleDishOption {
  restaurant_id: string;
  restaurant_name: string;
  cuisine: string;
  dish_id: string;
  dish_name: string;
  price_minor: number;
  eta_minutes: number | null;
  diet: string | null;
  jain?: boolean | null;
  spice_level?: number | null;
  rating?: number | null;
}

export interface ContextualOptions {
  context: {
    city: string;
    timezone?: string;
    local_time_iso?: string;
    local_hour: number;
    meal_period?: string;
    weather: WeatherContext | null;
    weather_available?: boolean;
  };
  eligible_dishes?: EligibleDishOption[];
  eligible_options?: EligibleDishOption[];
}

export interface GenieContextResponse {
  profile: Profile;
  cart: CartView | null;
  preferences: Preferences | null;
  contextual_options: ContextualOptions | null;
  messages?: Array<{ role: "user" | "assistant"; text: string }>;
  kitchens_open?: boolean;
  voice_available?: boolean;
  session_durable?: boolean;
}

export interface LiveInteractionCredentials {
  voice_session_id: string;
  interaction_id: string;
  auth_token: string;
  model_id: string;
  api_version: "v1beta";
}

export interface VoiceTurnRequest {
  voice_session_id: string;
  utterance_id: string;
  utterance: string;
  is_final: boolean;
  is_background_speech: boolean;
}

export type GroupStatus =
  | "OPEN"
  | "LOCKED"
  | "ORDERED"
  | "CANCELLED"
  | "EXPIRED";

export interface Preview {
  cart: CartView;
  confirmation_id: string;
  expires_at: string;
  requires_high_value_approval: boolean;
}

export interface GroupMemberView {
  user_id: string;
  display_label: string;
  is_host: boolean;
  subtotal_minor: number;
}

export interface GroupItemView {
  item_id: string;
  dish_id: string;
  dish_name: string;
  user_id: string;
  added_by_label: string;
  quantity: number;
  unit_price_minor: number;
  line_total_minor: number;
  available: boolean;
}

export interface GroupView {
  group_id: string;
  host_user_id: string;
  is_host: boolean;
  status: GroupStatus;
  version: number;
  restaurant: RestaurantView | null;
  budget_minor: number | null;
  total_minor: number;
  invite_expires_at: string;
  invite_revoked: boolean;
  members: GroupMemberView[];
  items: GroupItemView[];
  order: OrderView | null;
}

export interface GroupCreateResponse {
  group: GroupView;
  invite_token: string;
}

export interface GroupCheckoutResponse {
  group: GroupView;
  preview: Preview;
}

export interface RestaurantMatch extends RestaurantView {
  matching_dishes: DishView[];
}

export interface SearchResult {
  restaurants: RestaurantMatch[];
  next_offset: number | null;
}

export interface ChatTurnRequest {
  message: string;
  approved_confirmation_id?: string | null;
}

export interface ToolTrace {
  tool: string;
  operation_label: string;
  latency_ms: number;
  is_error: boolean;
  error_code: string | null;
}

export interface TurnTrace {
  timestamp: string;
  route_role: string;
  route_reason: string;
  states: AgentState[];
  tool_calls: ToolTrace[];
  total_input_tokens: number;
  total_output_tokens: number;
  total_latency_ms: number;
  clarification_requested: boolean;
  checkout_confirmation_pending: boolean;
  high_value_confirmation_pending: boolean;
}

export interface AgentReply {
  text: string;
  state: AgentState;
  pending_confirmation_id: string | null;
  requires_high_value_approval: boolean;
  placed_order_id: string | null;
  cart: CartView | null;
  ignored: boolean;
  trace: TurnTrace;
}

export const CITIES = [
  "Bengaluru",
  "Mumbai",
  "Delhi",
  "Hyderabad",
  "Chennai",
  "Pune",
] as const;

export const RECOGNIZED_ALLERGENS = [
  "peanut",
  "tree nut",
  "milk",
  "egg",
  "gluten",
  "wheat",
  "soy",
  "sesame",
  "fish",
  "shellfish",
  "mustard",
  "celery",
  "sulphite",
] as const;

export const MCP_TOOL_LABELS: Record<string, string> = {
  search_restaurants: "Searching eligible restaurants",
  get_menu: "Retrieving the menu",
  add_to_cart: "Updating your cart",
  view_cart: "Checking your cart",
  preview_order: "Reviewing your order",
  place_order: "Placing your approved order",
  track_order: "Checking order progress",
  cancel_order: "Cancelling your order",
};

export const TERMINAL_ORDER_STATES: ReadonlySet<OrderStatus> = new Set([
  "DELIVERED",
  "CANCELLED",
]);

export const CANCELLABLE_ORDER_STATES: ReadonlySet<OrderStatus> = new Set([
  "PLACED",
  "ACCEPTED",
]);

export function formatInr(minorUnits: number): string {
  const rupees = minorUnits / 100;
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(rupees);
}

export function formatRupees(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "No limit";
  const num = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(num)) return "No limit";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(num);
}
