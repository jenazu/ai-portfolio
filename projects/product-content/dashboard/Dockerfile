# The review dashboard. Build from the repo root, which holds the .dockerignore:
#   docker build -f projects/product-content/dashboard/Dockerfile .
# The build needs network access: npm packages and the Hanken Grotesk font.

FROM node:26-alpine AS build
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1 BUILD_STANDALONE=1
COPY projects/product-content/dashboard/package.json projects/product-content/dashboard/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY projects/product-content/dashboard ./
RUN npm run build


FROM node:26-alpine
WORKDIR /app
COPY --from=build --chown=node /app/.next/standalone ./
COPY --from=build --chown=node /app/.next/static ./.next/static
# Listens on every address inside the container; compose publishes it on 127.0.0.1 only.
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3001
USER node
EXPOSE 3001
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --start-interval=1s --retries=3 \
    CMD ["wget", "-qO", "/dev/null", "http://127.0.0.1:3001/"]
CMD ["node", "server.js"]
