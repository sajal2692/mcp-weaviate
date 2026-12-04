"""Tests for enriched get_schema with module configuration."""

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


class TestGetSchemaModuleConfig:
    """Test get_schema returns vectorizer/reranker/generative config."""

    @patch("src.tools.WeaviateClientManager")
    def test_schema_includes_vectorizer(self, mock_manager_class):
        mock_config = MagicMock()
        mock_config.properties = []
        mock_config.vectorizer_config = MagicMock()
        mock_config.vectorizer_config.vectorizer = "text2vec-openai"
        mock_config.vectorizer_config.model = {"model": "ada-002"}
        mock_config.vectorizer = "text2vec-openai"
        mock_config.reranker_config = None
        mock_config.generative_config = None

        mock_collection = MagicMock()
        mock_collection.config.get.return_value = mock_config

        mock_client = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager.is_multi_tenancy_enabled.return_value = False
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        result = mock_mcp.tools["get_schema"](collection_name="Articles")

        assert result["vectorizer"] == "text2vec-openai"
        assert result["vectorizer_config"] == {"model": "ada-002"}
        assert "reranker" not in result
        assert "generative" not in result

    @patch("src.tools.WeaviateClientManager")
    def test_schema_includes_reranker(self, mock_manager_class):
        mock_config = MagicMock()
        mock_config.properties = []
        mock_config.vectorizer_config = None
        mock_config.vectorizer = None
        mock_config.reranker_config = MagicMock()
        mock_config.reranker_config.reranker = "reranker-cohere"
        mock_config.reranker_config.model = {"model": "rerank-english-v2.0"}
        mock_config.generative_config = None

        mock_collection = MagicMock()
        mock_collection.config.get.return_value = mock_config

        mock_client = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager.is_multi_tenancy_enabled.return_value = False
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        result = mock_mcp.tools["get_schema"](collection_name="Articles")

        assert result["reranker"] == "reranker-cohere"
        assert result["reranker_config"] == {"model": "rerank-english-v2.0"}

    @patch("src.tools.WeaviateClientManager")
    def test_schema_includes_generative(self, mock_manager_class):
        mock_config = MagicMock()
        mock_config.properties = []
        mock_config.vectorizer_config = None
        mock_config.vectorizer = None
        mock_config.reranker_config = None
        mock_config.generative_config = MagicMock()
        mock_config.generative_config.generative = "generative-openai"
        mock_config.generative_config.model = {"model": "gpt-4", "temperature": 0.7}

        mock_collection = MagicMock()
        mock_collection.config.get.return_value = mock_config

        mock_client = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager.is_multi_tenancy_enabled.return_value = False
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        result = mock_mcp.tools["get_schema"](collection_name="Articles")

        assert result["generative"] == "generative-openai"
        assert result["generative_config"]["model"] == "gpt-4"

    @patch("src.tools.WeaviateClientManager")
    def test_schema_includes_all_modules(self, mock_manager_class):
        mock_config = MagicMock()
        mock_config.properties = []
        mock_config.vectorizer_config = MagicMock()
        mock_config.vectorizer_config.vectorizer = "text2vec-cohere"
        mock_config.vectorizer_config.model = {"model": "embed-english-v3.0"}
        mock_config.vectorizer = "text2vec-cohere"
        mock_config.reranker_config = MagicMock()
        mock_config.reranker_config.reranker = "reranker-cohere"
        mock_config.reranker_config.model = {"model": "rerank-english-v2.0"}
        mock_config.generative_config = MagicMock()
        mock_config.generative_config.generative = "generative-cohere"
        mock_config.generative_config.model = {"model": "command-r-plus"}

        mock_collection = MagicMock()
        mock_collection.config.get.return_value = mock_config

        mock_client = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager.is_multi_tenancy_enabled.return_value = False
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        result = mock_mcp.tools["get_schema"](collection_name="Articles")

        assert result["vectorizer"] == "text2vec-cohere"
        assert result["reranker"] == "reranker-cohere"
        assert result["generative"] == "generative-cohere"

    @patch("src.tools.WeaviateClientManager")
    def test_schema_no_modules_configured(self, mock_manager_class):
        mock_config = MagicMock()
        mock_config.properties = []
        mock_config.vectorizer_config = None
        mock_config.vectorizer = None
        mock_config.reranker_config = None
        mock_config.generative_config = None

        mock_collection = MagicMock()
        mock_collection.config.get.return_value = mock_config

        mock_client = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager.is_multi_tenancy_enabled.return_value = False
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        result = mock_mcp.tools["get_schema"](collection_name="Articles")

        assert "vectorizer" not in result
        assert "reranker" not in result
        assert "generative" not in result
