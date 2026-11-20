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

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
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
  const token = getToken();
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
      if (body && typeof body.detail === "string") detail = body.detail;
    } catch {
      // Non-JSON error body: keep the status text.
    }
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

function get<T>(path: string) {
  return request<T>(path);
}

function post<T>(path: string, body?: unknown) {
  return request<T>(path, {
    method: "POST",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

function patch<T>(path: string, body: unknown) {
  return request<T>(path, { method: "PATCH", body: JSON.stringify(body) });
}

function del<T>(path: string) {
  return request<T>(path, { method: "DELETE" });
}

export const api = {
  // auth
  login: (email: string, password: string) =>
    post<TokenResponse>("/auth/login", { email, password }),
  register: (email: string, password: string, full_name?: string) =>
    post<TokenResponse>("/auth/register", { email, password, full_name }),
  me: () => get<User>("/profile/me"),
  refresh: (refresh_token: string) => post<TokenResponse>("/auth/refresh", { refresh_token }),

  // market
  overview: () => get<MarketOverview>("/market/overview"),
  candles: (symbol: string, interval = "1h", limit = 200) =>
    get<Candle[]>(`/market/candles?symbol=${symbol}&interval=${interval}&limit=${limit}`),

  // trading
  portfolio: () => get<Portfolio>("/portfolio"),
  resetPortfolio: () => post<Portfolio>("/portfolio/reset"),
  ledger: (limit = 100) => get<LedgerEntry[]>(`/portfolio/ledger?limit=${limit}`),
  orders: () => get<Order[]>("/orders"),
  placeOrder: (body: Record<string, unknown>) => post<Order>("/orders", body),
  cancelOrder: (id: string) => del<Order>(`/orders/${id}`),
  fills: () => get<Fill[]>("/fills"),
  trades: () => get<Trade[]>("/trades"),

  // agent
  agentConfig: () => get<AgentConfig>("/agent/config"),
  updateAgentConfig: (body: Partial<AgentConfig>) => patch<AgentConfig>("/agent/config", body),
  agentRuns: (limit = 50) => get<AgentRun[]>(`/agent/runs?limit=${limit}`),
  runAgent: () => post<AgentRun>("/agent/run"),
  agentEvents: () => get<AgentEvent[]>("/agent/events"),

  // agent layer
  agentLayerRuntime: () => get<AgentLayerRuntime>("/agent/layer/runtime"),
  agentLayerProviders: () => get<AgentLayerProvider[]>("/agent/layer/providers"),
  testAgentLayerProvider: (id: string) =>
    post<AgentLayerProviderTest>(`/agent/layer/providers/${id}/test`),
  agentLayerTools: () => get<AgentLayerTool[]>("/agent/layer/tools"),
  agentLayerSkills: () => get<AgentLayerSkill[]>("/agent/layer/skills"),
  agentLayerMemory: () => get<AgentLayerMemory[]>("/agent/layer/memory"),
  agentLayerKnowledge: () => get<AgentLayerKnowledge[]>("/agent/layer/knowledge"),
  agentLayerInvocations: (limit = 50) =>
    get<AgentLayerInvocation[]>(`/agent/layer/invocations?limit=${limit}`),
  agentLayerFindings: () => get<AgentLayerFinding[]>("/agent/layer/findings"),
  agentLayerReviews: () => get<AgentLayerReview[]>("/agent/layer/reviews"),
  agentLayerSearch: (q: string) =>
    get<AgentLayerSearch>(`/agent/layer/search?q=${encodeURIComponent(q)}`),

  // risk
  riskSummary: () => get<RiskSummary>("/risk/summary"),
  riskEvents: () => get<RiskEvent[]>("/risk/events"),

  // analytics
  analytics: (days = 30) => get<Analytics>(`/analytics?days=${days}`),
  backtest: (body: Record<string, unknown>) => post<Backtest>("/strategy/backtest", body),
  strategies: () => get<Strategy[]>("/strategy"),
  costPreview: (body: Record<string, unknown>) => post<CostPreview>("/strategy/cost-preview", body),

  // auto trade
  autoTradeStatus: () => get<AutoTradeStatus>("/agent/auto-trade"),
  setAutoTrade: (body: Record<string, unknown>) => post<AutoTradeResult>("/agent/auto-trade", body),

  // health
  health: () => get<Health>("/health"),

  // settings
  settings: () => get<Setting[]>("/settings"),
  settingFields: () => get<SettingField[]>("/settings/fields"),
  updateSetting: (key: string, value: unknown) => patch<Setting>(`/settings/${key}`, { value }),

  // oauth identities
  oauthProviders: () => get<OAuthProvider[]>("/oauth/providers"),
  oauthIdentities: () => get<OAuthIdentity[]>("/oauth/identities"),
  oauthAuthorize: (provider: string) => get<OAuthAuthorize>(`/oauth/${provider}/authorize`),
  unlinkOAuth: (provider: string) => del<void>(`/oauth/${provider}`),

  // mfa
  mfaStatus: () => get<MFAStatus>("/mfa/status"),
  mfaEnroll: () => post<MFAEnrollment>("/mfa/enroll"),
  mfaActivate: (code: string) => post<MFARecoveryCodes>("/mfa/activate", { code }),
  mfaChallenge: (challenge: string, code: string) =>
    post<TokenResponse>("/mfa/challenge", { challenge, code }),
  mfaDisable: (code: string) => post<void>("/mfa/disable", { code }),

  // invites
  invites: () => get<InviteCreated[]>("/invites"),
  createInvite: (body: Record<string, unknown>) => post<InviteCreated>("/invites", body),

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

  // read-only Binance analytics
  binanceStatus: () => get<BinanceStatus>("/binance/status"),
  marketDataHealth: () => get<MarketDataHealth>("/binance/market-data/health"),
  marketPrices: (symbols?: string) =>
    get<MarketPricesResponse>(
      `/binance/market-data/prices${symbols ? `?symbols=${encodeURIComponent(symbols)}` : ""}`,
    ),
  candlesReadonly: (symbol: string, interval = "1h", limit = 200) =>
    get<CandlesResponse>(
      `/binance/market-data/candles?symbol=${symbol}&interval=${interval}&limit=${limit}`,
    ),
  freshness: () => get<FreshnessResponse>("/binance/market-data/freshness"),
  coverage: () => get<CoverageResponse>("/binance/market-data/coverage"),
  syncJobs: (limit = 50) => get<SyncJobsResponse>(`/binance/sync/jobs?limit=${limit}`),
  syncErrors: (limit = 50) => get<SyncErrorsResponse>(`/binance/sync/errors?limit=${limit}`),
  portfolioReport: () => get<PortfolioReport>("/binance/analytics/portfolio"),
  portfolioHistory: (days = 30) =>
    get<PortfolioHistory>(`/binance/analytics/portfolio/history?days=${days}`),
  earningsReport: (days = 30) => get<EarningsReport>(`/binance/analytics/earnings?days=${days}`),
  marginReport: () => get<MarginReport>("/binance/analytics/margin"),
  botReport: (days = 90) => get<BotReport>(`/binance/analytics/bots?days=${days}`),
  reconciliationReport: () => get<ReconciliationReport>("/binance/analytics/reconciliation"),
  reconciliationHistory: (limit = 30) =>
    get<ReconciliationHistory>(`/binance/analytics/reconciliation/history?limit=${limit}`),
  integrationAudit: () => get<IntegrationAudit>("/binance/analytics/integration-audit"),
  integrationCapabilities: () =>
    get<IntegrationCapabilities>("/binance/analytics/capabilities"),
  analyticsAgents: () => get<AnalyticsAgentsResponse>("/binance/analytics/agents"),
  analyticsAgentRuns: (limit = 50) =>
    get<AnalyticsAgentRun[]>(`/binance/analytics/agents/runs?limit=${limit}`),

  // AI providers (credentials)
  providerCatalog: () => get<AIProviderCatalogEntry[]>("/ai-providers/catalog"),
  providers: () => get<AIProvider[]>("/ai-providers"),
  createProvider: (body: {
    provider: string;
    display_name: string;
    api_key: string;
    base_url?: string;
    model_list?: string[];
    is_default?: boolean;
  }) => post<AIProvider>("/ai-providers", body),
  updateProvider: (
    id: string,
    body: { display_name?: string; enabled?: boolean; is_default?: boolean; model_list?: string[] },
  ) => patch<AIProvider>(`/ai-providers/${id}`, body),
  testProvider: (id: string) => post<AIProviderTestResult>(`/ai-providers/${id}/test`),
  rotateProviderKey: (id: string, api_key: string) =>
    post<AIProvider>(`/ai-providers/${id}/rotate`, { api_key }),
  revokeProviderKey: (id: string) => post<AIProvider>(`/ai-providers/${id}/revoke`),
};
