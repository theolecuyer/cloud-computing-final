# Self-hosted STT for Lambda (arm64 / Graviton). Models are downloaded at BUILD time and
# baked into the image so cold starts never hit the network.
FROM public.ecr.aws/lambda/python:3.12-arm64

ENV MODELS_DIR=/opt/models \
    HF_HOME=/opt/models/hf \
    HF_HUB_OFFLINE=0 \
    OMP_NUM_THREADS=2

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# faster-whisper (CTranslate2 int8) tiny.en (production) + base.en (benchmark comparison).
# Moonshine-tiny was evaluated and rejected: fast but no prompt biasing → 2/6 gym phrases correct.
RUN python -c "\
from huggingface_hub import snapshot_download; \
snapshot_download('Systran/faster-whisper-tiny.en', local_dir='/opt/models/faster-whisper-tiny.en'); \
snapshot_download('Systran/faster-whisper-base.en', local_dir='/opt/models/faster-whisper-base.en')"

# Runtime is offline: everything needed is in the image.
ENV HF_HUB_OFFLINE=1

COPY handler.py ${LAMBDA_TASK_ROOT}/
CMD ["handler.handler"]
