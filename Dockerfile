FROM python:3.11-slim-bookworm AS dwg-build
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl build-essential && rm -rf /var/lib/apt/lists/*
ARG LIBREDWG_VERSION=0.13.3
RUN set -eu; \
    for host in https://ftp.gnu.org/gnu https://ftpmirror.gnu.org https://mirrors.kernel.org/gnu https://ftp.wayne.edu/gnu; do \
        if curl --proto '=https' --proto-redir '=https' -fsSL --connect-timeout 12 --max-time 90 \
            "$host/libredwg/libredwg-${LIBREDWG_VERSION}.tar.xz" -o /tmp/libredwg.part && \
            xz -t /tmp/libredwg.part; then \
            mv /tmp/libredwg.part /tmp/libredwg.tar.xz; break; \
        fi; \
    done; \
    test -s /tmp/libredwg.tar.xz && tar -xJf /tmp/libredwg.tar.xz -C /tmp && cd "/tmp/libredwg-${LIBREDWG_VERSION}" && ./configure --prefix=/opt/libredwg --disable-shared && make -j2 && make install
FROM python:3.11-slim-bookworm
COPY --from=dwg-build /opt/libredwg /opt/libredwg
ENV PATH="/opt/libredwg/bin:${PATH}"
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && dwg2dxf --version
COPY . .
RUN useradd --create-home appuser
USER appuser
CMD ["sh","-c","uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]
