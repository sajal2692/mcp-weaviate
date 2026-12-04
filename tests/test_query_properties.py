"""Tests for query_properties support in search tools."""

from unittest.mock import MagicMock, patch

from src.config import WeaviateConfig
from src.tools import register_tools


class MockMCP:
    """Mock FastMCP server for testing tool registration."""

    def __init__(self):
        self.tools = {}

    def tool(self, func):
        """Mock tool decorator that stores the function."""
        self.tools[func.__name__] = func
        return func


def _make_config():
    return WeaviateConfig(
        connection_type="local", host="localhost", port=8080, grpc_port=50051
    )


# ---------------------------------------------------------------------------
# keyword_search with query_properties
# ---------------------------------------------------------------------------


class TestKeywordSearchQueryProperties:
    """Test keyword_search tool with query_properties parameter."""

    @patch("src.tools.WeaviateClientManager")
    def test_keyword_search_with_single_property(self, mock_manager_class):
        mock_response = MagicMock()
        mock_response.objects = []

        mock_collection = MagicMock()
        mock_collection.query.bm25.return_value = mock_response

        mock_client = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        mock_mcp.tools["keyword_search"](
            query="Strelkov arrest",
            collection_name="SubstackComments",
            query_properties=["body"],
        )

        call_kwargs = mock_collection.query.bm25.call_args.kwargs
        assert call_kwargs["query_properties"] == ["body"]

    @patch("src.tools.WeaviateClientManager")
    def test_keyword_search_with_boosted_properties(self, mock_manager_class):
        mock_response = MagicMock()
        mock_response.objects = []

        mock_collection = MagicMock()
        mock_collection.query.bm25.return_value = mock_response

        mock_client = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        mock_mcp.tools["keyword_search"](
            query="machine learning",
            collection_name="Articles",
            query_properties=["body^10", "postTitle"],
        )

        call_kwargs = mock_collection.query.bm25.call_args.kwargs
        assert call_kwargs["query_properties"] == ["body^10", "postTitle"]

    @patch("src.tools.WeaviateClientManager")
    def test_keyword_search_without_query_properties(self, mock_manager_class):
        mock_response = MagicMock()
        mock_response.objects = []

        mock_collection = MagicMock()
        mock_collection.query.bm25.return_value = mock_response

        mock_client = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        mock_mcp.tools["keyword_search"](
            query="test", collection_name="Articles"
        )

        call_kwargs = mock_collection.query.bm25.call_args.kwargs
        assert call_kwargs["query_properties"] is None


# ---------------------------------------------------------------------------
# hybrid_search with query_properties
# ---------------------------------------------------------------------------


class TestHybridSearchQueryProperties:
    """Test hybrid_search tool with query_properties parameter."""

    @patch("src.tools.WeaviateClientManager")
    def test_hybrid_search_with_query_properties(self, mock_manager_class):
        mock_response = MagicMock()
        mock_response.objects = []

        mock_collection = MagicMock()
        mock_collection.query.hybrid.return_value = mock_response

        mock_client = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        mock_mcp.tools["hybrid_search"](
            query="test",
            collection_name="Articles",
            query_properties=["body^5", "title"],
        )

        call_kwargs = mock_collection.query.hybrid.call_args.kwargs
        assert call_kwargs["query_properties"] == ["body^5", "title"]

    @patch("src.tools.WeaviateClientManager")
    def test_hybrid_search_without_query_properties(self, mock_manager_class):
        mock_response = MagicMock()
        mock_response.objects = []

        mock_collection = MagicMock()
        mock_collection.query.hybrid.return_value = mock_response

        mock_client = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        mock_mcp.tools["hybrid_search"](
            query="test", collection_name="Articles"
        )

        call_kwargs = mock_collection.query.hybrid.call_args.kwargs
        assert call_kwargs["query_properties"] is None


# ---------------------------------------------------------------------------
# search with query_properties
# ---------------------------------------------------------------------------


class TestSearchQueryProperties:
    """Test the simplified search tool with query_properties parameter."""

    @patch("src.tools.WeaviateClientManager")
    def test_search_with_query_properties(self, mock_manager_class):
        mock_response = MagicMock()
        mock_response.objects = []

        mock_collection = MagicMock()
        mock_collection.query.hybrid.return_value = mock_response

        mock_client = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        mock_mcp.tools["search"](
            query="test",
            collection_name="Articles",
            query_properties=["content"],
        )

        call_kwargs = mock_collection.query.hybrid.call_args.kwargs
        assert call_kwargs["query_properties"] == ["content"]
