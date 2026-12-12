import { headers } from "next/headers";
import { redirect } from "next/navigation";

import { PublicLandingPage } from "@/components/public-landing";
import { isPublicHost } from "@/lib/domains";

export default async function Home() {
  // Static Pages export cannot read request headers; it only ever serves
  // the public landing content.
  if (process.env.OPEN_TRADE_PAGES_EXPORT === "1") return <PublicLandingPage />;
  const requestHeaders = await headers();
  const host = requestHeaders.get("x-forwarded-host") ?? requestHeaders.get("host");
  if (isPublicHost(host)) return <PublicLandingPage />;
  redirect("/market");
}
