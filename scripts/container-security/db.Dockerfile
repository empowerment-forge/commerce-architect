FROM docker.io/library/golang:1.26-bookworm AS gosu-build

# Rebuild the official PostgreSQL image's gosu 1.20 helper from its upstream
# source with the maintained Go toolchain, which supplies the fixed stdlib.
RUN CGO_ENABLED=0 GOTOOLCHAIN=local GOBIN=/out \
    go install github.com/tianon/gosu@29b939aa5bd4dc588af765b8248f6e39150d2565

FROM docker.io/library/postgres:16
COPY --from=gosu-build /out/gosu /usr/local/bin/gosu
# Compose uses local PostgreSQL without TLS. Remove the unused image-generated
# fallback certificate and key rather than suppressing the secret finding.
RUN rm -f /etc/ssl/private/ssl-cert-snakeoil.key /etc/ssl/certs/ssl-cert-snakeoil.pem \
    && gosu --version && gosu postgres id -u
