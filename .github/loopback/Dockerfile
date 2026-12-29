# Use glibc for the vendor binaries and the Ubuntu-built Rust example.
FROM python:3.12-trixie
WORKDIR /probe
COPY install.py .
ARG CLIENT
RUN python install.py "$CLIENT"
COPY probe.py .
ENV PYTHONPATH=/sdk PYTHONDONTWRITEBYTECODE=1
USER 10001:10001
ENTRYPOINT ["python", "/probe/probe.py"]
