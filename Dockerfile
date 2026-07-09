FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Utilisateur non-root (requis par Hugging Face Spaces, bonne pratique partout).
# Les bases SQLite vivent dans assistant/ et les pièces jointes dans data/.
RUN useradd -m -u 1000 appuser && \
    mkdir -p data/uploads && \
    chown -R appuser:appuser /app
USER appuser
# Port : 8000 par défaut ; Hugging Face Spaces impose 7860 via la variable PORT.
EXPOSE 8000 7860
CMD ["sh", "-c", "python -m uvicorn api:app --host 0.0.0.0 --port ${PORT:-8000}"]
