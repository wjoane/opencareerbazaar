FROM node:22-alpine AS base
WORKDIR /app
COPY apps/web/package*.json ./
RUN npm install
COPY apps/web ./

FROM base AS development
CMD ["npm", "run", "dev", "--", "--hostname", "0.0.0.0", "--port", "3000"]

FROM base AS production
RUN npm run build
CMD ["npm", "run", "start", "--", "--hostname", "0.0.0.0", "--port", "3000"]
