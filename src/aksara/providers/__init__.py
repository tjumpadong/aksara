"""Concrete provider adapters behind shared Aksara interfaces."""

from aksara.providers.azure_search import (
    AzureSearchProvider,
    IndexIdentity,
    build_index_schema,
)

__all__ = ["AzureSearchProvider", "IndexIdentity", "build_index_schema"]
