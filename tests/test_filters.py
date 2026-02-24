"""Tests for where clause filter functionality."""

from unittest.mock import MagicMock, patch

import pytest
from weaviate.classes.query import Filter

from src.config import WeaviateConfig
from src.tools import build_filter, register_tools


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
# build_filter unit tests
# ---------------------------------------------------------------------------


class TestBuildFilterSingleOperators:
    """Test build_filter with single property operators."""

    def test_equal(self):
        result = build_filter({"property": "name", "operator": "Equal", "value": "John"})
        expected = Filter.by_property("name").equal("John")
        assert type(result) == type(expected)

    def test_not_equal(self):
        result = build_filter({"property": "status", "operator": "NotEqual", "value": "inactive"})
        expected = Filter.by_property("status").not_equal("inactive")
        assert type(result) == type(expected)

    def test_greater_than(self):
        result = build_filter({"property": "age", "operator": "GreaterThan", "value": 18})
        expected = Filter.by_property("age").greater_than(18)
        assert type(result) == type(expected)

    def test_greater_than_equal(self):
        result = build_filter({"property": "price", "operator": "GreaterThanEqual", "value": 9.99})
        expected = Filter.by_property("price").greater_or_equal(9.99)
        assert type(result) == type(expected)

    def test_less_than(self):
        result = build_filter({"property": "count", "operator": "LessThan", "value": 100})
        expected = Filter.by_property("count").less_than(100)
        assert type(result) == type(expected)

    def test_less_than_equal(self):
        result = build_filter({"property": "score", "operator": "LessThanEqual", "value": 50.0})
        expected = Filter.by_property("score").less_or_equal(50.0)
        assert type(result) == type(expected)

    def test_like(self):
        result = build_filter({"property": "title", "operator": "Like", "value": "test*"})
        expected = Filter.by_property("title").like("test*")
        assert type(result) == type(expected)

    def test_contains_any(self):
        result = build_filter(
            {"property": "tags", "operator": "ContainsAny", "value": ["python", "java"]}
        )
        expected = Filter.by_property("tags").contains_any(["python", "java"])
        assert type(result) == type(expected)

    def test_contains_all(self):
        result = build_filter(
            {"property": "tags", "operator": "ContainsAll", "value": ["a", "b"]}
        )
        expected = Filter.by_property("tags").contains_all(["a", "b"])
        assert type(result) == type(expected)

    def test_is_none(self):
        result = build_filter({"property": "description", "operator": "IsNone", "value": True})
        expected = Filter.by_property("description").is_none(True)
        assert type(result) == type(expected)

    def test_equal_with_boolean_value(self):
        result = build_filter({"property": "active", "operator": "Equal", "value": True})
        expected = Filter.by_property("active").equal(True)
        assert type(result) == type(expected)

    def test_equal_with_numeric_value(self):
        result = build_filter({"property": "count", "operator": "Equal", "value": 42})
        expected = Filter.by_property("count").equal(42)
        assert type(result) == type(expected)


class TestBuildFilterCompound:
    """Test build_filter with compound And/Or operators."""

    def test_and_two_filters(self):
        result = build_filter({
            "operator": "And",
            "operands": [
                {"property": "age", "operator": "GreaterThan", "value": 18},
                {"property": "status", "operator": "Equal", "value": "active"},
            ],
        })
        assert result is not None

    def test_or_two_filters(self):
        result = build_filter({
            "operator": "Or",
            "operands": [
                {"property": "category", "operator": "Equal", "value": "A"},
                {"property": "category", "operator": "Equal", "value": "B"},
            ],
        })
        assert result is not None

    def test_and_three_filters(self):
        result = build_filter({
            "operator": "And",
            "operands": [
                {"property": "age", "operator": "GreaterThan", "value": 18},
                {"property": "status", "operator": "Equal", "value": "active"},
                {"property": "score", "operator": "LessThan", "value": 100},
            ],
        })
        assert result is not None

    def test_nested_and_or(self):
        result = build_filter({
            "operator": "And",
            "operands": [
                {"property": "age", "operator": "GreaterThan", "value": 18},
                {
                    "operator": "Or",
                    "operands": [
                        {"property": "role", "operator": "Equal", "value": "admin"},
                        {"property": "role", "operator": "Equal", "value": "editor"},
                    ],
                },
            ],
        })
        assert result is not None

    def test_deeply_nested(self):
        result = build_filter({
            "operator": "Or",
            "operands": [
                {
                    "operator": "And",
                    "operands": [
                        {"property": "status", "operator": "Equal", "value": "active"},
                        {"property": "age", "operator": "GreaterThan", "value": 21},
                    ],
                },
                {
                    "operator": "And",
                    "operands": [
                        {"property": "status", "operator": "Equal", "value": "premium"},
                        {"property": "age", "operator": "GreaterThan", "value": 18},
                    ],
                },
            ],
        })
        assert result is not None


class TestBuildFilterValidation:
    """Test build_filter validation and error handling."""

    def test_missing_operator(self):
        with pytest.raises(ValueError, match="operator"):
            build_filter({"property": "name", "value": "John"})

    def test_unsupported_operator(self):
        with pytest.raises(ValueError, match="Unsupported operator"):
            build_filter({"property": "name", "operator": "Matches", "value": "test"})

    def test_missing_property(self):
        with pytest.raises(ValueError, match="property"):
            build_filter({"operator": "Equal", "value": "John"})

    def test_missing_value(self):
        with pytest.raises(ValueError, match="value"):
            build_filter({"property": "name", "operator": "Equal"})

    def test_and_missing_operands(self):
        with pytest.raises(ValueError, match="operands"):
            build_filter({"operator": "And"})

    def test_and_single_operand(self):
        with pytest.raises(ValueError, match="at least 2"):
            build_filter({
                "operator": "And",
                "operands": [
                    {"property": "name", "operator": "Equal", "value": "John"},
                ],
            })

    def test_or_missing_operands(self):
        with pytest.raises(ValueError, match="operands"):
            build_filter({"operator": "Or"})

    def test_or_single_operand(self):
        with pytest.raises(ValueError, match="at least 2"):
            build_filter({
                "operator": "Or",
                "operands": [
                    {"property": "name", "operator": "Equal", "value": "John"},
                ],
            })

    def test_and_empty_operands(self):
        with pytest.raises(ValueError, match="at least 2"):
            build_filter({"operator": "And", "operands": []})

    def test_or_non_list_operands(self):
        with pytest.raises(ValueError, match="operands"):
            build_filter({"operator": "Or", "operands": "not a list"})

    def test_empty_operator_string(self):
        with pytest.raises(ValueError, match="operator"):
            build_filter({"operator": "", "property": "name", "value": "test"})


# ---------------------------------------------------------------------------
# Tool integration tests: where_filter passed to query methods
# ---------------------------------------------------------------------------


class TestSemanticSearchWithFilter:
    """Test semantic_search tool with where_filter parameter."""

    @patch("src.tools.WeaviateClientManager")
    def test_semantic_search_with_equal_filter(self, mock_manager_class):
        mock_obj = MagicMock()
        mock_obj.uuid = "uuid-1"
        mock_obj.properties = {"title": "Article", "category": "tech"}
        mock_obj.metadata.score = 0.9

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
            where_filter={"property": "category", "operator": "Equal", "value": "tech"},
        )

        assert result["total"] == 1
        assert result["results"][0]["properties"]["category"] == "tech"
        # Verify filters kwarg was passed
        call_kwargs = mock_collection.query.near_text.call_args.kwargs
        assert call_kwargs["filters"] is not None

    @patch("src.tools.WeaviateClientManager")
    def test_semantic_search_without_filter(self, mock_manager_class):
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

        result = mock_mcp.tools["semantic_search"](
            query="test", collection_name="Articles"
        )

        call_kwargs = mock_collection.query.near_text.call_args.kwargs
        assert call_kwargs["filters"] is None

    @patch("src.tools.WeaviateClientManager")
    def test_semantic_search_invalid_filter_returns_error(self, mock_manager_class):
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
            where_filter={"operator": "BadOp", "property": "x", "value": 1},
        )

        assert "error" in result


class TestKeywordSearchWithFilter:
    """Test keyword_search tool with where_filter parameter."""

    @patch("src.tools.WeaviateClientManager")
    def test_keyword_search_with_filter(self, mock_manager_class):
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
            query="python",
            collection_name="Articles",
            where_filter={"property": "year", "operator": "GreaterThan", "value": 2020},
        )

        call_kwargs = mock_collection.query.bm25.call_args.kwargs
        assert call_kwargs["filters"] is not None

    @patch("src.tools.WeaviateClientManager")
    def test_keyword_search_without_filter(self, mock_manager_class):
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
        assert call_kwargs["filters"] is None


class TestHybridSearchWithFilter:
    """Test hybrid_search tool with where_filter parameter."""

    @patch("src.tools.WeaviateClientManager")
    def test_hybrid_search_with_filter(self, mock_manager_class):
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
            where_filter={"property": "status", "operator": "Equal", "value": "published"},
        )

        call_kwargs = mock_collection.query.hybrid.call_args.kwargs
        assert call_kwargs["filters"] is not None

    @patch("src.tools.WeaviateClientManager")
    def test_hybrid_search_without_filter(self, mock_manager_class):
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
        assert call_kwargs["filters"] is None


class TestSearchWithFilter:
    """Test the simplified search tool with where_filter parameter."""

    @patch("src.tools.WeaviateClientManager")
    def test_search_with_compound_and_filter(self, mock_manager_class):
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
            where_filter={
                "operator": "And",
                "operands": [
                    {"property": "status", "operator": "Equal", "value": "published"},
                    {"property": "year", "operator": "GreaterThan", "value": 2020},
                ],
            },
        )

        call_kwargs = mock_collection.query.hybrid.call_args.kwargs
        assert call_kwargs["filters"] is not None

    @patch("src.tools.WeaviateClientManager")
    def test_search_with_or_filter(self, mock_manager_class):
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
            where_filter={
                "operator": "Or",
                "operands": [
                    {"property": "category", "operator": "Equal", "value": "tech"},
                    {"property": "category", "operator": "Equal", "value": "science"},
                ],
            },
        )

        call_kwargs = mock_collection.query.hybrid.call_args.kwargs
        assert call_kwargs["filters"] is not None


class TestGetCollectionObjectsWithFilter:
    """Test get_collection_objects tool with where_filter parameter."""

    @patch("src.tools.WeaviateClientManager")
    def test_get_objects_with_filter(self, mock_manager_class):
        mock_obj = MagicMock()
        mock_obj.uuid = "obj-1"
        mock_obj.properties = {"title": "Object 1", "status": "active"}

        mock_response = MagicMock()
        mock_response.objects = [mock_obj]

        mock_collection = MagicMock()
        mock_collection.query.fetch_objects.return_value = mock_response

        mock_client = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        result = mock_mcp.tools["get_collection_objects"](
            collection_name="Articles",
            where_filter={"property": "status", "operator": "Equal", "value": "active"},
        )

        assert result["total"] == 1
        call_kwargs = mock_collection.query.fetch_objects.call_args.kwargs
        assert call_kwargs["filters"] is not None

    @patch("src.tools.WeaviateClientManager")
    def test_get_objects_without_filter(self, mock_manager_class):
        mock_response = MagicMock()
        mock_response.objects = []

        mock_collection = MagicMock()
        mock_collection.query.fetch_objects.return_value = mock_response

        mock_client = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_manager = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_manager_class.return_value = mock_manager

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        mock_mcp.tools["get_collection_objects"](collection_name="Articles")

        call_kwargs = mock_collection.query.fetch_objects.call_args.kwargs
        assert call_kwargs["filters"] is None

    @patch("src.tools.WeaviateClientManager")
    def test_get_objects_invalid_filter_returns_error(self, mock_manager_class):
        mock_manager = MagicMock()
        mock_manager_class.return_value = mock_manager

        mock_client = MagicMock()
        mock_manager.get_client.return_value = mock_client
        mock_collection = MagicMock()
        mock_client.collections.get.return_value = mock_collection

        mock_mcp = MockMCP()
        register_tools(mock_mcp, _make_config())

        result = mock_mcp.tools["get_collection_objects"](
            collection_name="Articles",
            where_filter={"operator": "Invalid"},
        )

        assert "error" in result


class TestFilterWithTenant:
    """Test filters work correctly with multi-tenant collections."""

    @patch("src.tools.WeaviateClientManager")
    def test_semantic_search_with_filter_and_tenant(self, mock_manager_class):
        mock_response = MagicMock()
        mock_response.objects = []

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
        )

        mock_manager.get_collection_with_tenant.assert_called_once_with(
            "Articles", "tenant1"
        )
        call_kwargs = mock_collection.query.near_text.call_args.kwargs
        assert call_kwargs["filters"] is not None
        assert result["tenant_id"] == "tenant1"
