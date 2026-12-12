import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { APP_SIGNUP_URL, APP_URL, GET_STARTED_URL, SIGN_IN_URL } from "@/lib/domains";
import { PublicLandingPage } from "./public-landing";

describe("PublicLandingPage", () => {
  it("offers get started + signup options through Clerk on the app host", async () => {
    const html = renderToStaticMarkup(await PublicLandingPage());
    expect(html).toContain("Open Trade");
    expect(html).toContain("Get started");
    expect(html).toContain(`href="${GET_STARTED_URL}"`);
    expect(html).toContain("Create account");
    expect(html).toContain(`href="${APP_SIGNUP_URL}"`);
    expect(html).toContain("Continue with Google");
    expect(html).toContain(`href="${SIGN_IN_URL}"`);
    expect(html).toContain(`href="${APP_URL}"`);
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
