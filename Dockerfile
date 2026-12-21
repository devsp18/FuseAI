FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY fuse ./fuse
COPY tests ./tests
COPY .streamlit ./.streamlit
RUN pip install -e ".[openai]" \
    && useradd --create-home fuse \
    && mkdir -p data && chown fuse data

USER fuse
# The dataset is deterministic, so build it into the image for an instant start.
RUN fuse build

EXPOSE 8501
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health')"

CMD ["streamlit", "run", "fuse/dashboard/app.py", "--server.address=0.0.0.0", "--server.port=8501"]
