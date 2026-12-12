import { headers } from "next/headers";
import { redirect } from "next/navigation";

import { PublicLandingPage } from "@/components/public-landing";
import { isPublicHost } from "@/lib/domains";

export default async function Home() {
  const requestHeaders = await headers();
  const host = requestHeaders.get("x-forwarded-host") ?? requestHeaders.get("host");
  if (isPublicHost(host)) return <PublicLandingPage />;
  redirect("/market");
}
