"""Tests for return_properties, max_chars and get_objects_by_id."""

from unittest.mock import MagicMock, patch

import pytest

from src.config import WeaviateConfig
from src.tools import (
    filter_property_names,
    normalize_ids,
    normalize_return_properties,
    properties_to_fetch,
    register_tools,
    shape_results,
    validate_max_chars,
)

SCHEMA = ["transcript", "description", "videoId", "videoTitle", "channelName", "summaryEn"]
ID_A = "42c9eeca-d8b3-5b54-9f03-5528b26e3d36"
ID_B = "6a438340-0000-4000-8000-000000000001"
ID_MISSING = "00000000-0000-0000-0000-000000000000"


class MockMCP:
    def __init__(self):
        self.tools = {}

    def tool(self, func):
        self.tools[func.__name__] = func
        return func


def _obj(uuid, properties, score=None, rerank_score=None, distance=None):
    obj = MagicMock()
    obj.uuid = uuid
    obj.properties = properties
    obj.metadata.score = score
    obj.metadata.rerank_score = rerank_score
    obj.metadata.distance = distance
    return obj


def _prop(name):
    p = MagicMock()
    p.name = name
    return p


def _setup(mock_manager_class, objects, schema=SCHEMA):
    """Register tools against a mocked client; every query returns `objects`."""
    response = MagicMock()
    response.objects = objects

    collection = MagicMock()
    for method in ("hybrid", "bm25", "near_text", "fetch_objects"):
        getattr(collection.query, method).return_value = response
    collection.config.get.return_value.properties = [_prop(n) for n in schema]

    client = MagicMock()
    client.collections.get.return_value = collection

    manager = MagicMock()
    manager.get_client.return_value = client
    manager.get_collection_with_tenant.return_value = collection
    mock_manager_class.return_value = manager

    mcp = MockMCP()
    register_tools(
        mcp,
        WeaviateConfig(connection_type="local", host="localhost", port=8080, grpc_port=50051),
    )
    return mcp.tools, collection


FULL = {
    "transcript": "x" * 500,
    "description": "long description",
    "videoId": "vid1",
    "videoTitle": "Title",
    "channelName": "TuckerCarlson",
    "summaryEn": None,
}


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


class TestHelpers:
    def test_normalize_none_and_dupes(self):
        assert normalize_return_properties(None) is None
        assert normalize_return_properties([]) == []
        assert normalize_return_properties(["a", "b", "a"]) == ["a", "b"]

    @pytest.mark.parametrize("bad", ["videoId", ["ok", ""], ["ok", 3]])
    def test_normalize_rejects_bad_shapes(self, bad):
        with pytest.raises(ValueError):
            normalize_return_properties(bad)

    @pytest.mark.parametrize("bad", [0, -5, True, 2.5])
    def test_max_chars_rejects(self, bad):
        with pytest.raises(ValueError):
            validate_max_chars(bad)

    def test_max_chars_accepts(self):
        validate_max_chars(None)
        validate_max_chars(1)

    def test_filter_property_names_compound(self):
        f = {
            "operator": "And",
            "operands": [
                {"property": "channelName", "operator": "Equal", "value": "x"},
                {
                    "operator": "Or",
                    "operands": [
                        {"property": "uploadDate", "operator": "GreaterThan", "value": 1},
                        {"property": "channelName", "operator": "Equal", "value": "y"},
                    ],
                },
            ],
        }
        assert filter_property_names(f) == ["channelName", "uploadDate"]
        assert filter_property_names(None) == []

    def test_properties_to_fetch(self):
        f = {"property": "channelName", "operator": "Equal", "value": "x"}
        assert properties_to_fetch(None, f) is None
        assert properties_to_fetch(["videoId"], None) == ["videoId"]
        assert properties_to_fetch(["videoId"], f) == ["videoId", "channelName"]
        assert properties_to_fetch([], f) == ["channelName"]
        assert properties_to_fetch(["channelName"], f) == ["channelName"]

    def test_shape_results_passthrough_when_unset(self):
        results = [{"id": "1", "properties": dict(FULL)}]
        assert shape_results(results, None, None)[0]["properties"] == FULL

    def test_shape_results_projects_and_keeps_null_keys(self):
        results = [{"id": "1", "score": 0.5, "properties": {"videoId": "v", "extra": 1}}]
        out = shape_results(results, ["videoId", "summaryEn"], None)
        assert out[0]["properties"] == {"videoId": "v", "summaryEn": None}
        assert out[0]["score"] == 0.5

    def test_shape_results_truncates_strings_only(self):
        props = {"t": "abcdef", "n": 123456, "arr": ["abcdef"], "short": "ab"}
        out = shape_results([{"id": "1", "properties": props}], None, 3)
        assert out[0]["properties"] == {"t": "abc", "n": 123456, "arr": ["abcdef"], "short": "ab"}
        assert out[0]["truncated"] == ["t"]

    def test_shape_results_no_truncated_key_when_nothing_cut(self):
        out = shape_results([{"id": "1", "properties": {"t": "ab"}}], None, 3)
        assert "truncated" not in out[0]

    def test_normalize_ids(self):
        assert normalize_ids([ID_A.upper(), ID_A]) == [ID_A]
        for bad in ([], ["not-a-uuid"], [ID_A] * 21, "abc"):
            with pytest.raises(ValueError):
                normalize_ids(bad)


# ---------------------------------------------------------------------------
# Search tools
# ---------------------------------------------------------------------------


class TestSearchReturnProperties:
    @patch("src.tools.WeaviateClientManager")
    def test_omitted_returns_everything(self, mgr):
        tools, coll = _setup(mgr, [_obj(ID_A, dict(FULL), score=0.9)])
        out = tools["hybrid_search"](query="q", collection_name="C")
        assert coll.query.hybrid.call_args.kwargs["return_properties"] is None
        assert out["results"][0]["properties"] == FULL
        assert "truncated" not in out["results"][0]
        coll.config.get.assert_not_called()

    @patch("src.tools.WeaviateClientManager")
    def test_selection_passed_through_and_projected(self, mgr):
        # Weaviate adds the rerank property to the response on its own
        returned = {"videoId": "vid1", "videoTitle": "Title", "transcript": "t"}
        tools, coll = _setup(mgr, [_obj(ID_A, returned, score=0.9, rerank_score=0.03)])
        out = tools["hybrid_search"](
            query="q",
            collection_name="C",
            rerank={"property": "transcript"},
            return_properties=["videoId", "videoTitle"],
        )
        assert coll.query.hybrid.call_args.kwargs["return_properties"] == [
            "videoId",
            "videoTitle",
        ]
        r = out["results"][0]
        assert r["properties"] == {"videoId": "vid1", "videoTitle": "Title"}
        assert r["score"] == 0.9 and r["rerank_score"] == 0.03 and r["id"] == ID_A

    @patch("src.tools.WeaviateClientManager")
    def test_empty_list_returns_no_properties(self, mgr):
        tools, coll = _setup(mgr, [_obj(ID_A, {}, score=0.9)])
        out = tools["hybrid_search"](query="q", collection_name="C", return_properties=[])
        assert coll.query.hybrid.call_args.kwargs["return_properties"] == []
        assert out["results"][0]["properties"] == {}
        assert out["results"][0]["score"] == 0.9

    @patch("src.tools.WeaviateClientManager")
    def test_filter_property_fetched_for_post_filter_then_stripped(self, mgr):
        f = {"property": "channelName", "operator": "Equal", "value": "TuckerCarlson"}
        returned = {"videoId": "vid1", "channelName": "TuckerCarlson"}
        tools, coll = _setup(mgr, [_obj(ID_A, returned, score=0.9)])
        out = tools["hybrid_search"](
            query="q", collection_name="C", where_filter=f, return_properties=["videoId"]
        )
        assert coll.query.hybrid.call_args.kwargs["return_properties"] == [
            "videoId",
            "channelName",
        ]
        assert out["total"] == 1
        assert out["results"][0]["properties"] == {"videoId": "vid1"}

    @patch("src.tools.WeaviateClientManager")
    def test_unknown_property_is_error_and_no_query(self, mgr):
        tools, coll = _setup(mgr, [])
        out = tools["hybrid_search"](
            query="q", collection_name="C", return_properties=["videoId", "noSuchProperty"]
        )
        assert "noSuchProperty" in out["error"]
        assert "videoTitle" in out["error"]  # lists valid names
        assert "videoId," not in out["error"].split("Valid")[0]
        assert out["results"] == [] and out["total"] == 0
        coll.query.hybrid.assert_not_called()

    @patch("src.tools.WeaviateClientManager")
    def test_boost_syntax_rejected(self, mgr):
        tools, coll = _setup(mgr, [])
        out = tools["keyword_search"](
            query="q", collection_name="C", return_properties=["videoId^2"]
        )
        assert "query_properties" in out["error"]
        coll.query.bm25.assert_not_called()

    @patch("src.tools.WeaviateClientManager")
    def test_schema_cache_refreshed_once_on_unknown_name(self, mgr):
        tools, coll = _setup(mgr, [_obj(ID_A, {"newProp": 1}, score=0.9)])
        tools["hybrid_search"](query="q", collection_name="C", return_properties=["videoId"])
        assert coll.config.get.call_count == 1
        # cached: second call with known name does not hit the schema
        tools["hybrid_search"](query="q", collection_name="C", return_properties=["videoId"])
        assert coll.config.get.call_count == 1
        # a property added after caching is found after one refresh
        coll.config.get.return_value.properties = [_prop(n) for n in SCHEMA + ["newProp"]]
        out = tools["hybrid_search"](query="q", collection_name="C", return_properties=["newProp"])
        assert "error" not in out
        assert coll.config.get.call_count == 2
        assert out["results"][0]["properties"] == {"newProp": 1}

    @patch("src.tools.WeaviateClientManager")
    def test_max_chars_below_one_is_error(self, mgr):
        tools, coll = _setup(mgr, [])
        out = tools["semantic_search"](query="q", collection_name="C", max_chars=0)
        assert "max_chars" in out["error"]
        coll.query.near_text.assert_not_called()

    @patch("src.tools.WeaviateClientManager")
    def test_max_chars_truncates(self, mgr):
        tools, _ = _setup(mgr, [_obj(ID_A, {"transcript": "x" * 500}, score=0.9)])
        out = tools["hybrid_search"](
            query="q", collection_name="C", return_properties=["transcript"], max_chars=200
        )
        r = out["results"][0]
        assert len(r["properties"]["transcript"]) == 200
        assert r["truncated"] == ["transcript"]

    @pytest.mark.parametrize(
        "tool,method",
        [
            ("search", "hybrid"),
            ("keyword_search", "bm25"),
            ("semantic_search", "near_text"),
        ],
    )
    @patch("src.tools.WeaviateClientManager")
    def test_other_search_tools(self, mgr, tool, method):
        returned = {"videoId": "v", "videoTitle": "T", "transcript": "t"}
        tools, coll = _setup(mgr, [_obj(ID_A, returned, score=1.0, distance=0.2)])
        out = tools[tool](query="q", collection_name="C", return_properties=["videoId", "videoTitle"])
        kwargs = getattr(coll.query, method).call_args.kwargs
        assert kwargs["return_properties"] == ["videoId", "videoTitle"]
        assert out["results"][0]["properties"] == {"videoId": "v", "videoTitle": "T"}

    @patch("src.tools.WeaviateClientManager")
    def test_get_collection_objects(self, mgr):
        tools, coll = _setup(mgr, [_obj(ID_A, {"videoId": "v", "summaryEn": None})])
        out = tools["get_collection_objects"](
            collection_name="C", limit=3, return_properties=["videoId", "summaryEn"]
        )
        assert coll.query.fetch_objects.call_args.kwargs["return_properties"] == [
            "videoId",
            "summaryEn",
        ]
        assert out["results"][0]["properties"] == {"videoId": "v", "summaryEn": None}
        assert out["limit"] == 3

    @patch("src.tools.WeaviateClientManager")
    def test_with_tenant(self, mgr):
        tools, coll = _setup(mgr, [_obj(ID_A, {"videoId": "v", "transcript": "t"}, score=1.0)])
        out = tools["hybrid_search"](
            query="q", collection_name="C", tenant_id="t1", return_properties=["videoId"]
        )
        assert out["results"][0]["properties"] == {"videoId": "v"}
        assert out["tenant_id"] == "t1"


# ---------------------------------------------------------------------------
# get_objects_by_id
# ---------------------------------------------------------------------------


class TestGetObjectsById:
    @patch("src.tools.WeaviateClientManager")
    def test_order_and_not_found(self, mgr):
        # Weaviate returns in its own order; results follow the order of ids
        objs = [_obj(ID_B, {"videoId": "b"}), _obj(ID_A, {"videoId": "a"})]
        tools, coll = _setup(mgr, objs)
        out = tools["get_objects_by_id"](
            collection_name="C",
            ids=[ID_A, ID_MISSING, ID_B],
            return_properties=["videoId"],
        )
        assert [r["id"] for r in out["results"]] == [ID_A, ID_B]
        assert out["not_found"] == [ID_MISSING]
        assert out["total"] == 2
        kwargs = coll.query.fetch_objects.call_args.kwargs
        assert kwargs["limit"] == 3
        assert kwargs["return_properties"] == ["videoId"]

    @pytest.mark.parametrize("ids", [["not-a-uuid"], [], [ID_A] * 21])
    @patch("src.tools.WeaviateClientManager")
    def test_invalid_ids_fetch_nothing(self, mgr, ids):
        tools, coll = _setup(mgr, [])
        out = tools["get_objects_by_id"](collection_name="C", ids=ids)
        assert "error" in out
        assert out["results"] == [] and out["not_found"] == []
        coll.query.fetch_objects.assert_not_called()

    @patch("src.tools.WeaviateClientManager")
    def test_unknown_property_is_error(self, mgr):
        tools, coll = _setup(mgr, [])
        out = tools["get_objects_by_id"](
            collection_name="C", ids=[ID_A], return_properties=["nope"]
        )
        assert "nope" in out["error"]
        coll.query.fetch_objects.assert_not_called()

    @patch("src.tools.WeaviateClientManager")
    def test_max_chars_and_tenant(self, mgr):
        tools, _ = _setup(mgr, [_obj(ID_A, {"transcript": "abcdef"})])
        out = tools["get_objects_by_id"](
            collection_name="C", ids=[ID_A], tenant_id="t1", max_chars=2
        )
        assert out["results"][0]["properties"] == {"transcript": "ab"}
        assert out["results"][0]["truncated"] == ["transcript"]
        assert out["tenant_id"] == "t1"
