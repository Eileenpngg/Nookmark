FROM node:22-slim

# Run as the non-root "node" user that the image provides; it owns /app
WORKDIR /app
RUN chown node:node /app
USER node

# Dependencies first: this layer is cached until package*.json change
COPY --chown=node:node package.json package-lock.json ./
RUN npm ci

COPY --chown=node:node . .

EXPOSE 5180
CMD ["npm", "run", "dev"]
