/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  eslint: { ignoreDuringBuilds: true },
  // The build sandbox has 1 CPU / 2 GB. Next's default worker pool forks one
  // process per core and OOMs during static generation; one worker is enough.
  experimental: {
    cpus: 1,
    workerThreads: false,
  },
};

export default nextConfig;
