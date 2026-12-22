import sys
from types import ModuleType

from app.pipeline import embedding_client


def test_encode_texts_uses_configured_sentence_transformer_model(monkeypatch):
    loaded = []

    class FakeSentenceTransformer:
        def __init__(self, model_name):
            loaded.append(model_name)

        def encode(self, texts, show_progress_bar=False, normalize_embeddings=True, batch_size=32):
            assert show_progress_bar is False
            assert normalize_embeddings is True
            assert batch_size == 16
            return [[1.0, 0.0] for _text in texts]

    sentence_transformers = ModuleType("sentence_transformers")
    sentence_transformers.SentenceTransformer = FakeSentenceTransformer
    monkeypatch.setitem(sys.modules, "sentence_transformers", sentence_transformers)
    old_model = embedding_client.config.embedding_model_name
    old_batch_size = embedding_client.config.embedding_batch_size
    try:
        object.__setattr__(embedding_client.config, "embedding_model_name", "Qwen/Qwen3-Embedding-0.6B")
        object.__setattr__(embedding_client.config, "embedding_batch_size", 16)
        embedding_client.clear_embedding_model_cache()

        vectors = embedding_client.encode_texts(["energy", "battery"], normalize=True)

        assert loaded == ["Qwen/Qwen3-Embedding-0.6B"]
        assert vectors.shape == (2, 2)
    finally:
        object.__setattr__(embedding_client.config, "embedding_model_name", old_model)
        object.__setattr__(embedding_client.config, "embedding_batch_size", old_batch_size)
        embedding_client.clear_embedding_model_cache()
