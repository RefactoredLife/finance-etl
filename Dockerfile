FROM python:3.11-slim

COPY ./app/requirements.txt /tmp/requirements.txt

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    JAVA_TOOL_OPTIONS="-Djava.util.logging.config.file=/tmp/logging.properties"

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends default-jre-headless build-essential \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir -r /tmp/requirements.txt

COPY pyproject.toml setup.py README.md /app/
COPY app /app/app

RUN pip install --upgrade pip setuptools wheel 

EXPOSE 8000

CMD ["uvicorn", "app.portfolios_api:app", "--reload", "--host", "0.0.0.0", "--port", "8000"]
