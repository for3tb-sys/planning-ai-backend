FROM python:3.13-slim-bookworm AS build
ARG LIBREDWG_VERSION=0.13.3
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl build-essential xz-utils && rm -rf /var/lib/apt/lists/*
WORKDIR /src
RUN curl --fail --show-error --location --retry 3 "https://ftp.gnu.org/gnu/libredwg/libredwg-${LIBREDWG_VERSION}.tar.xz" -o source.tar.xz && tar -xf source.tar.xz --strip-components=1 && ./configure --prefix=/opt/libredwg --disable-shared && make -j2 && make install
FROM python:3.13-slim-bookworm
COPY --from=build /opt/libredwg /opt/libredwg
ENV PATH="/opt/libredwg/bin:$PATH"
WORKDIR /app
COPY brain_release/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && dwg2dxf --version
RUN useradd --create-home --uid 10001 brain
USER brain
ENTRYPOINT ["dwg2dxf"]
CMD ["--version"]
