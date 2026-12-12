import { NextResponse } from "next/server";

import { APP_URL } from "@/lib/domains";

// Compatibility only: Clerk handles OAuth callbacks on its own domain
// (https://clerk.hoopstreet.space/v1/oauth_callback). This NextAuth-style
// path redirects into the Clerk sign-in page; it never exchanges codes.
export function GET() {
  return NextResponse.redirect(`${APP_URL}/login`, { status: 302 });
}
