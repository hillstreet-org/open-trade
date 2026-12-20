import type { ReactNode } from "react";
import { NextResponse } from "next/server";

// Export-build stub: @clerk/nextjs registers Server Actions, which
// `output: export` (Cloudflare Pages CI) rejects. The standalone Railway
// build never uses this stub; webpack aliases @clerk/nextjs here only when
// OPEN_TRADE_PAGES_EXPORT=1 (see next.config.mjs).
export function ClerkProvider({ children }: { children?: ReactNode }) {
  return <>{children}</>;
}

export function SignIn() {
  return <div>Sign in</div>;
}

export function createRouteMatcher() {
  return () => false;
}

export function clerkMiddleware() {
  return async () => NextResponse.next();
}
