FROM python:3.13-slim-bookworm@sha256:259123e71b6488a8f4e3fef8bbb35882348f8edbe7e824cdb70740c284a95183
ENV UV_PYTHON_INSTALL_DIR=/opt/python UV_LINK_MODE=copy
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/* \
    && python -m pip install --no-cache-dir uv==0.13.9 \
    && uv python install 3.8.20 3.14.10 \
    && uv venv --python 3.8.20 /opt/minimum && uv venv --python 3.14.10 /opt/current
COPY minimum.txt current.txt /opt/
RUN uv pip install --only-binary :all: --no-deps --python /opt/minimum/bin/python -r /opt/minimum.txt \
    && uv pip install --only-binary :all: --no-deps --python /opt/current/bin/python -r /opt/current.txt \
    && uv cache clean && mkdir /work /home/candidate \
    && chown -R 10001:10001 /work /home/candidate /opt/minimum /opt/current
COPY check.py /opt/check.py
RUN chmod 0444 /opt/check.py
USER 10001:10001
WORKDIR /work
ENV HOME=/home/candidate PATH=/opt/current/bin:$PATH PIP_NO_INDEX=1 PIP_DISABLE_PIP_VERSION_CHECK=1 UV_OFFLINE=1
CMD ["python", "-I", "/opt/check.py"]
