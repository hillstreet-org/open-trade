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

export default nextConfig;
