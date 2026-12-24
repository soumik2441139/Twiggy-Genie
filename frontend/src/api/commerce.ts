import type {
  CartView,
  LoginRequest,
  OrderView,
  Preferences,
  Profile,
  ProfileUpdate,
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
};
