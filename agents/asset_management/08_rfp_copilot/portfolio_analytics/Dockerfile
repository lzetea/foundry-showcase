FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    WOODGROVE_DATA_DIR=/app/data \
    PORT=8090

WORKDIR /app
COPY portfolio_analytics/requirements.txt /app/requirements.txt
# pip < 26 crashes evaluating langchain-azure-ai's extra markers ("Invalid version: 'hosting'").
RUN pip install --no-cache-dir --upgrade pip && pip install --no-cache-dir -r /app/requirements.txt

# Build context is staged by agents/asset_management/08_rfp_copilot/deploy.py:
#   portfolio_analytics/  funddata/  data/funds.json  data/returns_monthly.csv
COPY funddata /app/funddata
COPY portfolio_analytics /app/portfolio_analytics
COPY data /app/data

RUN useradd --create-home --uid 10001 app && chown -R app /app
USER app

EXPOSE 8090
CMD ["python", "-m", "portfolio_analytics.server"]
