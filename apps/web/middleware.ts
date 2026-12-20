import { clerkMiddleware, createRouteMatcher } from "@clerk/nextjs/server";
import { NextResponse, type NextRequest } from "next/server";

import {
  SIGN_IN_URL,
  isPublicAuthAliasRoute,
  isPublicLandingRoute,
  publicHostLoginRedirect,
} from "@/lib/domains";

const isPublicRoute = createRouteMatcher([
  "/login(.*)",
  "/signin(.*)",
  "/signup(.*)",
  "/api/auth/callback",
  "/.well-known/poppy.json",
]);

const SAFE_AGENT_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

const withClerk = clerkMiddleware(
  async (auth, request) => {
    const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
    // Single canonical login on the app host: apex /login redirects there
    // (preserving ?redirect_url=...) instead of serving a second login page.
    const loginRedirect = publicHostLoginRedirect(
      host,
      request.nextUrl.pathname,
      request.nextUrl.search,
    );
    if (loginRedirect) return NextResponse.redirect(loginRedirect);
    const publicLanding =
      isPublicLandingRoute(host, request.nextUrl.pathname) ||
      isPublicAuthAliasRoute(host, request.nextUrl.pathname);
    if (!publicLanding && !isPublicRoute(request)) await auth.protect();

    // Personal Agent Protocol agents inherit a user's session. Keep agent
    // sessions read-only by default; only ordinary human sessions may mutate.
    // Public discovery still needs to be readable before sign-in.
    const session = await auth();
    const agentSession = Boolean((session as { agent?: unknown }).agent);
    if (agentSession && !SAFE_AGENT_METHODS.has(request.method)) {
      return NextResponse.json(
        { error: "Agent sessions are read-only in this application" },
        { status: 403 },
      );
    }

    return NextResponse.next();
  },
  // signInUrl is required: without it auth.protect() rewrites to Clerk's
  // internal /clerk_* path, which has no route in this app and 404s.
  { poppy: true, signInUrl: SIGN_IN_URL },
);

/**
 * Clerk middleware, only when a Clerk instance is configured.
 *
 * Without NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY the app keeps its own login page
 * and token handling, so this is a pass-through.
 */
export default function middleware(request: NextRequest, event: unknown) {
  if (!process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY) return NextResponse.next();
  return (withClerk as unknown as (req: NextRequest, ev: unknown) => unknown)(request, event);
}

export const config = {
  matcher: [
    // Skip Next internals and static files, run on everything else.
    "/((?!_next|[^?]*\\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest)).*)",
    "/(api|trpc)(.*)",
  ],
};
