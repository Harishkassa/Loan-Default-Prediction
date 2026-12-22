# The API and the email worker. compose.yaml starts both from this one image.
#
# The model is not inside: its cleaning part contains rows of the training data. compose.yaml
# mounts it, and gives the passwords as files, when the container starts.
FROM python:3.13-slim

# XGBoost needs this system library.
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# The packages come first, with an empty project, so a change in the code does not install them again.
# requirements.txt only fixes the versions; pyproject.toml says which packages are needed.
# The NVIDIA library comes with XGBoost but is only for graphics cards (about 400 MB).
COPY pyproject.toml requirements.txt README.md ./
RUN mkdir -p src/loan_default && touch src/loan_default/__init__.py \
    && pip install --no-cache-dir -c requirements.txt -e ".[api,database,queue]" \
    && pip uninstall -y nvidia-nccl-cu12

COPY src ./src

RUN useradd --no-create-home app
USER app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

EXPOSE 8000
CMD ["uvicorn", "--factory", "loan_default.api.main:create_app", "--host", "0.0.0.0", "--port", "8000"]
