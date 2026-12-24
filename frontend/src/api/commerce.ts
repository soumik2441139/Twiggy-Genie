import type {
  CartView,
  GroupCheckoutResponse,
  GroupCreateResponse,
  GroupView,
  LoginRequest,
  OrderView,
  Preferences,
  Profile,
  ProfileUpdate,
  SearchResult,
  SessionTokens,
  SignupRequest,
} from "../types/contracts";
import { COMMERCE_API_URL, requestJson } from "./client";

export const commerceApi = {
  signup(body: SignupRequest): Promise<SessionTokens> {
    return requestJson<SessionTokens>(`${COMMERCE_API_URL}/api/auth/signup`, {
      method: "POST",
      body,
    });
  },

  login(body: LoginRequest): Promise<SessionTokens> {
    return requestJson<SessionTokens>(`${COMMERCE_API_URL}/api/auth/login`, {
      method: "POST",
      body,
    });
  },

  refresh(refreshToken: string): Promise<SessionTokens> {
    return requestJson<SessionTokens>(`${COMMERCE_API_URL}/api/auth/refresh`, {
      method: "POST",
      body: { refresh_token: refreshToken },
    });
  },

  logout(token: string): Promise<void> {
    return requestJson<void>(`${COMMERCE_API_URL}/api/auth/logout`, {
      method: "POST",
      token,
    });
  },

  getProfile(token: string): Promise<Profile> {
    return requestJson<Profile>(`${COMMERCE_API_URL}/api/profile`, { token });
  },

  updateProfile(token: string, body: ProfileUpdate): Promise<Profile> {
    return requestJson<Profile>(`${COMMERCE_API_URL}/api/profile`, {
      method: "PUT",
      token,
      body,
    });
  },

  getPreferences(token: string): Promise<Preferences> {
    return requestJson<Preferences>(`${COMMERCE_API_URL}/api/profile/preferences`, {
      token,
    });
  },

  getCart(token: string): Promise<CartView> {
    return requestJson<CartView>(`${COMMERCE_API_URL}/api/cart`, { token });
  },

  listOrders(token: string, limit = 20, offset = 0): Promise<OrderView[]> {
    return requestJson<OrderView[]>(
      `${COMMERCE_API_URL}/api/orders?limit=${limit}&offset=${offset}`,
      { token }
    );
  },

  getOrder(token: string, orderId: string): Promise<OrderView> {
    return requestJson<OrderView>(`${COMMERCE_API_URL}/api/orders/${orderId}`, {
      token,
    });
  },

  cancelOrder(token: string, orderId: string): Promise<OrderView> {
    return requestJson<OrderView>(
      `${COMMERCE_API_URL}/api/orders/${orderId}/cancel`,
      { method: "POST", token }
    );
  },

  approveHighValue(token: string, confirmationId: string): Promise<void> {
    return requestJson<void>(
      `${COMMERCE_API_URL}/api/orders/high-value-approval`,
      {
        method: "POST",
        token,
        body: {
          confirmation_id: confirmationId,
          acknowledge_high_value: true,
        },
      }
    );
  },

  placeOrder(
    token: string,
    confirmationId: string,
    acknowledgeHighValue = false
  ): Promise<OrderView> {
    return requestJson<OrderView>(`${COMMERCE_API_URL}/api/orders`, {
      method: "POST",
      token,
      body: {
        confirmation_id: confirmationId,
        acknowledge_high_value: acknowledgeHighValue,
      },
    });
  },

  searchRestaurants(token: string, query = ""): Promise<SearchResult> {
    const qs = query.trim()
      ? `?query=${encodeURIComponent(query.trim())}&limit=8`
      : "?limit=8";
    return requestJson<SearchResult>(
      `${COMMERCE_API_URL}/api/restaurants${qs}`,
      { token }
    );
  },

  createGroup(
    token: string,
    body: { display_label: string; budget?: number | null }
  ): Promise<GroupCreateResponse> {
    return requestJson<GroupCreateResponse>(`${COMMERCE_API_URL}/api/groups`, {
      method: "POST",
      token,
      body,
    });
  },

  joinGroup(
    token: string,
    body: { invite_token: string; display_label: string }
  ): Promise<GroupView> {
    return requestJson<GroupView>(`${COMMERCE_API_URL}/api/groups/join`, {
      method: "POST",
      token,
      body,
    });
  },

  getGroup(token: string, groupId: string): Promise<GroupView> {
    return requestJson<GroupView>(`${COMMERCE_API_URL}/api/groups/${groupId}`, {
      token,
    });
  },

  addGroupItem(
    token: string,
    groupId: string,
    body: { dish_id: string; quantity: number; expected_version: number }
  ): Promise<GroupView> {
    return requestJson<GroupView>(
      `${COMMERCE_API_URL}/api/groups/${groupId}/items`,
      { method: "POST", token, body }
    );
  },

  updateGroupItem(
    token: string,
    groupId: string,
    itemId: string,
    body: { quantity: number; expected_version: number }
  ): Promise<GroupView> {
    return requestJson<GroupView>(
      `${COMMERCE_API_URL}/api/groups/${groupId}/items/${itemId}`,
      { method: "PATCH", token, body }
    );
  },

  deleteGroupItem(
    token: string,
    groupId: string,
    itemId: string
  ): Promise<GroupView> {
    return requestJson<GroupView>(
      `${COMMERCE_API_URL}/api/groups/${groupId}/items/${itemId}`,
      { method: "DELETE", token }
    );
  },

  leaveGroup(token: string, groupId: string): Promise<void> {
    return requestJson<void>(`${COMMERCE_API_URL}/api/groups/${groupId}/leave`, {
      method: "POST",
      token,
    });
  },

  cancelGroup(token: string, groupId: string): Promise<GroupView> {
    return requestJson<GroupView>(
      `${COMMERCE_API_URL}/api/groups/${groupId}/cancel`,
      { method: "POST", token }
    );
  },

  unlockGroup(token: string, groupId: string): Promise<GroupView> {
    return requestJson<GroupView>(
      `${COMMERCE_API_URL}/api/groups/${groupId}/unlock`,
      { method: "POST", token }
    );
  },

  checkoutGroup(
    token: string,
    groupId: string,
    body: { expected_version: number; replace_existing_cart: boolean }
  ): Promise<GroupCheckoutResponse> {
    return requestJson<GroupCheckoutResponse>(
      `${COMMERCE_API_URL}/api/groups/${groupId}/checkout`,
      { method: "POST", token, body }
    );
  },
};
