FROM node:22-bookworm-slim AS builder

ENV PNPM_HOME=/pnpm \
    PATH=/pnpm:$PATH \
    NEXT_TELEMETRY_DISABLED=1

RUN npm install --global pnpm@11.9.0

WORKDIR /repo
COPY . .

# next.config.ts 的 rewrites 在 build 时固化；在这里指向 compose 内的 API 服务。
ARG DSH_API_INTERNAL_URL=http://api:8001
ENV DSH_API_INTERNAL_URL=$DSH_API_INTERNAL_URL

RUN pnpm install --frozen-lockfile --filter @dsh-rh/dsh-web...
RUN pnpm --filter @dsh-rh/dsh-web build

FROM node:22-bookworm-slim AS runner

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=3000

WORKDIR /app

RUN groupadd --system --gid 1001 nextjs \
    && useradd --system --uid 1001 --gid nextjs --no-create-home --home-dir /app --shell /usr/sbin/nologin nextjs

# standalone 输出在 monorepo 根下保留 apps/dsh-web/server.js 的相对路径。
COPY --from=builder --chown=nextjs:nextjs /repo/apps/dsh-web/.next/standalone ./
COPY --from=builder --chown=nextjs:nextjs /repo/apps/dsh-web/.next/static ./apps/dsh-web/.next/static

USER nextjs
EXPOSE 3000

CMD ["node", "apps/dsh-web/server.js"]
