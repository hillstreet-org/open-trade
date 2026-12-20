"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

/**
 * Notifications is a panel, not a page.
 *
 * The bell in the top bar and the sidebar entry both open the same panel, so
 * there is exactly one notification surface. This route exists so an old
 * bookmark still works: it forwards to the workspace with the panel open.
 */
export default function NotificationsRedirect() {
  const router = useRouter();
  useEffect(() => {
    router.replace("/#notifications");
  }, [router]);
  return (
    <div className="flex min-h-screen items-center justify-center text-xs text-slate-500">
      Opening notifications…
    </div>
  );
}
