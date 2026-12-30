# My Sky for Docker: only the program, the list of time zones and the certificates for safe connections.
# The finished programs have to be in program/amd64 and program/arm64, see .github/workflows/package.yml.
FROM --platform=$BUILDPLATFORM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS files
RUN apt-get update -q && apt-get install -y -q --no-install-recommends ca-certificates tzdata \
    && mkdir -p /new/etc/ssl/certs /new/usr/share /new/usr/bin \
    && cp -L /etc/ssl/certs/ca-certificates.crt /new/etc/ssl/certs/ \
    && cp -a /usr/share/zoneinfo /new/usr/share/ \
    && echo "my-sky:x:990:990::/var/lib/my-sky:/usr/sbin/nologin" > /new/etc/passwd \
    && echo "my-sky:x:990:" > /new/etc/group \
    && install -d -o 990 -g 990 -m 700 /new/var/lib/my-sky \
    && ln -s my-sky /new/usr/bin/my-sky-setup

FROM scratch
COPY --from=files /new /
ARG TARGETARCH
COPY --chmod=755 program/$TARGETARCH/my-sky /usr/bin/my-sky
COPY program/copyright /usr/share/doc/my-sky/copyright
ENV MY_SKY_DOCKER=1 PATH=/usr/bin
USER 990:990
VOLUME /var/lib/my-sky
EXPOSE 5000
HEALTHCHECK --interval=2m --timeout=10s --start-period=30s CMD ["my-sky", "health"]
CMD ["my-sky"]
