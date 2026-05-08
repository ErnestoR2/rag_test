FROM python:3.12-slim

# System build dependencies for sentence-transformers and chromadb
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies first (layer-cached until requirements change)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Pre-download the embedding model into the image so the container starts
# without needing outbound internet access at runtime.
RUN python -c "\
from sentence_transformers import SentenceTransformer; \
SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2'); \
print('Embedding model cached.')"

# Copy application source
COPY *.py ./

# vector_store and data are mounted as volumes; these directories exist
# in the image only as mount points.
RUN mkdir -p /app/data /app/vector_store

EXPOSE 8000

# Run the API server. Workers=1 keeps ChromaDB file-locking simple.
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
