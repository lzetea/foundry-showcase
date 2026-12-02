FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    WOODGROVE_DATA_DIR=/app/data \
    WOODGROVE_DRAFTS_DB=/tmp/woodgrove-drafts.sqlite3

WORKDIR /app
COPY fund_api/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --upgrade pip && pip install --no-cache-dir -r /app/requirements.txt

# Build context is staged by agents/asset_management/08_rfp_copilot/deploy.py:
#   fund_api/  funddata/  data/funds.json  data/returns_monthly.csv
COPY funddata /app/funddata
COPY fund_api /app/fund_api
COPY data /app/data

RUN useradd --create-home --uid 10001 app && chown -R app /app
USER app

EXPOSE 8080
CMD ["uvicorn", "fund_api.app:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers"]
