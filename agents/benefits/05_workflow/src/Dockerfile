FROM python:3.12-slim

RUN groupadd --system app && useradd --system --gid app --create-home --home-dir /home/app app

WORKDIR /app

COPY requirements.txt constraints.txt ./
# No global --pip install --pre: it lets the whole transitive graph resolve to
# pre-releases and breaks pydantic/openai at request time. constraints.txt pins
# every transitive package to the last build that ran successfully.
RUN pip install --no-cache-dir --upgrade pip \
 && pip install --no-cache-dir -r requirements.txt -c constraints.txt

COPY . .

RUN chown -R app:app /app
USER app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8088

EXPOSE 8088

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:8088/health', timeout=3); sys.exit(0)" || exit 1

CMD ["python", "server.py"]
