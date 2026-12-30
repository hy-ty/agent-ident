# Linux amd64 manifest. The native clients require glibc.
FROM python:3.12-slim-trixie@sha256:c0f2c86bffc717a7b42cb53ff6022ff5f51f25f355ef496fca4b06b316e78fcd
WORKDIR /probe
COPY packages.py client_config.py requirements.lock ./
COPY clients/ clients/
ARG CLIENT
RUN --network=none --mount=type=bind,from=packages,target=/packages \
    python packages.py install "$CLIENT" /packages && printf '%s' "$CLIENT" > selected
COPY baselines/ baselines/
COPY probe.py protocol.py .
ENV PYTHONPATH=/sdk PYTHONDONTWRITEBYTECODE=1
USER 10001:10001
ENTRYPOINT ["python", "/probe/probe.py"]
