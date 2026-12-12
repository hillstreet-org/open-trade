import { describe, expect, it } from "vitest";

import {
  APP_AUTH_CALLBACK_URL,
  APP_URL,
  CLERK_GOOGLE_CALLBACK_URL,
  GET_STARTED_URL,
  PUBLIC_SITE_URL,
  APP_SIGNUP_URL,
  SIGNIN_ALIAS_URL,
  SIGNUP_ALIAS_URL,
  SIGN_IN_URL,
  buildAppLoginUrl,
  publicHostLoginRedirect,
  isAppHost,
  isPublicAuthAliasRoute,
  isPublicHost,
  isPublicLandingRoute,
  normalizeHost,
  safeCallbackPath,
} from "./domains";

describe("open trade domains", () => {
  it("publishes the public + app + sign-in URLs", () => {
    expect(PUBLIC_SITE_URL).toBe("https://hoopstreet.space");
    expect(APP_URL).toBe("https://app.hoopstreet.space");
    expect(SIGN_IN_URL).toBe("https://app.hoopstreet.space/login");
  });

  it("normalizes forwarded hosts", () => {
    expect(normalizeHost("App.Hoopstreet.Space:443")).toBe("app.hoopstreet.space");
    expect(normalizeHost("hoopstreet.space, app.hoopstreet.space")).toBe("hoopstreet.space");
    expect(normalizeHost("")).toBe("");
    expect(normalizeHost(null)).toBe("");
  });

  it("recognizes public + app hosts", () => {
    expect(isPublicHost("hoopstreet.space")).toBe(true);
    expect(isPublicHost("www.hoopstreet.space")).toBe(true);
    expect(isPublicHost("app.hoopstreet.space")).toBe(false);
    expect(isAppHost("app.hoopstreet.space")).toBe(true);
  });

  it("publishes get started + compatibility callback URLs", () => {
    expect(GET_STARTED_URL).toBe("https://app.hoopstreet.space/login");
    expect(SIGNIN_ALIAS_URL).toBe("https://hoopstreet.space/signin");
    expect(APP_AUTH_CALLBACK_URL).toBe("https://app.hoopstreet.space/api/auth/callback");
    expect(CLERK_GOOGLE_CALLBACK_URL).toBe("https://clerk.hoopstreet.space/v1/oauth_callback");
    expect(buildAppLoginUrl("/trade")).toBe("https://app.hoopstreet.space/login?redirect_url=%2Ftrade");
    expect(buildAppLoginUrl("https://evil.example/phish")).toBe("https://app.hoopstreet.space/login");
    expect(safeCallbackPath("//evil.example")).toBe("/market");
    expect(safeCallbackPath("/portfolio")).toBe("/portfolio");
    expect(isPublicAuthAliasRoute("hoopstreet.space", "/signin")).toBe(true);
    expect(isPublicAuthAliasRoute("app.hoopstreet.space", "/signin")).toBe(true);
    expect(isPublicAuthAliasRoute("evil.example", "/signin")).toBe(false);
    expect(SIGNUP_ALIAS_URL).toBe("https://hoopstreet.space/signup");
    expect(APP_SIGNUP_URL).toBe("https://app.hoopstreet.space/signup");
    expect(isPublicAuthAliasRoute("hoopstreet.space", "/signup")).toBe(true);
    expect(isPublicAuthAliasRoute("app.hoopstreet.space", "/signup")).toBe(true);
  });

  it("canonicalizes public-host /login to the app host login", () => {
    expect(publicHostLoginRedirect("hoopstreet.space", "/login", "?redirect_url=%2Ftrade")).toBe(
      "https://app.hoopstreet.space/login?redirect_url=%2Ftrade",
    );
    expect(publicHostLoginRedirect("www.hoopstreet.space", "/login", "")).toBe(
      "https://app.hoopstreet.space/login",
    );
    expect(publicHostLoginRedirect("app.hoopstreet.space", "/login", "")).toBeNull();
    expect(publicHostLoginRedirect("hoopstreet.space", "/market", "")).toBeNull();
    expect(publicHostLoginRedirect("localhost:3000", "/login", "")).toBeNull();
  });

  it("exposes public landing only at public host root", () => {
    expect(isPublicLandingRoute("hoopstreet.space", "/")).toBe(true);
    expect(isPublicLandingRoute("www.hoopstreet.space", "/")).toBe(true);
    expect(isPublicLandingRoute("app.hoopstreet.space", "/")).toBe(false);
    expect(isPublicLandingRoute("hoopstreet.space", "/login")).toBe(false);
  });
});
