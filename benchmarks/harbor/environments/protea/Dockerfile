FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=4 MKL_NUM_THREADS=4
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
COPY requirements.lock.txt /build/requirements.lock.txt
RUN python -m pip install --no-cache-dir --require-hashes -r /build/requirements.lock.txt
COPY wheels /build/wheels
RUN python -m pip install --no-cache-dir --no-deps /build/wheels/*.whl && python -m pip check
RUN python -c "import protea,memvid_sdk; from protea.client import ProteaClient"
WORKDIR /workspace
ENTRYPOINT ["python", "-m", "protea"]
