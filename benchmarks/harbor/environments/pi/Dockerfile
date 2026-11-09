FROM protea-benchmark/opendde-base:20261108
COPY node /opt/node
COPY npm /opt/pi
ENV PATH="/opt/node/bin:/opt/pi/node_modules/.bin:/root/miniconda3/bin:${PATH}" OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=4 MKL_NUM_THREADS=4
RUN pi --version && node --version
WORKDIR /workspace
ENTRYPOINT []
CMD ["sleep", "infinity"]
