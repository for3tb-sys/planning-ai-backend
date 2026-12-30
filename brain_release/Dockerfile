FROM python:3.13-slim-bookworm
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd -m brain
USER brain
ENV PYTHONPATH=/app
CMD ["python", "-c", "import masar_runtime; print('Brain import OK')"]
