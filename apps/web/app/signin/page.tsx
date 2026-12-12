"use client";

import { useEffect } from "react";

import { buildAppLoginUrl, safeCallbackPath } from "@/lib/domains";

// Client page (not searchParams) so the Pages static export can prerender it.
export default function SigninAliasPage() {
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const callback =
      params.get("callback") ?? params.get("callbackUrl") ?? params.get("redirect_url");
    window.location.replace(buildAppLoginUrl(safeCallbackPath(callback)));
  }, []);
  return (
    <main className="flex min-h-screen items-center justify-center px-4">
      <p className="text-xs text-slate-500">Redirecting to sign in…</p>
    </main>
  );
}
