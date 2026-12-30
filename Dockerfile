FROM python:3.11-slim-bookworm AS dwg-build
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl build-essential && rm -rf /var/lib/apt/lists/*
ARG LIBREDWG_VERSION=0.13.3
RUN curl -fSL --retry 3 "https://ftp.gnu.org/gnu/libredwg/libredwg-${LIBREDWG_VERSION}.tar.xz" -o /tmp/libredwg.tar.xz && tar -xJf /tmp/libredwg.tar.xz -C /tmp && cd "/tmp/libredwg-${LIBREDWG_VERSION}" && ./configure --prefix=/opt/libredwg --disable-shared && make -j2 && make install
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
