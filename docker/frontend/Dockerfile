FROM node:20-alpine

WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm install --no-audit --no-fund
COPY frontend/ ./

ARG NEXT_PUBLIC_BACKEND_URL=http://localhost:8100
ARG BACKEND_URL=http://backend:8100
ENV NEXT_PUBLIC_BACKEND_URL=${NEXT_PUBLIC_BACKEND_URL} \
    BACKEND_URL=${BACKEND_URL} \
    NEXT_TELEMETRY_DISABLED=1

RUN npm run build
EXPOSE 3100
CMD ["npm", "run", "start", "--", "--hostname", "0.0.0.0", "--port", "3100"]
