FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home appuser
COPY water_ai ./water_ai
USER appuser
EXPOSE 8080
CMD ["uvicorn","water_ai.api:app","--host","0.0.0.0","--port","8080","--workers","1","--limit-concurrency","8"]
