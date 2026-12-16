FROM python:3.11-slim@sha256:064f01707f2fc8b06bae86bb43875266c6e41bac7994e77ec5dc623c4a4d0545

RUN pip install --no-cache-dir numpy==2.1.3 scipy==1.14.1 \
    && useradd --create-home agent

WORKDIR /app
COPY data/ /app/data/
RUN chown -R agent:agent /app
