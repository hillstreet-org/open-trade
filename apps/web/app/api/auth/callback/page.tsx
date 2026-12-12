import { AuthRedirect } from "@/components/auth-redirect";

// Compatibility only: Clerk handles OAuth callbacks on its own domain
// (https://clerk.hoopstreet.space/v1/oauth_callback). This NextAuth-style
// path redirects into the Clerk sign-in page; it never exchanges codes.
export default function AuthCallbackCompatPage() {
  return <AuthRedirect />;
}
