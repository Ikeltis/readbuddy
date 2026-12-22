# 常驻运行的网页服务镜像（compose.yml 用）：和开发镜像同样的 Python + spaCy 小模型 + ffmpeg，不装 chromium、pytest
FROM python:3.13-slim-trixie
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . \
 && pip install --no-cache-dir https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl \
 && useradd -u 1000 -m app && mkdir -p /data && chown app /data
ENV LANG=C.UTF-8 LC_ALL=C.UTF-8 READBUDDY_DATA=/data
USER app
VOLUME /data
EXPOSE 8781
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8781/api/health')"
CMD ["python", "-m", "readbuddy", "serve", "--host", "0.0.0.0", "--port", "8781"]
