FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    libreoffice-writer poppler-utils fonts-wqy-zenhei fonts-liberation \
    && rm -rf /var/lib/apt/lists/*
ENV PYTHONDONTWRITEBYTECODE=1
COPY render.py /render.py
USER 65534:65534
CMD ["python", "/render.py"]
