FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8080 BARN_DATA=/data
WORKDIR /app
COPY main.py /app/
COPY barn /app/barn
EXPOSE 8080
HEALTHCHECK --interval=60s --timeout=5s --start-period=20s CMD python -c "import urllib.request,os;urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT','8080'),timeout=4)" || exit 1
# Runs as root because the data volume is mounted owned by root. The app needs no other rights.
CMD ["python", "main.py"]
