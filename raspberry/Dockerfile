# Painel da bancada (so Python + pyserial). O codigo fica montado do host (ver docker-compose.yml).
FROM python:3.12-slim
RUN pip install --no-cache-dir pyserial
WORKDIR /app
ENV PYTHONUNBUFFERED=1
CMD ["python3", "-u", "painel.py"]
