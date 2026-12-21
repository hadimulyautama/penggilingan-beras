FROM mcr.microsoft.com/playwright/python:v1.62.0-noble@sha256:51d31fdfacb0cff99a1a724152e34ae408d2bd4e7da310ff157450f49261cc59
COPY browser-requirements.txt /tmp/browser-requirements.txt
RUN python -m pip install --disable-pip-version-check --no-cache-dir --index-url https://pypi.org/simple --require-hashes -r /tmp/browser-requirements.txt && python -c "import importlib.metadata; assert importlib.metadata.version('playwright')=='1.62.0'"
USER pwuser
