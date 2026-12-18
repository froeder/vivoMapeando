FROM mcr.microsoft.com/playwright/python:v1.49.0-noble
WORKDIR /app
RUN pip install --no-cache-dir playwright==1.49.0
COPY mapear_jornadas.py app.py relatorio.py ./
ENV BASE_SAIDA=/app/saida PORTA=8000 PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["python", "/app/app.py"]
