# Self-hosted form model (Exercise-Correction, converted to ONNX) for Lambda **x86_64**.
# Not arm64: ONNX Runtime aborts at import inside Lambda's arm64 sandbox ("Attempt to use
# DefaultLogger but none has been registered" — its cpuinfo probe of /sys/devices/system/cpu
# fails before logging is set up; reproduced with 1.19.2 and 1.23.2). See docs/runbook.md.
# Tiny image: onnxruntime + numpy only. Models are part of the image (no network at runtime).
FROM public.ecr.aws/lambda/python:3.12

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY models/ ${LAMBDA_TASK_ROOT}/models/
COPY analysis.py handler.py ${LAMBDA_TASK_ROOT}/
CMD ["handler.handler"]
