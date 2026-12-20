"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

/**
 * Security is no longer its own page.
 *
 * Profile details, avatar, password, 2FA, recovery codes, linked providers and
 * sessions all live on `/settings/profile` now — one page per thing. This route
 * is kept only so an existing bookmark still lands somewhere useful.
 */
export default function SecurityRedirect() {
  const router = useRouter();
  useEffect(() => {
    router.replace("/settings/profile");
  }, [router]);
  return (
    <div className="flex min-h-screen items-center justify-center text-xs text-slate-500">
      Two-factor and sessions now live on Profile &amp; password…
    </div>
  );
}
