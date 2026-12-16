"""Concrete provider adapters kept behind shared interfaces."""

from aksara.providers.azure_search import (
    AzureSearchProvider,
    IndexIdentity,
    build_index_schema,
)

__all__ = ["AzureSearchProvider", "IndexIdentity", "build_index_schema"]
