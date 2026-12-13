# Servidor autoritativo do Zombie Dice (FRA-693): só biblioteca padrão do Python.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    ZD_HOST=0.0.0.0 \
    ZD_PORT=8000

WORKDIR /app
COPY jogo.py servidor.py ./

RUN useradd --system --no-create-home zumbi
USER zumbi

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s \
  CMD python -c "import urllib.request,os; urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ['ZD_PORT'], timeout=2)"

CMD ["python", "servidor.py"]
