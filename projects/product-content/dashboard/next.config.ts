import type { NextConfig } from "next";

const config: NextConfig = {
  poweredByHeader: false,
  // The Dockerfile sets this to get a small image. `next start` does not support it.
  output: process.env.BUILD_STANDALONE ? "standalone" : undefined,
};

export default config;
