"use client";

import { ClerkProvider } from "@clerk/nextjs";
import type { ReactNode } from "react";

import { PUBLIC_SITE_URL, SIGN_IN_URL } from "@/lib/domains";

// Client wrapper: importing @clerk/nextjs from the server layout pulls
// Server Actions into the graph and breaks `output: export` (Pages CI)
// unless the export-only stub alias in next.config.mjs applies.
export function ClerkProviderClient({
  publishableKey,
  children,
}: {
  publishableKey: string;
  children: ReactNode;
}) {
  return (
    <ClerkProvider
      publishableKey={publishableKey}
      signInUrl={SIGN_IN_URL}
      signUpUrl={SIGN_IN_URL}
      afterSignOutUrl={PUBLIC_SITE_URL}
    >
      {children}
    </ClerkProvider>
  );
}
