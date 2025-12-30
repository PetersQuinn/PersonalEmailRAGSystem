from sentence_transformers import SentenceTransformer
import numpy as np

class Embedder:
    def __init__(self, model_name: str):
        self.model = SentenceTransformer(model_name)

    def embed_one(self, text: str) -> list[float]:
        emb = self.model.encode([text], normalize_embeddings=True, show_progress_bar=False)
        if isinstance(emb, np.ndarray):
            emb = emb.tolist()
        return emb[0]

    def embed_many(self, texts: list[str]) -> list[list[float]]:
        embs = self.model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        if isinstance(embs, np.ndarray):
            embs = embs.tolist()
        return embs
