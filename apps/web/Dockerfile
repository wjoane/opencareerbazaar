FROM node:22-alpine AS base
WORKDIR /app
COPY apps/web/package*.json apps/web/.npmrc ./
RUN npm ci
COPY apps/web ./

FROM base AS development
CMD ["npm", "run", "dev", "--", "--hostname", "0.0.0.0", "--port", "3000"]

FROM base AS production
RUN npm run build
CMD ["npm", "run", "start", "--", "--hostname", "0.0.0.0", "--port", "3000"]
