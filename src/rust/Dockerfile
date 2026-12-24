# Build from src/, because the build reads ../proto and ../database:
#   docker build -f rust/Dockerfile -t mta-server .
FROM rust:1-bookworm AS build
RUN apt-get update && apt-get install -y --no-install-recommends protobuf-compiler
WORKDIR /src
COPY proto proto
COPY database database
COPY rust rust
RUN cargo build --release --locked --manifest-path rust/Cargo.toml

FROM debian:bookworm-slim
# Needed for HTTPS calls to the MTA.
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /src/rust/target/release/mta-server /usr/local/bin/mta-server
USER nobody
EXPOSE 8902
ENTRYPOINT ["mta-server", "--host", "0.0.0.0"]
