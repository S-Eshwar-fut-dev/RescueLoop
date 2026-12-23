FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -u 10001 -m rescue && mkdir /app/data && chown rescue:rescue /app/data
COPY --chown=rescue:rescue . .
USER rescue
ENV DB_PATH=/app/data/rescueloop.db PORT=8080 PYTHONUNBUFFERED=1
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.getenv('PORT','8080')+'/health', timeout=4)"
CMD ["python","-m","rescueloop"]
