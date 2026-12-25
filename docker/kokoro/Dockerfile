# Kokoro 朗读 sidecar（compose.yml 里的 kokoro 服务，profile kokoro）。为什么单独一个容器见 docs/adr/0003-kokoro-sidecar.md。
# kokoro 0.9.4 要求 Python < 3.13；PyTorch 用 CPU 版（x86 上 PyPI 默认的带 CUDA，大好几 GB）。
FROM python:3.12-slim-trixie
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
# misaki[en] 经 spaCy 拉进的 spacy-curated-transformers 和新版 PyTorch 不兼容（import 时报错），kokoro 用不到，装完卸掉。
# spaCy 小模型提前装好：不装的话 misaki 第一次用时会去联网下载。
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir 'kokoro==0.9.4' 'fastapi>=0.115' 'uvicorn>=0.30' \
 && pip install --no-cache-dir https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl \
 && (pip uninstall -y spacy-curated-transformers || true)
# 模型和 28 个英语音色在构建时下载（约 330MB），运行时不联网；升级模型要重新构建镜像
ENV HF_HOME=/models LANG=C.UTF-8 LC_ALL=C.UTF-8
COPY core.py download.py ./
RUN python download.py && chmod -R a+rX /models
ENV HF_HUB_OFFLINE=1 KOKORO_THREADS=2
COPY server.py smoke.py ./
RUN useradd -u 1000 -m app
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/health')"
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
