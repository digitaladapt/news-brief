FROM python:3.13-slim

WORKDIR /app
COPY . .
RUN pip install --no-cache-dir flask feedparser requests waitress

ENV NEWS_BRIEF_HOST=0.0.0.0 NEWS_BRIEF_PORT=9130 NEWS_BRIEF_DATA=/data
EXPOSE 9130
CMD ["python", "-m", "newsbrief.cli", "serve"]
