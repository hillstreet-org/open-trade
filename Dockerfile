FROM node:20-slim
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --omit=dev
COPY src/ ./src/
COPY scripts/ ./scripts/
COPY public/ ./public/
EXPOSE 3000
ENV NODE_ENV=production
CMD ["node", "src/server.js"]
