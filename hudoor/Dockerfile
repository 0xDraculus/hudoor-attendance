FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Asia/Baghdad
WORKDIR /srv/hudoor
RUN groupadd -g 10001 hudoor && useradd -u 10001 -g hudoor -M hudoor && mkdir data && chown hudoor:hudoor data
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && pip check
COPY app ./app
COPY configure.py backup.py .env.example ./
FROM base AS tests
COPY requirements-test.txt .
COPY tests ./tests
RUN pip install --no-cache-dir -r requirements-test.txt && pip check
USER hudoor
CMD ["python","-m","pytest","-q","-p","no:cacheprovider"]
FROM base AS service
USER hudoor
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=45s --retries=3 CMD python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health',timeout=4)"
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000","--workers","1","--no-proxy-headers"]
