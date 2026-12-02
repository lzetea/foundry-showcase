FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --uid 10001 demo \
    && mkdir /state && chown demo:demo /state
COPY agents ./agents
COPY data ./data
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    CONTOSO_MOCK_DB=/state/contoso-demo.sqlite3
USER demo
EXPOSE 8080
CMD ["python", "-m", "agents.benefits.tools.server", "--host", "0.0.0.0", "--port", "8080"]
