"use client";

import type {
  AgentConfig,
  AgentEvent,
  AgentLayerFinding,
  AgentLayerInvocation,
  AgentLayerKnowledge,
  AgentLayerMemory,
  AgentLayerProvider,
  AgentLayerProviderTest,
  AgentLayerReview,
  AgentLayerRuntime,
  AgentLayerSearch,
  AgentLayerSkill,
  AgentLayerTool,
  AgentRun,
  AIProvider,
  AIProviderCatalogEntry,
  AIProviderTestResult,
  Analytics,
  AutoTradeResult,
  AutoTradeStatus,
  Backtest,
  Candle,
  CostPreview,
  EarnAnalytics,
  Fill,
  Health,
  Integration,
  InviteCreated,
  LedgerEntry,
  MarketOverview,
  MFAChallenge,
  MFAEnrollment,
  MFARecoveryCodes,
  MFAStatus,
  Notification,
  OAuthAuthorize,
  OAuthIdentity,
  OAuthProvider,
  OAuthProviderName,
  Order,
  Portfolio,
  RiskEvent,
  RiskSummary,
  Setting,
  SettingField,
  SessionInfo,
  Strategy,
  TokenResponse,
  Trade,
  User,
} from "./types";
import type {
  AnalyticsAgentRun,
  AnalyticsAgentsResponse,
  BinanceStatus,
  BotReport,
  CandlesResponse,
  CoverageResponse,
  CreatedToken,
  EarningsReport,
  FreshnessResponse,
  IntegrationAudit,
  LoginActivityResponse,
  IntegrationCapabilities,
  MarginReport,
  MarketDataHealth,
  MarketPricesResponse,
  McpServer,
  McpTemplate,
  PersonalToken,
  TokenScope,
  TokenScopeResponse,
  PortfolioHistory,
  PortfolioReport,
  ReconciliationHistory,
  ReconciliationReport,
  SyncErrorsResponse,
  SyncJobsResponse,
} from "./types-readonly";

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000/api/v1";
const TOKEN_KEY = "open_trade_token";
const REFRESH_KEY = "open_trade_refresh";

/**
 * What a reconnect answers. `state` is the actionable outcome, not a boolean:
 * an expired key (needs_key) and an unreachable provider (unreachable) need
 * completely different things from the user, so collapsing them into `ok: false`
 * would be the bug this feature exists to avoid.
 */
export type AIProviderReconnectResult = {
  state: "connected" | "needs_key" | "unreachable";
  ok: boolean;
  detail: string;
  provider: AIProvider;
};

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

type ClerkWindow = Window & {
  Clerk?: { session?: { getToken: () => Promise<string | null> } };
};

/**
 * The bearer token for API calls.
 *
 * When Clerk is loaded (the deployment sets NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY)
 * its short-lived session token wins: the API verifies it against Clerk's
 * JWKS. Otherwise the legacy local session token from localStorage is used, so
 * the app still runs without Clerk.
 */
export async function getAuthToken(): Promise<string | null> {
  if (typeof window === "undefined") return null;
  const clerk = (window as ClerkWindow).Clerk;
  if (clerk?.session) {
    try {
      const token = await clerk.session.getToken();
      if (token) return token;
    } catch {
      /* expired or offline: fall back to the local session */
    }
  }
  return window.localStorage.getItem(TOKEN_KEY);
}

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_KEY);
}

export function setTokens(access: string, refresh: string) {
  window.localStorage.setItem(TOKEN_KEY, access);
  window.localStorage.setItem(REFRESH_KEY, refresh);
}

export function clearTokens() {
  window.localStorage.removeItem(TOKEN_KEY);
  window.localStorage.removeItem(REFRESH_KEY);
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = await getAuthToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(init.headers as Record<string, string>),
  };
  if (token) headers.Authorization = `Bearer ${token}`;

  // A network-level failure (the API origin unreachable, a blocked CORS
  // preflight, DNS/TLS trouble) makes `fetch` reject with a bare TypeError
  // whose message is the unhelpful "Failed to fetch". Surface what actually
  // happened and where, so the Integrations page can say something a person
  // can act on instead of echoing the browser's wording.
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, { ...init, headers, cache: "no-store" });
  } catch (err) {
    const reason = err instanceof Error ? err.message : String(err);
    throw new ApiError(
      0,
      `Cannot reach the Open Trade API at ${BASE} (${reason}). ` +
        "The request never got a response — check that the API is up and that this " +
        "origin is allowed by its CORS configuration.",
    );
  }
  if (res.status === 401 && typeof window !== "undefined") {
    clearTokens();
    if (!window.location.pathname.startsWith("/login")) window.location.href = "/login";
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

const get = <T,>(p: string) => request<T>(p);
const post = <T,>(p: string, body?: unknown) =>
  request<T>(p, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });
/**
 * POST with extra headers.
 *
 * Needed for the MFA sign-in flow: the challenge token is deliberately *not* a
 * session, so it cannot travel as a bearer token. It goes in the
 * ``X-MFA-Challenge`` header, which the API honours on the two enrollment
 * routes only.
 */
const postWithHeaders = <T,>(p: string, body: unknown, headers: Record<string, string>) =>
  request<T>(p, {
    method: "POST",
    body: body === undefined ? undefined : JSON.stringify(body),
    headers,
  });
const patch = <T,>(p: string, body: unknown) =>
  request<T>(p, { method: "PATCH", body: JSON.stringify(body) });
const put = <T,>(p: string, body: unknown) =>
  request<T>(p, { method: "PUT", body: JSON.stringify(body) });
const del = <T,>(p: string) => request<T>(p, { method: "DELETE" });

export const api = {
  // auth
  register: (body: { email: string; password: string; display_name?: string; initial_capital_php?: string }) =>
    post<TokenResponse>("/auth/register", body),
  login: (body: { email: string; password: string }) =>
    post<TokenResponse | MFAChallenge>("/auth/login", body),
  me: () => get<User>("/auth/me"),

  // profile (account menu)
  profile: () => get<User>("/profile"),
  updateProfile: (body: { display_name?: string; email?: string; avatar_url?: string | null }) =>
    patch<User>("/profile", body),
  changePassword: (body: { current_password: string; new_password: string }) =>
    post<void>("/profile/password", body),

  // market
  marketOverview: () => get<MarketOverview>("/market/overview"),
  marketFx: (force = false) =>
    get<{
      php_per_usdt: string;
      observed_at: string;
      source: string;
      is_live: boolean;
      note: string;
      age_seconds: number;
      stale: boolean;
      refresh_interval_seconds: number;
      server_time: string;
    }>(`/market/fx${force ? "?force=true" : ""}`),
  candles: (symbol: string, interval = "1h", limit = 200) =>
    get<Candle[]>(`/market/candles?symbol=${symbol}&interval=${interval}&limit=${limit}`),
  quality: (interval = "1h") =>
    get<{ symbol: string; interval: string; score: string; passed: boolean; gap_count: number; issues: string[] }[]>(
      `/market/quality?interval=${interval}`,
    ),

  // portfolio
  portfolio: () => get<Portfolio>("/portfolio"),
  orders: (limit = 50) => get<Order[]>(`/portfolio/orders?limit=${limit}`),
  fills: (limit = 50) => get<Fill[]>(`/portfolio/fills?limit=${limit}`),
  ledger: (limit = 100) => get<LedgerEntry[]>(`/portfolio/ledger?limit=${limit}`),
  placeOrder: (body: {
    symbol: string;
    side: "buy" | "sell";
    quantity?: string;
    quote_budget?: string;
    order_type?: "market" | "limit";
    limit_price?: string;
  }) => post<Order>("/portfolio/orders", body),
  swap: (body: { from_asset: string; to_asset: string; quantity: string; client_order_id?: string }) =>
    post<Order[]>("/portfolio/swap", body),
  cancelOrder: (id: string) => del<Order>(`/portfolio/orders/${id}`),
  costPreview: (body: { symbol: string; side: "buy" | "sell"; quantity?: string; quote_budget?: string }) =>
    post<CostPreview>("/portfolio/cost-preview", body),
  resetPortfolio: () => post<Portfolio>("/portfolio/reset"),

  // agent
  agentConfig: () => get<AgentConfig>("/agent/config"),
  updateAgentConfig: (body: Partial<AgentConfig>) => patch<AgentConfig>("/agent/config", body),
  runAgent: (objective = "") => post<AgentRun>(`/agent/run?objective=${encodeURIComponent(objective)}`),
  agentRuns: (limit = 20) => get<AgentRun[]>(`/agent/runs?limit=${limit}`),
  agentEvents: (limit = 50) => get<AgentEvent[]>(`/agent/events?limit=${limit}`),
  agentQueue: () => get<Record<string, number>>("/agent/queue"),
  killSwitch: (engage: boolean) => post<AgentConfig>(`/agent/kill-switch?engage=${engage}`),

  // strategies
  strategies: () => get<Strategy[]>("/strategies"),
  createStrategy: (body: {
    name: string;
    kind: string;
    description?: string;
    params?: Record<string, unknown>;
    symbols?: string[];
    interval?: string;
  }) => post<Strategy>("/strategies", body),
  deleteStrategy: (id: string) => del<void>(`/strategies/${id}`),
  backtest: (body: {
    symbol: string;
    interval?: string;
    kind?: string;
    params?: Record<string, unknown>;
    bars?: number;
  }) => post<Backtest>("/strategies/backtest", body),
  backtests: (limit = 20) => get<Backtest[]>(`/strategies/backtests?limit=${limit}`),

  // risk
  riskSummary: () => get<RiskSummary>("/risk/summary"),
  riskEvents: (limit = 50) => get<RiskEvent[]>(`/risk/events?limit=${limit}`),
  acknowledgeRisk: (id: string) => post<RiskEvent>(`/risk/events/${id}/acknowledge`),

  // analytics + journal
  analytics: () => get<Analytics>("/analytics"),
  journal: (limit = 100) => get<Trade[]>(`/journal?limit=${limit}`),
  updateJournal: (id: string, body: { notes: string; tags: string[] }) =>
    patch<Trade>(`/journal/${id}`, body),

  // notifications
  notifications: (unreadOnly = false) =>
    get<Notification[]>(`/notifications?unread_only=${unreadOnly}`),
  unreadCount: () => get<{ unread: number }>("/notifications/unread-count"),
  markRead: (id: string) => post<Notification>(`/notifications/${id}/read`),
  markAllRead: () => post<void>("/notifications/read-all"),

  // integrations
  integrationCatalog: () =>
    get<{ provider: string; display_name: string; description: string }[]>("/integrations/catalog"),
  integrations: () => get<Integration[]>("/integrations"),
  connectIntegration: (provider: string) => post<Integration>(`/integrations/${provider}/connect`),
  authorizeIntegration: (provider: string) =>
    get<{ provider: string; authorize_url: string; redirect_uri: string; state: string }>(
      `/integrations/${provider}/authorize`,
    ),
  completeIntegration: (provider: string, code: string, state: string) =>
    post<Integration>(
      `/integrations/${provider}/callback?code=${encodeURIComponent(code)}&state=${encodeURIComponent(state)}`,
    ),
  syncIntegration: (id: string) => post<Integration>(`/integrations/${id}/sync`),
  reconnectIntegration: (id: string) => post<Integration>(`/integrations/${id}/reconnect`),
  // Composio: providers and OAuth are managed inside Composio, then the
  // connected apps are synced in as connectors.
  composioConnected: () =>
    get<{
      connected: {
        id: string;
        app_slug: string;
        app_name: string;
        status: string;
        account_label: string | null;
      }[];
    }>("/integrations/composio/connected"),
  composioSync: () =>
    post<{ created: number; updated: number; total: number }>("/integrations/composio/sync"),
  /**
   * Is the Composio credential actually usable? Answers the question the
   * Integrations page could not answer before: a key that is present but
   * rejected by Composio looked identical to a working one.
   */
  composioHealth: () =>
    get<{
      configured: boolean;
      ok: boolean;
      api_version: string;
      auth_mode: string | null;
      toolkits_visible: number | null;
      connected_accounts: number | null;
      error: string | null;
    }>("/integrations/composio/health"),
  probeIntegration: (id: string) =>
    post<{ provider: string; status: string; ok: boolean; tools?: string[]; error?: string }>(
      `/integrations/${id}/probe`,
    ),
  updateIntegration: (id: string, body: { enabled?: boolean; display_name?: string }) =>
    patch<Integration>(`/integrations/${id}`, body),
  disconnectIntegration: (id: string) => del<void>(`/integrations/${id}`),

  // tool contracts and the live-trading denylist
  toolContracts: () =>
    get<{
      tools: {
        name: string;
        description: string;
        input_schema: Record<string, unknown>;
        effect: string;
        connector: string;
        permission: string;
      }[];
      count: number;
      effects: string[];
    }>("/tools"),
  toolDenylist: () =>
    get<{ denylist: string[]; enforced: boolean; note: string }>("/tools/denylist"),
  validateToolCall: (name: string, args: Record<string, unknown>) =>
    post<{ ok: boolean; errors: string[]; contract: Record<string, unknown> | null }>(
      "/tools/validate",
      { name, arguments: args },
    ),

  // AI provider failover chain
  aiChain: () =>
    get<{
      chain: {
        position: number;
        provider_id: string;
        provider: string;
        display_name: string;
        base_url: string;
        models: string[];
        is_default: boolean;
        last_test_ok: boolean;
        last_test_error: string | null;
        last_tested_at: string | null;
        in_cooldown: boolean;
        cooldown_remaining_seconds: number;
      }[];
      count: number;
      max_attempts: number;
      cooldown_seconds: number;
    }>("/ai-providers/chain"),
  testAiChain: () =>
    post<{
      ok: boolean;
      provider: string | null;
      model: string | null;
      text: string | null;
      error: string | null;
      attempts: {
        provider: string;
        model: string | null;
        ok: boolean;
        status_code: number | null;
        error: string | null;
        latency_ms: number;
      }[];
    }>("/ai-providers/chain/test"),
  resetAiChain: () => post<{ ok: boolean }>("/ai-providers/chain/reset"),

  // custom MCP servers (inbound and outbound)
  mcpServers: () => get<McpServer[]>("/integrations/mcp"),
  mcpTemplates: () => get<McpTemplate[]>("/integrations/mcp/templates"),
  createMcp: (body: Record<string, unknown>) => post<{ id: string }>("/integrations/mcp", body),
  deleteMcp: (id: string) => del<void>(`/integrations/mcp/${id}`),

  // personal / developer tokens
  tokenScopes: () =>
    get<TokenScopeResponse>("/integrations/tokens/scopes"),
  tokens: () => get<PersonalToken[]>("/integrations/tokens"),
  createToken: (body: Record<string, unknown>) =>
    post<CreatedToken>("/integrations/tokens", body),
  revokeToken: (id: string) => del<void>(`/integrations/tokens/${id}`),

  sessions: () => get<SessionInfo[]>("/profile/sessions"),
  revokeAllSessions: () => post<{ revoked: number }>("/profile/sessions/revoke-all"),
  loginActivity: () => get<LoginActivityResponse>("/profile/login-activity"),
  revokeSession: (id: string) => post<{ revoked: number }>(`/profile/sessions/${id}/revoke`),

  // settings
  settings: () => get<Setting[]>("/settings"),
  settingFields: () => get<SettingField[]>("/settings/fields"),
  saveSetting: (key: string, value: unknown) => put<Setting>("/settings", { key, value }),

  // automated paper trading (paper orders only)
  autoTradeStatus: () => get<AutoTradeStatus>("/agent/auto-trade"),
  autoTradeRun: () => post<AutoTradeResult>("/agent/auto-trade/run"),

  // health
  health: () => get<Health>("/health"),

  // -- AI providers -------------------------------------------------------
  providerCatalog: () => get<AIProviderCatalogEntry[]>("/ai-providers/catalog"),
  providers: () => get<AIProvider[]>("/ai-providers"),
  createProvider: (body: {
    provider: AIProvider["provider"];
    display_name: string;
    base_url?: string;
    api_key: string;
    model_list?: string[];
    enabled?: boolean;
    is_default?: boolean;
  }) => post<AIProvider>("/ai-providers", body),
  updateProvider: (
    id: string,
    body: Partial<Pick<AIProvider, "display_name" | "base_url" | "model_list" | "enabled" | "is_default">>,
  ) => patch<AIProvider>(`/ai-providers/${id}`, body),
  testProvider: (id: string) => post<AIProviderTestResult>(`/ai-providers/${id}/test`),
  reconnectProvider: (id: string) =>
    post<AIProviderReconnectResult>(`/ai-providers/${id}/reconnect`),
  rotateProviderKey: (id: string, api_key: string) =>
    post<AIProvider>(`/ai-providers/${id}/rotate`, { api_key }),
  revokeProviderKey: (id: string) => post<AIProvider>(`/ai-providers/${id}/revoke`),
  deleteProvider: (id: string) => del<void>(`/ai-providers/${id}`),

  // -- OAuth --------------------------------------------------------------
  oauthProviders: () => get<OAuthProvider[]>("/oauth/providers"),
  oauthAuthorize: (provider: string) => get<OAuthAuthorize>(`/oauth/${provider}/authorize`),
  oauthCallback: (body: { provider: OAuthProviderName; code: string; state: string }) =>
    post<TokenResponse | MFAChallenge>("/oauth/callback", body),
  oauthLinkAuth0: () => post<OAuthAuthorize>("/oauth/auth0/link", {}),
  oauthIdentities: () => get<OAuthIdentity[]>("/oauth/identities"),
  unlinkIdentity: (id: string) => del<void>(`/oauth/identities/${id}`),

  // -- MFA ----------------------------------------------------------------
  mfaStatus: () => get<MFAStatus>("/mfa/status"),
  mfaEnroll: () => post<MFAEnrollment>("/mfa/enroll"),
  mfaEnrollConfirm: (code: string) =>
    post<MFARecoveryCodes>("/mfa/enroll/confirm", { code }),
  /**
   * Enrollment during a login challenge.
   *
   * The user has no session yet — only the short-lived challenge token — so the
   * token rides in ``X-MFA-Challenge``. Without this the MFA-mandatory account
   * that has not enrolled could never get past the login page.
   */
  mfaEnrollWithChallenge: (mfaToken: string) =>
    postWithHeaders<MFAEnrollment>("/mfa/enroll", undefined, {
      "X-MFA-Challenge": mfaToken,
    }),
  mfaEnrollConfirmWithChallenge: (mfaToken: string, code: string) =>
    postWithHeaders<MFARecoveryCodes>(
      "/mfa/enroll/confirm",
      { code },
      { "X-MFA-Challenge": mfaToken },
    ),
  mfaVerify: (mfa_token: string, code: string) =>
    post<TokenResponse>(`/mfa/verify?mfa_token=${encodeURIComponent(mfa_token)}`, { code }),
  mfaRegenerateRecoveryCodes: (code: string) =>
    post<MFARecoveryCodes>("/mfa/recovery-codes", { code }),
  mfaDisable: (code: string) => post<void>("/mfa/disable", { code }),

  // -- invites ------------------------------------------------------------
  createInvite: (body: { email: string; purpose: "admin_invite" | "password_reset" }) =>
    post<InviteCreated>("/admin/invites", body),
  listInvites: () => get<Record<string, string | null>[]>("/admin/invites"),
  redeemInvite: (body: { token: string; password: string }) =>
    post<{ email: string; password_set: boolean; mfa_enrollment_required: boolean; message: string }>(
      "/auth/invites/redeem",
      body,
    ),
  requestPasswordReset: (email: string) =>
    post<{ accepted: boolean; detail: string }>("/auth/password-reset/request", { email }),

  // -- Binance Earn (read-only) -------------------------------------------
  earnAnalytics: () => get<EarnAnalytics>("/binance-earn/analytics"),
  earnCapabilities: () => get<Record<string, unknown>>("/binance-earn/capabilities"),

  // -- read-only Binance integration & analytics ---------------------------
  marketDataHealth: () => get<MarketDataHealth>("/market-data/health"),
  marketDataPrices: (symbols: string) =>
    get<MarketPricesResponse>(`/market-data/prices?symbols=${encodeURIComponent(symbols)}`),
  marketDataCandles: (symbol: string, interval: string, limit = 200) =>
    get<CandlesResponse>(
      `/market-data/candles?symbol=${encodeURIComponent(symbol)}&interval=${encodeURIComponent(interval)}&limit=${limit}`,
    ),
  marketDataCoverage: () => get<CoverageResponse>("/market-data/coverage"),
  marketDataFreshness: (symbols: string, intervals: string) =>
    get<FreshnessResponse>(
      `/market-data/freshness?symbols=${encodeURIComponent(symbols)}&intervals=${encodeURIComponent(intervals)}`,
    ),
  binanceStatus: () => get<BinanceStatus>("/binance/status"),
  binanceSyncJobs: (limit = 50) => get<SyncJobsResponse>(`/binance/sync-jobs?limit=${limit}`),
  binanceErrors: (limit = 100) => get<SyncErrorsResponse>(`/binance/errors?limit=${limit}`),
  portfolioReport: (days = 90) => get<PortfolioReport>(`/analytics/portfolio?days=${days}`),
  portfolioHistory: (days = 90) => get<PortfolioHistory>(`/analytics/portfolio/history?days=${days}`),
  earningsReport: (days = 365) => get<EarningsReport>(`/analytics/earnings?days=${days}`),
  botReport: (days = 90) => get<BotReport>(`/analytics/bots?days=${days}`),
  marginReport: (days = 90) => get<MarginReport>(`/analytics/margin?days=${days}`),
  reconciliation: (days = 30) => get<ReconciliationReport>(`/analytics/reconciliation?days=${days}`),
  reconciliationHistory: (limit = 50) =>
    get<ReconciliationHistory>(`/analytics/reconciliation/history?limit=${limit}`),
  analyticsAgents: () => get<AnalyticsAgentsResponse>("/analytics/agents"),
  analyticsAgentRun: (name: string) =>
    get<AnalyticsAgentRun>(`/analytics/agents/${encodeURIComponent(name)}`),
  integrationAudit: (limit = 200) => get<IntegrationAudit>(`/audit/integration?limit=${limit}`),
  integrationCapabilities: () => get<IntegrationCapabilities>("/audit/capabilities"),

  // -- agent layer ---------------------------------------------------------
  // Analyse / classify / notify / recommend only. No endpoint here can place,
  // modify or cancel anything, and none returns a credential.
  agentLayerRuntime: () => get<AgentLayerRuntime>("/agent-layer/runtime"),
  agentLayerProviders: () => get<AgentLayerProvider[]>("/agent-layer/providers"),
  agentLayerTestProvider: (id: string) =>
    post<AgentLayerProviderTest>(`/agent-layer/providers/${encodeURIComponent(id)}/test`),
  syncOpenRouterFreeModels: () => post<AgentLayerProvider>("/agent-layer/providers/openrouter-free/sync"),
  agentLayerKnowledge: () => get<AgentLayerKnowledge[]>("/agent-layer/knowledge"),
  agentLayerSearch: (q: string, limit = 10) =>
    get<AgentLayerSearch>(
      `/agent-layer/knowledge/search?q=${encodeURIComponent(q)}&limit=${limit}`,
    ),
  agentLayerMemory: (limit = 50) => get<AgentLayerMemory[]>(`/agent-layer/memory?limit=${limit}`),
  agentLayerSkills: () => get<AgentLayerSkill[]>("/agent-layer/skills"),
  agentLayerTools: () => get<AgentLayerTool[]>("/agent-layer/tools"),
  agentLayerInvocations: (limit = 50) =>
    get<AgentLayerInvocation[]>(`/agent-layer/invocations?limit=${limit}`),
  agentLayerImprovements: (limit = 50) =>
    get<AgentLayerFinding[]>(`/agent-layer/improvements?limit=${limit}`),
  agentLayerReview: (limit = 50) =>
    post<AgentLayerReview>(`/agent-layer/improvements/review?limit=${limit}`),
};
