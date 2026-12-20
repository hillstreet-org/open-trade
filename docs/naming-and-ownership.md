# Open Trade naming and ownership standard

All infrastructure resource names use lowercase kebab-case. `{project}` is
`open-trade`. `{purpose}` is `api`, `web`, `worker`, or a specific worker
purpose. `{scope}` is `master`, `open-trade`, `prod`, `staging`, `dev`, or a
supplied team/environment scope. Do not invent an owner. Environment suffixes
use `-dev`, `-staging`, `-prod`, never underscores.

| Resource | Naming convention | Example |
|---|---|---|
| R2 storage | `{project}-os` | `open-trade-os` |
| Workers KV | `{project}-wk` | `open-trade-wk` |
| D1 database | `{project}-db` | `open-trade-db` |
| Artifacts | `{project}-af` | `open-trade-af` |
| Secrets Store | `{scope}-ss` | `master-ss` |
| Analytics Engine | `{project}-ae` | `open-trade-ae` |
| Worker | `{project}-{purpose}-worker` | `open-trade-api-worker` |

Existing services: `open-trade-web`, `open-trade-api`, project `open-trade`.
Secrets Store `open-trade-ss` only when `{scope}` is `open-trade`.

Domains are names, not infrastructure identifiers; do not rename
`hoopstreet.space`, `app.hoopstreet.space`, `clerk.hoopstreet.space`, or
`accounts.hoopstreet.space` accidentally.

## Domains and Clerk

- Public landing: `https://hoopstreet.space` (`www` redirects to apex at DNS/proxy)
- App: `https://app.hoopstreet.space`
- Sign-in / sign-up: `https://app.hoopstreet.space/login`
- Public alias: `https://hoopstreet.space/signin?callback=/trade`
  (redirects to app login with a safe relative callback only)
- Signup aliases: `https://hoopstreet.space/signup` and
  `https://app.hoopstreet.space/signup?callback=/trade`
  (same safe redirect to the Clerk login page)
- Fleet standard: this apex-landing + app-subdomain + Clerk setup is the
  reference pattern for all apps; each app keeps its own project/domains.
  `open-box` URLs are never used for `open-trade`.
- After sign-in / sign-up: `https://app.hoopstreet.space`
- After sign-out: `https://hoopstreet.space`
- Clerk Frontend API: `https://clerk.hoopstreet.space`
- Clerk Account Portal: `https://accounts.hoopstreet.space`

Google sign-in is provided by the Clerk `<SignIn />` component when the
Google connection is enabled in Clerk. Do not link directly to
`https://accounts.google.com/v3/signin/`; that bypasses Clerk client/state
verification.

Register the Clerk-managed Google callback in the Google OAuth client:

`https://clerk.hoopstreet.space/v1/oauth_callback`

`https://app.hoopstreet.space/api/auth/callback` is a compatibility redirect
into `/login` only. It is the NextAuth-style path, not the Clerk callback,
and must not be used to exchange OAuth codes.

Ownership: `{project}` scope owns project resources; `{scope}` scope owns
shared secrets; `{purpose}` names the worker responsibility. Secrets live in
the platform secret store only; never in the repository, chat, or logs.
