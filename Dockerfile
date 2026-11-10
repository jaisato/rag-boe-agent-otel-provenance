FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Sin root (uid 1000, el habitual del host con el bind mount ./storage). storage/
# es del usuario: un volumen con nombre nuevo hereda ese dueño al crearse.
RUN useradd --create-home --uid 1000 app \
    && mkdir -p storage/index storage/provenance \
    && chown -R app:app storage
USER app
EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
