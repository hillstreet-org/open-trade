"use client";

import { useEffect } from "react";

import { APP_URL } from "@/lib/domains";

// Compatibility only: Clerk handles OAuth callbacks on its own domain
// (https://clerk.hoopstreet.space/v1/oauth_callback). This NextAuth-style
// path redirects into the Clerk sign-in page; it never exchanges codes.
// A page (not a route handler) keeps the Cloudflare Pages static export valid.
export default function AuthCallbackCompatPage() {
  useEffect(() => {
    window.location.replace(`${APP_URL}/login`);
  }, []);
  return (
    <main className="flex min-h-screen items-center justify-center px-4">
      <p className="text-xs text-slate-500">
        Redirecting to sign in…{" "}
        <a className="underline" href={`${APP_URL}/login`}>
          Continue
        </a>
      </p>
    </main>
  );
}
