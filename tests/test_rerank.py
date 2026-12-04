"""Tests for reranking functionality."""

from unittest.mock import MagicMock, patch

import pytest

from src.config import WeaviateConfig
from src.tools import build_rerank, register_tools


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
# build_rerank unit tests
# ---------------------------------------------------------------------------


class TestBuildRerank:
    """Test build_rerank helper function."""

    def test_basic_rerank(self):
        result = build_rerank({"property": "content"})
        assert result.prop == "content"
        assert result.query is None

    def test_rerank_with_query(self):
        result = build_rerank({"property": "content", "query": "custom query"})
        assert result.prop == "content"
        assert result.query == "custom query"

    def test_missing_property_raises(self):
        with pytest.raises(ValueError, match="property"):
            build_rerank({})

    def test_empty_property_raises(self):
        with pytest.raises(ValueError, match="property"):
            build_rerank({"property": ""})


# ---------------------------------------------------------------------------
# Tool integration tests: rerank passed to query methods
# ---------------------------------------------------------------------------


class TestSemanticSearchWithRerank:
    """Test semantic_search tool with rerank parameter."""

    @patch("src.tools.WeaviateClientManager")
    def test_semantic_search_with_rerank(self, mock_manager_class):
        mock_obj = MagicMock()
        mock_obj.uuid = "uuid-1"
        mock_obj.properties = {"title": "Article", "content": "Some content"}
        mock_obj.metadata.distance = 0.15
        mock_obj.metadata.rerank_score = 0.92

        mock_response = MagicMock()
        mock_response.objects = [mock_obj]

        mock_collection = MagicMock()
        mock_collection.query.near_text.return_value = mock_response

        mock_client = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        result = mock_mcp.tools["semantic_search"](
            query="technology",
            collection_name="Articles",
            rerank={"property": "content"},
        )

        assert result["total"] == 1
        assert result["results"][0]["distance"] == 0.15
        assert result["results"][0]["rerank_score"] == 0.92
        # Verify rerank kwarg was passed
        call_kwargs = mock_collection.query.near_text.call_args.kwargs
        assert call_kwargs["rerank"] is not None
        assert call_kwargs["rerank"].prop == "content"

    @patch("src.tools.WeaviateClientManager")
    def test_semantic_search_with_rerank_custom_query(self, mock_manager_class):
        mock_obj = MagicMock()
        mock_obj.uuid = "uuid-1"
        mock_obj.properties = {"title": "Article"}
        mock_obj.metadata.distance = 0.2
        mock_obj.metadata.rerank_score = 0.88

        mock_response = MagicMock()
        mock_response.objects = [mock_obj]

        mock_collection = MagicMock()
        mock_collection.query.near_text.return_value = mock_response

        mock_client = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        result = mock_mcp.tools["semantic_search"](
            query="technology",
            collection_name="Articles",
            rerank={"property": "content", "query": "deep learning"},
        )

        assert result["results"][0]["rerank_score"] == 0.88
        call_kwargs = mock_collection.query.near_text.call_args.kwargs
        assert call_kwargs["rerank"].prop == "content"
        assert call_kwargs["rerank"].query == "deep learning"

    @patch("src.tools.WeaviateClientManager")
    def test_semantic_search_without_rerank(self, mock_manager_class):
        mock_response = MagicMock()
        mock_response.objects = []

        mock_collection = MagicMock()
        mock_collection.query.near_text.return_value = mock_response

        mock_client = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        mock_mcp.tools["semantic_search"](
            query="test", collection_name="Articles"
        )

        call_kwargs = mock_collection.query.near_text.call_args.kwargs
        assert call_kwargs["rerank"] is None

    @patch("src.tools.WeaviateClientManager")
    def test_semantic_search_invalid_rerank_returns_error(self, mock_manager_class):
        mock_manager = MagicMock()
        mock_manager_class.return_value = mock_manager

        mock_client = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_collection = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        result = mock_mcp.tools["semantic_search"](
            query="test",
            collection_name="Articles",
            rerank={"query": "no property field"},
        )

        assert "error" in result


class TestKeywordSearchWithRerank:
    """Test keyword_search tool with rerank parameter."""

    @patch("src.tools.WeaviateClientManager")
    def test_keyword_search_with_rerank(self, mock_manager_class):
        mock_obj = MagicMock()
        mock_obj.uuid = "uuid-1"
        mock_obj.properties = {"title": "Article"}
        mock_obj.metadata.score = 15.5
        mock_obj.metadata.rerank_score = 0.95

        mock_response = MagicMock()
        mock_response.objects = [mock_obj]

        mock_collection = MagicMock()
        mock_collection.query.bm25.return_value = mock_response

        mock_client = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        result = mock_mcp.tools["keyword_search"](
            query="python",
            collection_name="Articles",
            rerank={"property": "content"},
        )

        assert result["total"] == 1
        assert result["results"][0]["score"] == 15.5
        assert result["results"][0]["rerank_score"] == 0.95
        call_kwargs = mock_collection.query.bm25.call_args.kwargs
        assert call_kwargs["rerank"] is not None

    @patch("src.tools.WeaviateClientManager")
    def test_keyword_search_without_rerank(self, mock_manager_class):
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
            query="python", collection_name="Articles"
        )

        call_kwargs = mock_collection.query.bm25.call_args.kwargs
        assert call_kwargs["rerank"] is None


class TestHybridSearchWithRerank:
    """Test hybrid_search tool with rerank parameter."""

    @patch("src.tools.WeaviateClientManager")
    def test_hybrid_search_with_rerank(self, mock_manager_class):
        mock_obj = MagicMock()
        mock_obj.uuid = "uuid-1"
        mock_obj.properties = {"title": "Article"}
        mock_obj.metadata.score = 0.75
        mock_obj.metadata.rerank_score = 0.91

        mock_response = MagicMock()
        mock_response.objects = [mock_obj]

        mock_collection = MagicMock()
        mock_collection.query.hybrid.return_value = mock_response

        mock_client = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        result = mock_mcp.tools["hybrid_search"](
            query="test",
            collection_name="Articles",
            rerank={"property": "content", "query": "specific topic"},
        )

        assert result["total"] == 1
        assert result["results"][0]["score"] == 0.75
        assert result["results"][0]["rerank_score"] == 0.91
        call_kwargs = mock_collection.query.hybrid.call_args.kwargs
        assert call_kwargs["rerank"] is not None
        assert call_kwargs["rerank"].prop == "content"
        assert call_kwargs["rerank"].query == "specific topic"

    @patch("src.tools.WeaviateClientManager")
    def test_hybrid_search_without_rerank(self, mock_manager_class):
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
        assert call_kwargs["rerank"] is None


class TestSearchWithRerank:
    """Test the simplified search tool with rerank parameter."""

    @patch("src.tools.WeaviateClientManager")
    def test_search_with_rerank(self, mock_manager_class):
        mock_obj = MagicMock()
        mock_obj.uuid = "uuid-1"
        mock_obj.properties = {"title": "Article"}
        mock_obj.metadata.score = 0.5
        mock_obj.metadata.rerank_score = 0.87

        mock_response = MagicMock()
        mock_response.objects = [mock_obj]

        mock_collection = MagicMock()
        mock_collection.query.hybrid.return_value = mock_response

        mock_client = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        result = mock_mcp.tools["search"](
            query="test",
            collection_name="Articles",
            rerank={"property": "content"},
        )

        assert result["results"][0]["rerank_score"] == 0.87
        call_kwargs = mock_collection.query.hybrid.call_args.kwargs
        assert call_kwargs["rerank"] is not None


class TestRerankWithFilterAndTenant:
    """Test rerank combined with filter and tenant."""

    @patch("src.tools.WeaviateClientManager")
    def test_semantic_search_rerank_with_filter_and_tenant(self, mock_manager_class):
        mock_obj = MagicMock()
        mock_obj.uuid = "uuid-1"
        mock_obj.properties = {"title": "Article", "status": "active"}
        mock_obj.metadata.distance = 0.1
        mock_obj.metadata.rerank_score = 0.99

        mock_response = MagicMock()
        mock_response.objects = [mock_obj]

        mock_collection = MagicMock()
        mock_collection.query.near_text.return_value = mock_response

        mock_manager = MagicMock()
        mock_manager.get_collection_with_tenant.return_value = mock_collection
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        result = mock_mcp.tools["semantic_search"](
            query="test",
            collection_name="Articles",
            tenant_id="tenant1",
            where_filter={"property": "status", "operator": "Equal", "value": "active"},
            rerank={"property": "title"},
        )

        mock_manager.get_collection_with_tenant.assert_called_once_with(
            "Articles", "tenant1"
        )
        call_kwargs = mock_collection.query.near_text.call_args.kwargs
        assert call_kwargs["filters"] is not None
        assert call_kwargs["rerank"] is not None
        assert result["tenant_id"] == "tenant1"
        assert result["results"][0]["rerank_score"] == 0.99


class TestRerankScoreAbsent:
    """Test that rerank_score is omitted when not present in metadata."""

    @patch("src.tools.WeaviateClientManager")
    def test_no_rerank_score_in_result_when_not_reranked(self, mock_manager_class):
        mock_obj = MagicMock()
        mock_obj.uuid = "uuid-1"
        mock_obj.properties = {"title": "Article"}
        mock_obj.metadata.distance = 0.2
        mock_obj.metadata.rerank_score = None

        mock_response = MagicMock()
        mock_response.objects = [mock_obj]

        mock_collection = MagicMock()
        mock_collection.query.near_text.return_value = mock_response

        mock_client = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        result = mock_mcp.tools["semantic_search"](
            query="test", collection_name="Articles"
        )

        assert "rerank_score" not in result["results"][0]
