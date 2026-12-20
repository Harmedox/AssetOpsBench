FROM docker.io/library/debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c
WORKDIR /app
COPY orders.csv /app/data/orders.csv
RUN mkdir -p /app/output
COPY data/thresholds.csv /app/data/thresholds.csv
