// Sentry 11 moved the build-time wrapper to its own subpath; the package root
// no longer exports it, so importing from "@sentry/nextjs" fails the build.
import { withSentryConfig } from "@sentry/nextjs/config";

/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  eslint: { ignoreDuringBuilds: true },
  // Emit a self-contained server bundle so the runtime image carries only the
  // files it actually needs (no dev dependencies, no full node_modules tree).
  output: "standalone",
  // The build sandbox has 1 CPU / 2 GB. Next's default worker pool forks one
  // process per core and OOMs during static generation; one worker is enough.
  experimental: {
    cpus: 1,
    workerThreads: false,
  },
};

// Source maps are uploaded only when a Sentry auth token is present, so a
// local or fork build without credentials still succeeds.
const sentryEnabled = Boolean(process.env.SENTRY_AUTH_TOKEN);

export default sentryEnabled
  ? withSentryConfig(nextConfig, {
      org: process.env.SENTRY_ORG ?? "hillstreet",
      project: process.env.SENTRY_PROJECT ?? "open-trade-web",
      authToken: process.env.SENTRY_AUTH_TOKEN,
      silent: true,
      // Upload maps, then strip them from the served bundle so source is not
      // exposed to the browser.
      widenClientFileUpload: true,
      sourcemaps: { deleteSourcemapsAfterUpload: true },
      disableLogger: true,
    })
  : nextConfig;
