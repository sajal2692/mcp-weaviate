"""Tests for get_server_info tool."""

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


class TestGetServerInfo:
    """Test get_server_info tool."""

    @patch("src.tools.WeaviateClientManager")
    def test_get_server_info_success(self, mock_manager_class):
        mock_node = MagicMock()
        mock_node.name = "node-1"
        mock_node.status = "HEALTHY"
        mock_node.version = "1.28.0"
        mock_node.stats = MagicMock()
        mock_node.stats.shard_count = 5
        mock_node.stats.object_count = 10000

        mock_client = MagicMock()
        mock_client.get_meta.return_value = {"version": "1.28.0"}
        mock_client.cluster.nodes.return_value = [mock_node]

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        result = mock_mcp.tools["get_server_info"]()

        assert result["version"] == "1.28.0"
        assert len(result["nodes"]) == 1
        assert result["nodes"][0]["name"] == "node-1"
        assert result["nodes"][0]["status"] == "HEALTHY"
        assert result["nodes"][0]["version"] == "1.28.0"
        assert result["nodes"][0]["shard_count"] == 5
        assert result["nodes"][0]["object_count"] == 10000

    @patch("src.tools.WeaviateClientManager")
    def test_get_server_info_multiple_nodes(self, mock_manager_class):
        mock_node1 = MagicMock()
        mock_node1.name = "node-1"
        mock_node1.status = "HEALTHY"
        mock_node1.version = "1.28.0"
        mock_node1.stats = MagicMock()
        mock_node1.stats.shard_count = 3
        mock_node1.stats.object_count = 5000

        mock_node2 = MagicMock()
        mock_node2.name = "node-2"
        mock_node2.status = "HEALTHY"
        mock_node2.version = "1.28.0"
        mock_node2.stats = MagicMock()
        mock_node2.stats.shard_count = 3
        mock_node2.stats.object_count = 5000

        mock_client = MagicMock()
        mock_client.get_meta.return_value = {"version": "1.28.0"}
        mock_client.cluster.nodes.return_value = [mock_node1, mock_node2]

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        result = mock_mcp.tools["get_server_info"]()

        assert len(result["nodes"]) == 2

    @patch("src.tools.WeaviateClientManager")
    def test_get_server_info_no_stats(self, mock_manager_class):
        """Test nodes without stats (e.g. minimal output mode)."""
        mock_node = MagicMock()
        mock_node.name = "node-1"
        mock_node.status = "HEALTHY"
        mock_node.version = "1.28.0"
        mock_node.stats = None

        mock_client = MagicMock()
        mock_client.get_meta.return_value = {"version": "1.28.0"}
        mock_client.cluster.nodes.return_value = [mock_node]

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        result = mock_mcp.tools["get_server_info"]()

        assert result["version"] == "1.28.0"
        assert result["nodes"][0]["name"] == "node-1"
        assert "shard_count" not in result["nodes"][0]
        assert "object_count" not in result["nodes"][0]

    @patch("src.tools.WeaviateClientManager")
    def test_get_server_info_cluster_error_graceful(self, mock_manager_class):
        """Test that cluster node error doesn't crash the whole tool."""
        mock_client = MagicMock()
        mock_client.get_meta.return_value = {"version": "1.28.0"}
        mock_client.cluster.nodes.side_effect = Exception("Cluster unavailable")

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        result = mock_mcp.tools["get_server_info"]()

        assert result["version"] == "1.28.0"
        assert result["nodes"] == []

    @patch("src.tools.WeaviateClientManager")
    def test_get_server_info_connection_error(self, mock_manager_class):
        mock_manager = MagicMock()
        mock_manager.get_client.side_effect = Exception("Connection refused")
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        result = mock_mcp.tools["get_server_info"]()

        assert "error" in result
        assert "Connection refused" in result["error"]
