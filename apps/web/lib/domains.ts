function cleanUrl(value: string | undefined, fallback: string): string {
  const raw = (value ?? "").trim();
  const url = raw || fallback;
  return url.replace(/\/+$/, "");
}

export const PUBLIC_SITE_URL = cleanUrl(
  process.env.NEXT_PUBLIC_PUBLIC_SITE_URL,
  "https://hoopstreet.space",
);
export const APP_URL = cleanUrl(
  process.env.NEXT_PUBLIC_APP_URL,
  "https://app.hoopstreet.space",
);
export const SIGN_IN_URL = `${APP_URL}/login`;
export const SIGNIN_ALIAS_URL = `${PUBLIC_SITE_URL}/signin`;
export const SIGNUP_ALIAS_URL = `${PUBLIC_SITE_URL}/signup`;
export const APP_SIGNUP_URL = `${APP_URL}/signup`;
export const GET_STARTED_URL = SIGN_IN_URL;
export const APP_AUTH_CALLBACK_URL = `${APP_URL}/api/auth/callback`;
export const CLERK_GOOGLE_CALLBACK_URL =
  "https://clerk.hoopstreet.space/v1/oauth_callback";

export const PUBLIC_HOST = "hoopstreet.space";
export const WWW_HOST = "www.hoopstreet.space";
export const APP_HOST = "app.hoopstreet.space";

export function normalizeHost(host: string | null | undefined): string {
  if (!host) return "";
  const first = host.split(",")[0]?.trim().toLowerCase() ?? "";
  return first.split(":")[0] ?? "";
}

export function isPublicHost(host: string | null | undefined): boolean {
  const normalized = normalizeHost(host);
  return normalized === PUBLIC_HOST || normalized === WWW_HOST;
}

export function isAppHost(host: string | null | undefined): boolean {
  return normalizeHost(host) === APP_HOST;
}

export function isPublicLandingRoute(
  host: string | null | undefined,
  pathname: string,
): boolean {
  return isPublicHost(host) && pathname === "/";
}

export function isPublicAuthAliasRoute(
  host: string | null | undefined,
  pathname: string,
): boolean {
  if (pathname !== "/signin" && pathname !== "/signup") return false;
  return isPublicHost(host) || isAppHost(host);
}

export function safeCallbackPath(input: string | null | undefined): string {
  const raw = (input ?? "").trim();
  if (!raw) return "/market";
  try {
    if (raw.startsWith("/")) {
      if (raw.startsWith("//") || raw.startsWith("/\\")) return "/market";
      return raw;
    }
    const url = new URL(raw);
    if (url.origin === APP_URL) return `${url.pathname}${url.search}`;
    if (url.origin === PUBLIC_SITE_URL) return `${url.pathname}${url.search}`;
  } catch {
    return "/market";
  }
  return "/market";
}

export function publicHostLoginRedirect(
  host: string | null | undefined,
  pathname: string,
  search: string,
): string | null {
  if (!isPublicHost(host)) return null;
  if (pathname !== "/login" && !pathname.startsWith("/login/")) return null;
  return `${SIGN_IN_URL}${search}`;
}

export function buildAppLoginUrl(callback?: string | null): string {
  const safe = safeCallbackPath(callback);
  if (safe === "/market") return SIGN_IN_URL;
  return `${SIGN_IN_URL}?redirect_url=${encodeURIComponent(safe)}`;
}
