# My Sky for Docker. Build it in the main folder: docker build -f docker/Dockerfile -t my-sky .
FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979
RUN apt-get update -q && apt-get install -y -q --no-install-recommends python3 python3-flask ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --user-group --uid 990 --home-dir /var/lib/my-sky --shell /usr/sbin/nologin my-sky \
    && install -d -o my-sky -g my-sky -m 700 /var/lib/my-sky
COPY *.py *.sql *.json page.html LICENSE /usr/share/my-sky/
COPY static /usr/share/my-sky/static
COPY docker/prepare.py /usr/share/my-sky/prepare.py
COPY --chmod=755 docker/start.sh /usr/local/bin/my-sky-start
COPY --chmod=755 docker/my-sky-setup.sh /usr/local/bin/my-sky-setup
ARG VERSION=0.0.0
RUN echo "$VERSION" > /usr/share/my-sky/VERSION
# MALLOC_...: memory that is no longer needed goes back to the computer.
ENV MY_SKY_DOCKER=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/var/lib/my-sky USER=my-sky LOGNAME=my-sky \
    MALLOC_ARENA_MAX=1 MALLOC_MMAP_THRESHOLD_=65536 MALLOC_TRIM_THRESHOLD_=65536
USER my-sky
WORKDIR /usr/share/my-sky
VOLUME /var/lib/my-sky
EXPOSE 5000
HEALTHCHECK --interval=2m --timeout=10s --start-period=30s CMD ["python3", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/api/problems', timeout=8)"]
CMD ["my-sky-start"]
