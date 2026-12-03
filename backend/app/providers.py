from .config import Settings
from .ingestion.embed import AzureEmbedder, Embedder, FixtureEmbedder


def build_embedder(settings: Settings) -> Embedder:
    if settings.provider == "azure":
        return AzureEmbedder(
            settings.azure_endpoint,
            settings.azure_embedding_deployment,
            settings.azure_api_version,
            settings.azure_api_key,
            max_retries=settings.embedding_max_retries,
        )
    return FixtureEmbedder()
