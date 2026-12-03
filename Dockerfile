# Imagen del agente (interfaz Streamlit). Apta para Cloud Run: escucha en $PORT (por defecto 8080), sin estado en disco
# salvo runs/ (trazas y bandeja simulada), y sin secretos en la imagen: la clave llega por variable de entorno.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8080 \
    LLM_PROVIDER=simulado \
    RUNS_DIR=/tmp/runs

WORKDIR /app

# usuario sin privilegios
RUN useradd --create-home --uid 10001 agente

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY src/ src/
COPY ingesta/ ingesta/
COPY data/ data/
COPY ui/app.py ui/vista.py ui/controles.py ui/
COPY ui/assets/ ui/assets/
COPY ui/componentes/ ui/componentes/
COPY .streamlit/ .streamlit/

# La imagen se niega a construirse si los datos no coinciden con su manifiesto.
RUN PYTHONPATH=src python -c "from agente.conocimiento.corpus import Corpus; Corpus('data/procesado'); print('corpus verificado')"

USER agente
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8080\")}/_stcore/health', timeout=4)"
CMD ["sh", "-c", "streamlit run ui/app.py --server.address 0.0.0.0 --server.port ${PORT} --server.headless true --browser.gatherUsageStats false"]
