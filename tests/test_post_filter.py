"""Tests for client-side post-filter validation of where_filter results."""

import logging
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from src.config import WeaviateConfig
from src.tools import (
    _apply_post_filter,
    _coerce_value_to_match,
    _matches_single_filter,
    matches_filter,
    register_tools,
)


class MockMCP:
    def __init__(self):
        self.tools = {}

    def tool(self, func):
        self.tools[func.__name__] = func
        return func


def _make_config():
    return WeaviateConfig(
        connection_type="local", host="localhost", port=8080, grpc_port=50051
    )


# ---------------------------------------------------------------------------
# _matches_single_filter unit tests
# ---------------------------------------------------------------------------


class TestMatchesSingleFilter:
    """Unit tests for the _matches_single_filter function."""

    def test_equal_match(self):
        props = {"videoId": "abc123"}
        assert _matches_single_filter(props, "videoId", "Equal", "abc123") is True

    def test_equal_no_match(self):
        props = {"videoId": "abc123"}
        assert _matches_single_filter(props, "videoId", "Equal", "xyz789") is False

    def test_equal_missing_property(self):
        props = {"title": "hello"}
        assert _matches_single_filter(props, "videoId", "Equal", "abc") is False

    def test_not_equal_match(self):
        props = {"status": "active"}
        assert _matches_single_filter(props, "status", "NotEqual", "inactive") is True

    def test_not_equal_no_match(self):
        props = {"status": "active"}
        assert _matches_single_filter(props, "status", "NotEqual", "active") is False

    def test_greater_than(self):
        props = {"age": 25}
        assert _matches_single_filter(props, "age", "GreaterThan", 18) is True
        assert _matches_single_filter(props, "age", "GreaterThan", 25) is False
        assert _matches_single_filter(props, "age", "GreaterThan", 30) is False

    def test_greater_than_equal(self):
        props = {"age": 25}
        assert _matches_single_filter(props, "age", "GreaterThanEqual", 25) is True
        assert _matches_single_filter(props, "age", "GreaterThanEqual", 26) is False

    def test_less_than(self):
        props = {"price": 9.99}
        assert _matches_single_filter(props, "price", "LessThan", 10.0) is True
        assert _matches_single_filter(props, "price", "LessThan", 9.99) is False

    def test_less_than_equal(self):
        props = {"price": 9.99}
        assert _matches_single_filter(props, "price", "LessThanEqual", 9.99) is True
        assert _matches_single_filter(props, "price", "LessThanEqual", 9.0) is False

    def test_like_contains(self):
        props = {"title": "Hello World"}
        assert _matches_single_filter(props, "title", "Like", "*World*") is True
        assert _matches_single_filter(props, "title", "Like", "*xyz*") is False

    def test_like_starts_with(self):
        props = {"title": "Hello World"}
        assert _matches_single_filter(props, "title", "Like", "Hello*") is True
        assert _matches_single_filter(props, "title", "Like", "World*") is False

    def test_like_ends_with(self):
        props = {"title": "Hello World"}
        assert _matches_single_filter(props, "title", "Like", "*World") is True
        assert _matches_single_filter(props, "title", "Like", "*Hello") is False

    def test_like_exact(self):
        props = {"title": "Hello"}
        assert _matches_single_filter(props, "title", "Like", "Hello") is True
        assert _matches_single_filter(props, "title", "Like", "hello") is True  # case insensitive

    def test_contains_any_list(self):
        props = {"tags": ["python", "rust", "go"]}
        assert _matches_single_filter(props, "tags", "ContainsAny", ["python", "java"]) is True
        assert _matches_single_filter(props, "tags", "ContainsAny", ["java", "c++"]) is False

    def test_contains_any_scalar(self):
        props = {"tag": "python"}
        assert _matches_single_filter(props, "tag", "ContainsAny", ["python", "java"]) is True
        assert _matches_single_filter(props, "tag", "ContainsAny", ["java"]) is False

    def test_contains_all_list(self):
        props = {"tags": ["python", "rust", "go"]}
        assert _matches_single_filter(props, "tags", "ContainsAll", ["python", "rust"]) is True
        assert _matches_single_filter(props, "tags", "ContainsAll", ["python", "java"]) is False

    def test_is_none_true(self):
        props = {"field": None}
        assert _matches_single_filter(props, "field", "IsNone", True) is True
        assert _matches_single_filter(props, "field", "IsNone", False) is False

    def test_is_none_false(self):
        props = {"field": "value"}
        assert _matches_single_filter(props, "field", "IsNone", True) is False
        assert _matches_single_filter(props, "field", "IsNone", False) is True

    def test_is_none_missing_property(self):
        props = {}
        assert _matches_single_filter(props, "field", "IsNone", True) is True

    def test_none_property_value_non_is_none(self):
        props = {"field": None}
        assert _matches_single_filter(props, "field", "Equal", "test") is False

    def test_unknown_operator_passes(self):
        """Unknown operators should not filter out results (conservative)."""
        props = {"field": "value"}
        assert _matches_single_filter(props, "field", "SomeNewOp", "x") is True


# ---------------------------------------------------------------------------
# _coerce_value_to_match and datetime comparison tests
# ---------------------------------------------------------------------------


class TestCoerceValueToMatch:
    """Tests for type coercion between filter values and property values."""

    def test_datetime_from_rfc3339_z(self):
        dt = datetime(2026, 3, 2, tzinfo=timezone.utc)
        result = _coerce_value_to_match(dt, "2026-03-02T00:00:00Z")
        assert isinstance(result, datetime)
        assert result == dt

    def test_datetime_from_rfc3339_offset(self):
        dt = datetime(2026, 3, 2, tzinfo=timezone.utc)
        result = _coerce_value_to_match(dt, "2026-03-02T00:00:00+00:00")
        assert isinstance(result, datetime)
        assert result == dt

    def test_non_datetime_actual_no_coercion(self):
        assert _coerce_value_to_match("hello", "world") == "world"
        assert _coerce_value_to_match(42, "42") == "42"

    def test_invalid_date_string_no_coercion(self):
        dt = datetime(2026, 3, 2, tzinfo=timezone.utc)
        result = _coerce_value_to_match(dt, "not-a-date")
        assert result == "not-a-date"

    def test_both_non_string_no_coercion(self):
        assert _coerce_value_to_match(42, 100) == 100


class TestDatetimeFiltering:
    """Tests that datetime properties work with all comparison operators."""

    def test_equal_datetime(self):
        dt = datetime(2026, 3, 2, tzinfo=timezone.utc)
        props = {"uploadDate": dt}
        assert _matches_single_filter(props, "uploadDate", "Equal", "2026-03-02T00:00:00Z") is True

    def test_equal_datetime_no_match(self):
        dt = datetime(2026, 3, 2, tzinfo=timezone.utc)
        props = {"uploadDate": dt}
        assert _matches_single_filter(props, "uploadDate", "Equal", "2026-03-03T00:00:00Z") is False

    def test_greater_than_datetime(self):
        dt = datetime(2026, 3, 15, tzinfo=timezone.utc)
        props = {"uploadDate": dt}
        assert _matches_single_filter(props, "uploadDate", "GreaterThan", "2026-03-01T00:00:00Z") is True
        assert _matches_single_filter(props, "uploadDate", "GreaterThan", "2026-03-15T00:00:00Z") is False
        assert _matches_single_filter(props, "uploadDate", "GreaterThan", "2026-04-01T00:00:00Z") is False

    def test_greater_than_equal_datetime(self):
        dt = datetime(2026, 3, 15, tzinfo=timezone.utc)
        props = {"uploadDate": dt}
        assert _matches_single_filter(props, "uploadDate", "GreaterThanEqual", "2026-03-15T00:00:00Z") is True
        assert _matches_single_filter(props, "uploadDate", "GreaterThanEqual", "2026-03-16T00:00:00Z") is False

    def test_less_than_datetime(self):
        dt = datetime(2026, 3, 2, tzinfo=timezone.utc)
        props = {"uploadDate": dt}
        assert _matches_single_filter(props, "uploadDate", "LessThan", "2026-04-01T00:00:00Z") is True
        assert _matches_single_filter(props, "uploadDate", "LessThan", "2026-03-02T00:00:00Z") is False

    def test_less_than_equal_datetime(self):
        dt = datetime(2026, 3, 2, tzinfo=timezone.utc)
        props = {"uploadDate": dt}
        assert _matches_single_filter(props, "uploadDate", "LessThanEqual", "2026-03-02T00:00:00Z") is True
        assert _matches_single_filter(props, "uploadDate", "LessThanEqual", "2026-03-01T00:00:00Z") is False

    def test_not_equal_datetime(self):
        dt = datetime(2026, 3, 2, tzinfo=timezone.utc)
        props = {"uploadDate": dt}
        assert _matches_single_filter(props, "uploadDate", "NotEqual", "2026-03-03T00:00:00Z") is True
        assert _matches_single_filter(props, "uploadDate", "NotEqual", "2026-03-02T00:00:00Z") is False

    def test_datetime_with_compound_filter(self):
        dt = datetime(2026, 3, 15, tzinfo=timezone.utc)
        props = {"uploadDate": dt, "videoId": "abc123"}
        f = {
            "operator": "And",
            "operands": [
                {"property": "videoId", "operator": "Equal", "value": "abc123"},
                {"property": "uploadDate", "operator": "GreaterThanEqual", "value": "2026-03-01T00:00:00Z"},
            ],
        }
        assert matches_filter(props, f) is True


# ---------------------------------------------------------------------------
# matches_filter compound tests
# ---------------------------------------------------------------------------


class TestMatchesFilter:
    """Tests for the matches_filter function with compound filters."""

    def test_simple_equal(self):
        props = {"videoId": "abc123"}
        f = {"property": "videoId", "operator": "Equal", "value": "abc123"}
        assert matches_filter(props, f) is True

    def test_simple_equal_no_match(self):
        props = {"videoId": "abc123"}
        f = {"property": "videoId", "operator": "Equal", "value": "xyz"}
        assert matches_filter(props, f) is False

    def test_and_both_match(self):
        props = {"age": 25, "status": "active"}
        f = {
            "operator": "And",
            "operands": [
                {"property": "age", "operator": "GreaterThan", "value": 18},
                {"property": "status", "operator": "Equal", "value": "active"},
            ],
        }
        assert matches_filter(props, f) is True

    def test_and_one_fails(self):
        props = {"age": 15, "status": "active"}
        f = {
            "operator": "And",
            "operands": [
                {"property": "age", "operator": "GreaterThan", "value": 18},
                {"property": "status", "operator": "Equal", "value": "active"},
            ],
        }
        assert matches_filter(props, f) is False

    def test_or_one_matches(self):
        props = {"category": "B"}
        f = {
            "operator": "Or",
            "operands": [
                {"property": "category", "operator": "Equal", "value": "A"},
                {"property": "category", "operator": "Equal", "value": "B"},
            ],
        }
        assert matches_filter(props, f) is True

    def test_or_none_match(self):
        props = {"category": "C"}
        f = {
            "operator": "Or",
            "operands": [
                {"property": "category", "operator": "Equal", "value": "A"},
                {"property": "category", "operator": "Equal", "value": "B"},
            ],
        }
        assert matches_filter(props, f) is False

    def test_nested_and_or(self):
        props = {"age": 25, "status": "active", "role": "admin"}
        f = {
            "operator": "And",
            "operands": [
                {"property": "age", "operator": "GreaterThan", "value": 18},
                {
                    "operator": "Or",
                    "operands": [
                        {"property": "role", "operator": "Equal", "value": "admin"},
                        {"property": "role", "operator": "Equal", "value": "moderator"},
                    ],
                },
            ],
        }
        assert matches_filter(props, f) is True


# ---------------------------------------------------------------------------
# _apply_post_filter tests
# ---------------------------------------------------------------------------


class TestApplyPostFilter:
    """Tests for the _apply_post_filter function."""

    def test_no_filter_returns_all(self):
        results = [{"properties": {"a": 1}}, {"properties": {"a": 2}}]
        assert _apply_post_filter(results, None, logging.getLogger()) == results

    def test_empty_results_returns_empty(self):
        f = {"property": "x", "operator": "Equal", "value": 1}
        assert _apply_post_filter([], f, logging.getLogger()) == []

    def test_all_match(self):
        results = [
            {"properties": {"videoId": "abc"}},
            {"properties": {"videoId": "abc"}},
        ]
        f = {"property": "videoId", "operator": "Equal", "value": "abc"}
        assert len(_apply_post_filter(results, f, logging.getLogger())) == 2

    def test_none_match_returns_empty(self):
        results = [
            {"properties": {"videoId": "xyz"}},
            {"properties": {"videoId": "uvw"}},
        ]
        f = {"property": "videoId", "operator": "Equal", "value": "abc"}
        assert _apply_post_filter(results, f, logging.getLogger()) == []

    def test_partial_match(self):
        results = [
            {"properties": {"videoId": "abc"}},
            {"properties": {"videoId": "xyz"}},
        ]
        f = {"property": "videoId", "operator": "Equal", "value": "abc"}
        filtered = _apply_post_filter(results, f, logging.getLogger())
        assert len(filtered) == 1
        assert filtered[0]["properties"]["videoId"] == "abc"

    def test_logs_warning_on_dropped_results(self, caplog):
        results = [
            {"properties": {"videoId": "wrong"}},
        ]
        f = {"property": "videoId", "operator": "Equal", "value": "right"}
        with caplog.at_level(logging.WARNING):
            _apply_post_filter(results, f, logging.getLogger("test"))
        assert "Post-filter validation removed 1/1 results" in caplog.text


# ---------------------------------------------------------------------------
# Integration: search tools with post-filter
# ---------------------------------------------------------------------------


class TestSearchToolsPostFilter:
    """Test that search tools apply post-filter validation."""

    def _make_mock_result(self, videoId: str):
        """Create a mock Weaviate result object."""
        obj = MagicMock()
        obj.uuid = "00000000-0000-0000-0000-000000000001"
        obj.properties = {"videoId": videoId, "body": "some text"}
        obj.metadata = MagicMock()
        obj.metadata.distance = 0.1
        obj.metadata.score = 0.9
        obj.metadata.rerank_score = None
        return obj

    @patch("src.tools.WeaviateClientManager")
    def test_semantic_search_filters_out_non_matching(self, mock_manager_class):
        """Simulate Weaviate ignoring filter: returns wrong videoId results."""
        wrong_result = self._make_mock_result("wrong_id")
        right_result = self._make_mock_result("target_id")

        mock_response = MagicMock()
        mock_response.objects = [wrong_result, right_result]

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
            query="test",
            collection_name="Videos",
            where_filter={"property": "videoId", "operator": "Equal", "value": "target_id"},
        )

        assert result["total"] == 1
        assert result["results"][0]["properties"]["videoId"] == "target_id"

    @patch("src.tools.WeaviateClientManager")
    def test_hybrid_search_filters_out_non_matching(self, mock_manager_class):
        """Simulate Weaviate ignoring filter in hybrid search."""
        wrong1 = self._make_mock_result("wrong1")
        wrong2 = self._make_mock_result("wrong2")

        mock_response = MagicMock()
        mock_response.objects = [wrong1, wrong2]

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
            collection_name="Videos",
            where_filter={"property": "videoId", "operator": "Equal", "value": "nonexistent"},
        )

        assert result["total"] == 0
        assert result["results"] == []

    @patch("src.tools.WeaviateClientManager")
    def test_search_filters_out_non_matching(self, mock_manager_class):
        """Test the simplified search tool also applies post-filter."""
        wrong = self._make_mock_result("wrong")

        mock_response = MagicMock()
        mock_response.objects = [wrong]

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
            collection_name="Videos",
            where_filter={"property": "videoId", "operator": "Equal", "value": "target"},
        )

        assert result["total"] == 0

    @patch("src.tools.WeaviateClientManager")
    def test_keyword_search_filters_out_non_matching(self, mock_manager_class):
        wrong = self._make_mock_result("wrong")

        mock_response = MagicMock()
        mock_response.objects = [wrong]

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
            query="test",
            collection_name="Videos",
            where_filter={"property": "videoId", "operator": "Equal", "value": "target"},
        )

        assert result["total"] == 0

    @patch("src.tools.WeaviateClientManager")
    def test_get_collection_objects_filters_out_non_matching(self, mock_manager_class):
        obj = MagicMock()
        obj.uuid = "00000000-0000-0000-0000-000000000001"
        obj.properties = {"videoId": "wrong", "body": "text"}

        mock_response = MagicMock()
        mock_response.objects = [obj]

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
            collection_name="Videos",
            where_filter={"property": "videoId", "operator": "Equal", "value": "target"},
        )

        assert result["total"] == 0

    @patch("src.tools.WeaviateClientManager")
    def test_no_filter_no_post_filtering(self, mock_manager_class):
        """Without a filter, all results pass through unchanged."""
        obj = self._make_mock_result("any_id")

        mock_response = MagicMock()
        mock_response.objects = [obj]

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
            collection_name="Videos",
        )

        assert result["total"] == 1

    @patch("src.tools.WeaviateClientManager")
    def test_compound_and_filter_post_validation(self, mock_manager_class):
        """Compound And filter: result must match both conditions."""
        good = MagicMock()
        good.uuid = "00000000-0000-0000-0000-000000000001"
        good.properties = {"videoId": "target", "status": "published"}
        good.metadata = MagicMock()
        good.metadata.score = 0.9
        good.metadata.rerank_score = None

        bad = MagicMock()
        bad.uuid = "00000000-0000-0000-0000-000000000002"
        bad.properties = {"videoId": "target", "status": "draft"}
        bad.metadata = MagicMock()
        bad.metadata.score = 0.8
        bad.metadata.rerank_score = None

        mock_response = MagicMock()
        mock_response.objects = [good, bad]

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
            collection_name="Videos",
            where_filter={
                "operator": "And",
                "operands": [
                    {"property": "videoId", "operator": "Equal", "value": "target"},
                    {"property": "status", "operator": "Equal", "value": "published"},
                ],
            },
        )

        assert result["total"] == 1
        assert result["results"][0]["properties"]["status"] == "published"
