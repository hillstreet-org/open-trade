import { redirect } from "next/navigation";

/**
 * AI Providers lives in one place only: the account menu -> /settings/ai-providers.
 *
 * The sidebar used to carry its own entry to this duplicate page, which meant
 * two different screens managed the same rows. The sidebar entry is gone; this
 * route stays as a permanent redirect so existing bookmarks and any external
 * link still land on the real page instead of a 404.
 *
 * A redirect rather than a delete: removing the route outright would turn every
 * saved link into a dead end for no gain.
 */
export default function LegacyAiProvidersPage() {
  redirect("/settings/ai-providers");
}
