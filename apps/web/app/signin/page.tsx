import { redirect } from "next/navigation";

import { buildAppLoginUrl, safeCallbackPath } from "@/lib/domains";

export default async function SigninAliasPage({
  searchParams,
}: {
  searchParams?: Promise<{ callback?: string | string[]; callbackUrl?: string | string[]; redirect_url?: string | string[] }>;
}) {
  const params = (await searchParams) ?? {};
  const raw = params.callback ?? params.callbackUrl ?? params.redirect_url;
  const callback = Array.isArray(raw) ? raw[0] : raw;
  redirect(buildAppLoginUrl(safeCallbackPath(callback ?? null)));
}
