"use client";

import { useEffect } from "react";

import { buildAppLoginUrl, safeCallbackPath, SIGN_IN_URL } from "@/lib/domains";

// Single redirect implementation for /signin, /signup and the
// /api/auth/callback compatibility page. Client-side only so the Pages
// static export can prerender every alias. Only safe relative callbacks
// (or same-origin hoopstreet URLs) are honoured; anything else goes to
// the Clerk login page with the default app destination.
export function AuthRedirect() {
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const callback =
      params.get("callback") ?? params.get("callbackUrl") ?? params.get("redirect_url");
    window.location.replace(buildAppLoginUrl(safeCallbackPath(callback)));
  }, []);
  return (
    <main className="flex min-h-screen items-center justify-center px-4">
      <p className="text-xs text-slate-500">
        Redirecting to sign in…{" "}
        <a className="underline" href={SIGN_IN_URL}>
          Continue
        </a>
      </p>
    </main>
  );
}
