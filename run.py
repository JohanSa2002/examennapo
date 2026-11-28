"""Arranca el sitio: ``python run.py``  (HOST y PORT se pueden cambiar en .env)."""
import logging
import os

from chiriqui import create_app

app = create_app()

if __name__ == "__main__":
    from waitress import serve

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    # 127.0.0.1 solo este equipo; use HOST=0.0.0.0 para publicarlo en la red LAN.
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "5000"))
    app.extensions["replication"].ensure_worker()
    logging.getLogger(__name__).info("Chiriquí, S.A. disponible en http://%s:%s", host, port)
    serve(app, host=host, port=port, threads=8)
