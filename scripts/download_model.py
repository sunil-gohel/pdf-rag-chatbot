"""Download the embedding model into EMBEDDING_CACHE_DIR.

Render runs this in the build step, so the first visitor doesn't wait for it.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import load_settings  # noqa: E402
from app.embeddings import FastEmbedder  # noqa: E402

if __name__ == "__main__":
    settings = load_settings()
    embedder = FastEmbedder(settings.embedding_model, settings.embedding_cache_dir)
    print(f"Model ready: {settings.embedding_model} (dim={embedder.dim}) in {settings.embedding_cache_dir}")
