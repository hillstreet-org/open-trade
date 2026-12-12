import { ClerkProvider } from "@clerk/nextjs";
import type { Metadata } from "next";

import { PUBLIC_SITE_URL, SIGN_IN_URL } from "@/lib/domains";
import "./globals.css";

export const metadata: Metadata = {
  title: "Open Trade — Simulated Trading Workspace",
  description:
    "Paper-trading dashboard with a deterministic simulation engine. All balances and orders are simulated.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  const page = (
    <html lang="en" className="dark">
      <body>{children}</body>
    </html>
  );
  // Clerk is optional: without a publishable key the legacy local login flow
  // keeps working, so local development needs no Clerk instance.
  const publishableKey = process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY;
  if (!publishableKey) return page;
  return (
    <ClerkProvider
      publishableKey={publishableKey}
      signInUrl={SIGN_IN_URL}
      signUpUrl={SIGN_IN_URL}
      afterSignOutUrl={PUBLIC_SITE_URL}
    >
      {page}
    </ClerkProvider>
  );
}
