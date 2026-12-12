import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { APP_URL, SIGN_IN_URL } from "@/lib/domains";
import { PublicLandingPage } from "./public-landing";

describe("PublicLandingPage", () => {
  it("offers one clean app CTA through Clerk on the app host", async () => {
    const html = renderToStaticMarkup(await PublicLandingPage());
    expect(html).toContain("Open Trade");
    expect(html).toContain("Open the app");
    expect(html).toContain(`href="${APP_URL}"`);
    expect(html).toContain(`href="${SIGN_IN_URL}"`);
    expect(html).not.toContain("Create account");
    expect(html).not.toContain("Continue with Google");
    expect(html).not.toContain("Paper-only engine");
    expect(html).not.toContain("No exchange orders");
    expect(html).not.toContain("App: ");
    expect(html).toContain("Simulated");
    expect(html).toContain("No real funds");
    expect(html).not.toContain("accounts.google.com");
    expect(html).not.toContain("profit");
    expect(html).not.toContain("appmedo");
    // professional fintech sections
    expect(html).toContain("Security by design");
    expect(html).toContain("Connect your workflow");
    expect(html).toContain("Public market preview");
    expect(html).toContain("How it works");
    expect(html).toContain("Clerk");
    expect(html).toContain("JWKS");
  });
});
