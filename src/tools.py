import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from weaviate.classes.query import Filter, MetadataQuery, Rerank

from src.config import WeaviateConfig
from src.weaviate_client import WeaviateClientManager

# Supported filter operators mapped to Filter.by_property methods
FILTER_OPERATORS = {
    "Equal",
    "NotEqual",
    "GreaterThan",
    "GreaterThanEqual",
    "LessThan",
    "LessThanEqual",
    "Like",
    "ContainsAny",
    "ContainsAll",
    "IsNone",
}

OPERATOR_METHOD_MAP = {
    "Equal": "equal",
    "NotEqual": "not_equal",
    "GreaterThan": "greater_than",
    "GreaterThanEqual": "greater_or_equal",
    "LessThan": "less_than",
    "LessThanEqual": "less_or_equal",
    "Like": "like",
    "ContainsAny": "contains_any",
    "ContainsAll": "contains_all",
    "IsNone": "is_none",
}


def build_filter(filter_config: dict[str, Any]) -> Any:
    """Build a Weaviate Filter object from a JSON-serializable dict.

    Supports single property filters and compound And/Or filters.

    Single filter format:
        {
            "property": "name",
            "operator": "Equal",
            "value": "John"
        }

    Compound filter format (And):
        {
            "operator": "And",
            "operands": [
                {"property": "age", "operator": "GreaterThan", "value": 18},
                {"property": "status", "operator": "Equal", "value": "active"}
            ]
        }

    Compound filter format (Or):
        {
            "operator": "Or",
            "operands": [
                {"property": "category", "operator": "Equal", "value": "A"},
                {"property": "category", "operator": "Equal", "value": "B"}
            ]
        }

    Supported operators:
        Equal, NotEqual, GreaterThan, GreaterThanEqual, LessThan,
        LessThanEqual, Like, ContainsAny, ContainsAll, IsNone

    Args:
        filter_config: A dict describing the filter.

    Returns:
        A Weaviate _Filters object ready to pass to query methods.

    Raises:
        ValueError: If the filter configuration is invalid.
    """
    operator = filter_config.get("operator")
    if not operator:
        raise ValueError("Filter must include an 'operator' field")

    # Handle compound filters (And / Or)
    if operator == "And":
        operands = filter_config.get("operands")
        if not operands or not isinstance(operands, list) or len(operands) < 2:
            raise ValueError("'And' operator requires an 'operands' list with at least 2 filters")
        return Filter.all_of([build_filter(op) for op in operands])

    if operator == "Or":
        operands = filter_config.get("operands")
        if not operands or not isinstance(operands, list) or len(operands) < 2:
            raise ValueError("'Or' operator requires an 'operands' list with at least 2 filters")
        return Filter.any_of([build_filter(op) for op in operands])

    # Handle single property filters
    if operator not in FILTER_OPERATORS:
        raise ValueError(
            f"Unsupported operator '{operator}'. "
            f"Supported: {', '.join(sorted(FILTER_OPERATORS | {'And', 'Or'}))}"
        )

    prop = filter_config.get("property")
    if not prop:
        raise ValueError(f"Filter with operator '{operator}' must include a 'property' field")

    if "value" not in filter_config:
        raise ValueError(f"Filter with operator '{operator}' must include a 'value' field")

    value = filter_config["value"]
    method_name = OPERATOR_METHOD_MAP[operator]
    filter_obj = Filter.by_property(prop)
    method = getattr(filter_obj, method_name)
    return method(value)


def build_rerank(rerank_config: dict[str, Any]) -> Rerank:
    """Build a Weaviate Rerank object from a JSON-serializable dict.

    Format:
        {"property": "content"}
        {"property": "content", "query": "custom rerank query"}

    Args:
        rerank_config: A dict with 'property' (required) and 'query' (optional).

    Returns:
        A Weaviate Rerank object ready to pass to query methods.

    Raises:
        ValueError: If the rerank configuration is invalid.
    """
    prop = rerank_config.get("property")
    if not prop:
        raise ValueError("Rerank config must include a 'property' field")
    query = rerank_config.get("query")
    return Rerank(prop=prop, query=query)


def _coerce_value_to_match(actual: Any, value: Any) -> Any:
    """Coerce a filter value to match the type of the actual property value.

    Weaviate returns datetime properties as datetime objects, but filter
    values arrive as strings (e.g. "2026-03-02T00:00:00Z"). Without
    coercion, comparisons silently fail (Equal) or raise TypeError
    (GreaterThan, LessThan, etc.).
    """
    if isinstance(actual, datetime) and isinstance(value, str):
        try:
            # Try ISO 8601 / RFC 3339 parsing
            # Handle trailing Z (UTC shorthand)
            v = value.replace("Z", "+00:00") if value.endswith("Z") else value
            return datetime.fromisoformat(v)
        except (ValueError, TypeError):
            return value
    return value


def _matches_single_filter(properties: dict[str, Any], prop: str, operator: str, value: Any) -> bool:
    """Check if a result's properties satisfy a single filter condition.

    Returns True if the result matches, False otherwise.
    If the property is missing from the result, returns False (except for IsNone).
    """
    actual = properties.get(prop)

    if operator == "IsNone":
        return (actual is None) == bool(value)

    if actual is None:
        return False

    # Coerce value to match actual's type (handles datetime vs string)
    value = _coerce_value_to_match(actual, value)

    if operator == "Equal":
        return actual == value
    if operator == "NotEqual":
        return actual != value
    if operator == "GreaterThan":
        return actual > value
    if operator == "GreaterThanEqual":
        return actual >= value
    if operator == "LessThan":
        return actual < value
    if operator == "LessThanEqual":
        return actual <= value
    if operator == "Like":
        # Weaviate Like uses * as wildcard — convert to simple check
        # "*foo*" → contains "foo", "foo*" → startswith "foo", "*foo" → endswith "foo"
        pattern = str(value)
        text = str(actual)
        if pattern.startswith("*") and pattern.endswith("*"):
            return pattern[1:-1].lower() in text.lower()
        if pattern.startswith("*"):
            return text.lower().endswith(pattern[1:].lower())
        if pattern.endswith("*"):
            return text.lower().startswith(pattern[:-1].lower())
        return text.lower() == pattern.lower()
    if operator == "ContainsAny":
        if not isinstance(actual, list):
            return actual in value
        return bool(set(actual) & set(value))
    if operator == "ContainsAll":
        if not isinstance(actual, list):
            return actual in value
        return set(value).issubset(set(actual))

    # Unknown operator — don't filter out (be conservative)
    return True


def matches_filter(properties: dict[str, Any], filter_config: dict[str, Any]) -> bool:
    """Check if a result's properties satisfy a where_filter config.

    Used as a client-side safety net to catch cases where Weaviate
    silently ignores a filter (e.g. hybrid search with zero matches
    falling back to unfiltered results).

    Args:
        properties: The result object's properties dict.
        filter_config: The original filter config dict passed by the caller.

    Returns:
        True if the result matches the filter, False otherwise.
    """
    operator = filter_config.get("operator")

    if operator == "And":
        operands = filter_config.get("operands", [])
        return all(matches_filter(properties, op) for op in operands)

    if operator == "Or":
        operands = filter_config.get("operands", [])
        return any(matches_filter(properties, op) for op in operands)

    prop = filter_config.get("property", "")
    value = filter_config.get("value")
    return _matches_single_filter(properties, prop, operator or "", value)


def _apply_post_filter(
    results: list[dict[str, Any]],
    filter_config: dict[str, Any] | None,
    logger: logging.Logger,
) -> list[dict[str, Any]]:
    """Apply client-side post-filter validation as a safety net.

    Weaviate can silently ignore filters in certain edge cases (e.g.
    hybrid search with zero matching documents falling back to
    unfiltered results). This catches those cases by verifying each
    result's properties against the original filter config.

    Args:
        results: List of result dicts, each containing a "properties" key.
        filter_config: The original where_filter dict, or None.
        logger: Logger instance for warnings.

    Returns:
        Filtered list with only results matching the filter criteria.
    """
    if not filter_config or not results:
        return results

    validated = [r for r in results if matches_filter(r.get("properties", {}), filter_config)]
    dropped = len(results) - len(validated)
    if dropped > 0:
        logger.warning(
            f"Post-filter validation removed {dropped}/{len(results)} results "
            f"that did not match the where_filter (Weaviate may have silently "
            f"ignored the filter)"
        )
    return validated


MAX_IDS_PER_FETCH = 20


def normalize_return_properties(return_properties: list[str] | None) -> list[str] | None:
    """Validate the shape of return_properties and collapse duplicates.

    Returns None when every property should be returned, otherwise the
    requested names in first-seen order. Does not check names against the
    schema; see validate_property_names.
    """
    if return_properties is None:
        return None
    if not isinstance(return_properties, list):
        raise ValueError("return_properties must be a list of property names or null")
    seen: list[str] = []
    for name in return_properties:
        if not isinstance(name, str) or not name:
            raise ValueError(
                f"return_properties must contain non-empty strings, got {name!r}"
            )
        if name not in seen:
            seen.append(name)
    return seen


def validate_max_chars(max_chars: int | None) -> None:
    """Reject a max_chars value below 1."""
    if max_chars is None:
        return
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars < 1:
        raise ValueError(f"max_chars must be an integer of at least 1, got {max_chars!r}")


def filter_property_names(filter_config: dict[str, Any] | None) -> list[str]:
    """Collect every property name referenced by a where_filter config."""
    if not filter_config:
        return []
    names: list[str] = []
    operands = filter_config.get("operands")
    if filter_config.get("operator") in ("And", "Or") and isinstance(operands, list):
        for op in operands:
            if isinstance(op, dict):
                for name in filter_property_names(op):
                    if name not in names:
                        names.append(name)
        return names
    prop = filter_config.get("property")
    if isinstance(prop, str) and prop:
        names.append(prop)
    return names


def properties_to_fetch(
    requested: list[str] | None, where_filter: dict[str, Any] | None
) -> list[str] | None:
    """Properties to ask Weaviate for, given the caller's selection.

    The client-side post-filter reads the where_filter properties from each
    result, so they are fetched even when not requested and stripped later.
    The rerank property is not added: Weaviate reranks on the stored object
    regardless of the selection.
    """
    if requested is None:
        return None
    fetch = list(requested)
    for name in filter_property_names(where_filter):
        if name not in fetch:
            fetch.append(name)
    return fetch


def shape_results(
    results: list[dict[str, Any]],
    requested: list[str] | None,
    max_chars: int | None,
) -> list[dict[str, Any]]:
    """Project each result's properties onto the selection, then truncate.

    Runs after reranking and post-filtering, so neither is affected. A
    requested property that is missing from a result comes back as null.
    Weaviate can return properties nobody asked for (it adds the rerank
    property, and the driver adds filter properties); those are dropped.
    """
    if requested is None and max_chars is None:
        return results
    for result in results:
        props = result.get("properties") or {}
        if requested is not None:
            props = {name: props.get(name) for name in requested}
        else:
            props = dict(props)
        if max_chars is not None:
            truncated = []
            for name, value in props.items():
                if isinstance(value, str) and len(value) > max_chars:
                    props[name] = value[:max_chars]
                    truncated.append(name)
            if truncated:
                result["truncated"] = truncated
        result["properties"] = props
    return results


def normalize_ids(ids: list[str]) -> list[str]:
    """Validate a list of object UUIDs; return canonical forms, duplicates collapsed."""
    if not isinstance(ids, list) or not ids:
        raise ValueError("ids must be a non-empty list of object UUIDs")
    if len(ids) > MAX_IDS_PER_FETCH:
        raise ValueError(
            f"ids may hold at most {MAX_IDS_PER_FETCH} UUIDs, got {len(ids)}"
        )
    invalid = []
    canonical: list[str] = []
    for raw in ids:
        try:
            value = str(uuid.UUID(str(raw)))
        except (ValueError, TypeError, AttributeError):
            invalid.append(raw)
            continue
        if value not in canonical:
            canonical.append(value)
    if invalid:
        raise ValueError(f"Not valid UUIDs: {', '.join(repr(i) for i in invalid)}")
    return canonical


def register_tools(mcp: Any, config: WeaviateConfig) -> None:
    """Register all MCP tools with the FastMCP server.

    This function registers all available Weaviate operations as MCP tools,
    including search capabilities, collection management, schema inspection,
    and multi-tenancy operations.

    Args:
        mcp: The FastMCP server instance to register tools with.
        config: WeaviateConfig object containing connection settings.
    """

    logger = logging.getLogger(__name__)
    client_manager = WeaviateClientManager(config)
    property_name_cache: dict[str, list[str]] = {}

    def _collection_property_names(collection_name: str, refresh: bool = False) -> list[str]:
        """Property names of a collection from its schema, cached per collection."""
        if refresh or collection_name not in property_name_cache:
            client = client_manager.get_client()
            coll_config = client.collections.get(collection_name).config.get()
            property_name_cache[collection_name] = [
                p.name for p in (coll_config.properties or [])
            ]
        return property_name_cache[collection_name]

    def _prepare_selection(
        collection_name: str,
        return_properties: list[str] | None,
        max_chars: int | None,
    ) -> list[str] | None:
        """Validate return_properties and max_chars before any query runs.

        Raises ValueError, which the tools turn into their usual error
        response, when a name is not a property of the collection. The
        schema cache is refreshed once before rejecting a name, so a newly
        added property is not refused.
        """
        validate_max_chars(max_chars)
        requested = normalize_return_properties(return_properties)
        if not requested:
            return requested
        known = _collection_property_names(collection_name)
        if any(name not in known for name in requested):
            known = _collection_property_names(collection_name, refresh=True)
        unknown = [name for name in requested if name not in known]
        if unknown:
            hint = ""
            if any("^" in name for name in unknown):
                hint = " The '^' boost syntax belongs in query_properties, not here."
            raise ValueError(
                f"Unknown property name(s) in return_properties for collection "
                f"{collection_name}: {', '.join(unknown)}. "
                f"Valid property names: {', '.join(known)}.{hint}"
            )
        return requested

    @mcp.tool
    def get_config() -> dict[str, Any]:
        """Get the current Weaviate configuration.

        Returns the active Weaviate connection configuration with sensitive
        values (API keys, headers) masked for security.

        Returns:
            dict: Configuration details including:
                - connection_type: 'local' or 'cloud'
                - host/port or cluster_url
                - timeout settings
                - masked API keys
        """
        return {
            "connection_type": config.connection_type,
            "host": config.host,
            "port": config.port,
            "grpc_port": config.grpc_port,
            "cluster_url": config.cluster_url,
            "api_key": "***" if config.api_key else None,
            "timeout_init": config.timeout_init,
            "timeout_query": config.timeout_query,
            "timeout_insert": config.timeout_insert,
            "startup_period": config.startup_period,
            "cohere_api_key": "***" if config.cohere_api_key else None,
            "openai_api_key": "***" if config.openai_api_key else None,
            "additional_headers": dict.fromkeys(config.additional_headers.keys(), "***")
            if config.additional_headers
            else {},
        }

    @mcp.tool
    def check_connection() -> dict[str, Any]:
        """Check if the Weaviate connection is working.

        Tests the connection to the Weaviate instance and reports
        its status and connection details.

        Returns:
            dict: Connection status including:
                - connected: bool indicating if connection is successful
                - connection_type: 'local' or 'cloud'
                - host/cluster_url: connection endpoint
                - error: error message if connection failed (optional)
        """
        try:
            is_ready = client_manager.is_ready()
            result: dict[str, Any] = {
                "connected": is_ready,
                "connection_type": config.connection_type,
            }
            if config.connection_type == "local":
                result["host"] = config.host
            else:
                result["cluster_url"] = config.cluster_url
            return result
        except Exception as e:
            logger.error(f"Error checking connection: {e}")
            return {
                "connected": False,
                "error": str(e),
                "connection_type": config.connection_type,
            }

    @mcp.tool
    def get_server_info() -> dict[str, Any]:
        """Get Weaviate server metadata and cluster status.

        Returns server version, cluster node health, and high-level
        statistics. Useful for verifying deployment state and
        understanding server capabilities.

        Returns:
            dict: Server information including:
                - version: Weaviate server version string
                - nodes: list of cluster nodes with:
                    - name: node identifier
                    - status: node status (e.g. "HEALTHY")
                    - version: node version
                    - shard_count: number of shards on node
                    - object_count: total objects on node
                - error: error message if operation failed (optional)
        """
        try:
            client = client_manager.get_client()
            meta = client.get_meta()

            result: dict[str, Any] = {}

            # Extract version from meta
            if isinstance(meta, dict):
                result["version"] = meta.get("version", "unknown")
            else:
                result["version"] = "unknown"

            # Get cluster node info
            try:
                nodes = client.cluster.nodes()
                node_list = []
                for node in nodes:
                    node_info: dict[str, Any] = {
                        "name": node.name,
                        "status": str(node.status),
                        "version": node.version,
                    }
                    if hasattr(node, "stats") and node.stats is not None:
                        node_info["shard_count"] = node.stats.shard_count
                        node_info["object_count"] = node.stats.object_count
                    node_list.append(node_info)
                result["nodes"] = node_list
            except Exception as e:
                logger.warning(f"Could not fetch cluster node info: {e}")
                result["nodes"] = []

            return result

        except Exception as e:
            logger.error(f"Error getting server info: {e}")
            return {"error": str(e)}

    @mcp.tool
    def list_collections() -> dict[str, Any]:
        """List all available Weaviate collections.

        Retrieves a list of all collections (classes) defined in the
        Weaviate schema.

        Returns:
            dict: Collection information including:
                - collections: list of collection names
                - total: total number of collections
                - error: error message if operation failed (optional)
        """
        try:
            client = client_manager.get_client()
            collections = client.collections.list_all()
            return {"collections": list(collections), "total": len(collections)}
        except Exception as e:
            logger.error(f"Error listing collections: {e}")
            return {"error": str(e), "collections": [], "total": 0}

    @mcp.tool
    def get_schema(collection_name: str | None = None) -> dict[str, Any]:
        """Get schema information for Weaviate collections.

        Retrieves detailed schema information for a specific collection
        or all collections if no name is specified. Includes module
        configuration (vectorizer, reranker, generative) so clients can
        determine which search features are available.

        Args:
            collection_name: Optional name of a specific collection.
                           If None, returns schema for all collections.

        Returns:
            dict: Schema information including:
                - For specific collection:
                    - collection: collection name
                    - properties: list of property definitions
                    - multi_tenancy_enabled: bool
                    - tenant_count: number of tenants (if multi-tenant)
                    - vectorizer: vectorizer module name (e.g. "text2vec-openai")
                    - vectorizer_config: vectorizer model settings
                    - reranker: reranker module name (e.g. "reranker-cohere")
                    - reranker_config: reranker model settings
                    - generative: generative module name (e.g. "generative-openai")
                    - generative_config: generative model settings
                - For all collections:
                    - Full schema with all collection definitions
                - error: error message if operation failed (optional)
        """
        try:
            if collection_name:
                # Get schema for specific collection
                client = client_manager.get_client()
                collection = client.collections.get(collection_name)
                config = collection.config.get()

                properties = []
                if hasattr(config, "properties") and config.properties:
                    for prop in config.properties:
                        prop_info: dict[str, Any] = {
                            "name": prop.name,
                            "data_type": prop.data_type,
                        }
                        if hasattr(prop, "description") and prop.description:
                            prop_info["description"] = prop.description
                        properties.append(prop_info)

                # Add multi-tenancy information
                multi_tenancy_enabled = client_manager.is_multi_tenancy_enabled(
                    collection_name
                )
                schema_info: dict[str, Any] = {
                    "collection": collection_name,
                    "properties": properties,
                    "multi_tenancy_enabled": multi_tenancy_enabled,
                }

                # Add tenant information if multi-tenancy is enabled
                if multi_tenancy_enabled:
                    tenants = client_manager.get_tenant_list(collection_name)
                    schema_info["tenant_count"] = len(tenants)

                    # Check for auto_tenant_creation if available in config
                    if hasattr(config, "multi_tenancy_config") and hasattr(
                        config.multi_tenancy_config, "auto_tenant_creation"
                    ):
                        schema_info["auto_tenant_creation"] = (
                            config.multi_tenancy_config.auto_tenant_creation
                        )

                # Add vectorizer configuration
                if hasattr(config, "vectorizer_config") and config.vectorizer_config:
                    vc = config.vectorizer_config
                    schema_info["vectorizer"] = str(vc.vectorizer)
                    schema_info["vectorizer_config"] = vc.model if hasattr(vc, "model") else {}
                elif hasattr(config, "vectorizer") and config.vectorizer:
                    schema_info["vectorizer"] = str(config.vectorizer)

                # Add reranker configuration
                if hasattr(config, "reranker_config") and config.reranker_config:
                    rc = config.reranker_config
                    schema_info["reranker"] = str(rc.reranker)
                    schema_info["reranker_config"] = rc.model if hasattr(rc, "model") else {}

                # Add generative configuration
                if hasattr(config, "generative_config") and config.generative_config:
                    gc = config.generative_config
                    schema_info["generative"] = str(gc.generative)
                    schema_info["generative_config"] = gc.model if hasattr(gc, "model") else {}

                return schema_info
            else:
                # Get full schema
                return client_manager.get_schema()

        except Exception as e:
            logger.error(
                f"Error getting schema for {collection_name or 'all collections'}: {e}"
            )
            if collection_name:
                return {
                    "error": f"Collection {collection_name} not found or error: {str(e)}"
                }
            else:
                return {"error": str(e), "collections": []}

    @mcp.tool
    def semantic_search(
        query: str,
        collection_name: str,
        tenant_id: str | None = None,
        limit: int = 5,
        where_filter: dict[str, Any] | None = None,
        rerank: dict[str, Any] | None = None,
        return_properties: list[str] | None = None,
        max_chars: int | None = None,
    ) -> dict[str, Any]:
        """Search for objects in Weaviate using vector similarity.

        Performs semantic search using vector embeddings to find objects
        similar in meaning to the query text. The query is vectorized
        and compared against stored vectors using cosine similarity.

        Args:
            query: The search query text to vectorize and match.
            collection_name: Name of the collection to search in.
            tenant_id: Optional tenant ID for multi-tenant collections.
            limit: Maximum number of results to return (default: 5).
            where_filter: Optional filter to narrow results. Supports:
                - Single: {"property": "age", "operator": "GreaterThan", "value": 18}
                - And: {"operator": "And", "operands": [filter1, filter2]}
                - Or: {"operator": "Or", "operands": [filter1, filter2]}
                Operators: Equal, NotEqual, GreaterThan, GreaterThanEqual,
                LessThan, LessThanEqual, Like, ContainsAny, ContainsAll, IsNone.
            rerank: Optional reranking configuration. Requires a reranker module
                enabled on the Weaviate server (e.g., reranker-cohere). Format:
                    {"property": "content"}
                    {"property": "content", "query": "custom rerank query"}
                The rerank property does not need to be in return_properties.
            return_properties: Optional list of property names to return on
                each result, e.g. ["videoId", "videoTitle", "uploadDate"].
                Omit it to return every property, which can be large (full
                transcripts, descriptions). Passing a short list is recommended;
                fetch full text later with get_objects_by_id. [] returns no
                properties, only ids and scores. Names are exact and
                case-sensitive; an unknown name is an error.
            max_chars: Optional cap on the length of every returned string
                property (at least 1). Cut properties are listed in the
                result's "truncated" field. Applied after reranking.

        Returns:
            dict: Search results including:
                - results: list of matching objects with:
                    - id: object UUID
                    - collection: collection name
                    - properties: object properties (only those in
                      return_properties, if given)
                    - truncated: names of properties cut by max_chars (if any)
                    - distance: vector distance (lower is more similar)
                    - rerank_score: reranking score (if rerank was used)
                - total: number of results returned
                - query: the original query
                - collection_name: searched collection
                - tenant_id: tenant ID if specified
                - error: error message if search failed (optional)
        """
        try:
            # Use appropriate method based on whether tenant_id is provided
            if tenant_id:
                collection = client_manager.get_collection_with_tenant(
                    collection_name, tenant_id
                )
            else:
                client = client_manager.get_client()
                collection = client.collections.get(collection_name)

            requested = _prepare_selection(collection_name, return_properties, max_chars)

            # Build filter if provided
            weaviate_filter = None
            if where_filter:
                weaviate_filter = build_filter(where_filter)

            # Build rerank if provided
            weaviate_rerank = None
            if rerank:
                weaviate_rerank = build_rerank(rerank)

            # Perform vector search using the query text
            # Note: near_text uses distance (not score) as the relevance metric
            response = collection.query.near_text(
                query=query,
                limit=limit,
                filters=weaviate_filter,
                rerank=weaviate_rerank,
                return_metadata=MetadataQuery(distance=True),
                return_properties=properties_to_fetch(requested, where_filter),
            )

            results = []
            for obj in response.objects:
                result: dict[str, Any] = {
                    "id": str(obj.uuid),
                    "collection": collection_name,
                    "properties": obj.properties,
                }

                # Add distance if available (lower distance = more similar)
                if hasattr(obj.metadata, "distance") and obj.metadata.distance is not None:
                    result["distance"] = float(obj.metadata.distance)

                # Add rerank score if available
                if hasattr(obj.metadata, "rerank_score") and obj.metadata.rerank_score is not None:
                    result["rerank_score"] = float(obj.metadata.rerank_score)

                results.append(result)

            # Client-side validation: catch silently ignored filters
            results = _apply_post_filter(results, where_filter, logger)
            results = shape_results(results, requested, max_chars)

            return {
                "results": results,
                "total": len(results),
                "query": query,
                "collection_name": collection_name,
                "tenant_id": tenant_id,
            }

        except Exception as e:
            logger.error(f"Error searching collection {collection_name}: {e}")
            return {
                "error": str(e),
                "results": [],
                "total": 0,
                "query": query,
                "collection_name": collection_name,
                "tenant_id": tenant_id,
            }

    @mcp.tool
    def keyword_search(
        query: str,
        collection_name: str,
        tenant_id: str | None = None,
        limit: int = 5,
        query_properties: list[str] | None = None,
        where_filter: dict[str, Any] | None = None,
        rerank: dict[str, Any] | None = None,
        return_properties: list[str] | None = None,
        max_chars: int | None = None,
    ) -> dict[str, Any]:
        """Search for objects in Weaviate using BM25 keyword search.

        Performs traditional keyword-based search using the BM25 algorithm,
        which ranks documents based on term frequency and inverse document
        frequency. Best for exact term matching and keyword-based retrieval.

        Args:
            query: The keyword search query.
            collection_name: Name of the collection to search in.
            tenant_id: Optional tenant ID for multi-tenant collections.
            limit: Maximum number of results to return (default: 5).
            query_properties: Optional list of property names to search in.
                If not specified, all text properties are searched.
                Supports boost weights with caret syntax, e.g.:
                    ["body"]  — search only the body field
                    ["body^10", "postTitle"]  — boost body 10x over postTitle
            where_filter: Optional filter to narrow results. Supports:
                - Single: {"property": "age", "operator": "GreaterThan", "value": 18}
                - And: {"operator": "And", "operands": [filter1, filter2]}
                - Or: {"operator": "Or", "operands": [filter1, filter2]}
                Operators: Equal, NotEqual, GreaterThan, GreaterThanEqual,
                LessThan, LessThanEqual, Like, ContainsAny, ContainsAll, IsNone.
            rerank: Optional reranking configuration. Requires a reranker module
                enabled on the Weaviate server (e.g., reranker-cohere). Format:
                    {"property": "content"}
                    {"property": "content", "query": "custom rerank query"}
                The rerank property does not need to be in return_properties.
            return_properties: Optional list of property names to return on
                each result, e.g. ["videoId", "videoTitle", "uploadDate"].
                Omit it to return every property, which can be large (full
                transcripts, descriptions). Passing a short list is recommended;
                fetch full text later with get_objects_by_id. [] returns no
                properties, only ids and scores. Names are exact and
                case-sensitive; an unknown name is an error.
            max_chars: Optional cap on the length of every returned string
                property (at least 1). Cut properties are listed in the
                result's "truncated" field. Applied after reranking.

        Returns:
            dict: Search results including:
                - results: list of matching objects with:
                    - id: object UUID
                    - collection: collection name
                    - properties: object properties (only those in
                      return_properties, if given)
                    - truncated: names of properties cut by max_chars (if any)
                    - score: BM25 relevance score
                    - rerank_score: reranking score (if rerank was used)
                - total: number of results returned
                - query: the original query
                - collection_name: searched collection
                - tenant_id: tenant ID if specified
                - error: error message if search failed (optional)
        """
        try:
            # Use appropriate method based on whether tenant_id is provided
            if tenant_id:
                collection = client_manager.get_collection_with_tenant(
                    collection_name, tenant_id
                )
            else:
                client = client_manager.get_client()
                collection = client.collections.get(collection_name)

            requested = _prepare_selection(collection_name, return_properties, max_chars)

            # Build filter if provided
            weaviate_filter = None
            if where_filter:
                weaviate_filter = build_filter(where_filter)

            # Build rerank if provided
            weaviate_rerank = None
            if rerank:
                weaviate_rerank = build_rerank(rerank)

            # Perform BM25 keyword search
            response = collection.query.bm25(
                query=query,
                limit=limit,
                query_properties=query_properties,
                filters=weaviate_filter,
                rerank=weaviate_rerank,
                return_metadata=MetadataQuery(score=True),
                return_properties=properties_to_fetch(requested, where_filter),
            )

            results = []
            for obj in response.objects:
                result: dict[str, Any] = {
                    "id": str(obj.uuid),
                    "collection": collection_name,
                    "properties": obj.properties,
                }

                # Add score if available
                if hasattr(obj.metadata, "score") and obj.metadata.score is not None:
                    result["score"] = float(obj.metadata.score)

                # Add rerank score if available
                if hasattr(obj.metadata, "rerank_score") and obj.metadata.rerank_score is not None:
                    result["rerank_score"] = float(obj.metadata.rerank_score)

                results.append(result)

            # Client-side validation: catch silently ignored filters
            results = _apply_post_filter(results, where_filter, logger)
            results = shape_results(results, requested, max_chars)

            return {
                "results": results,
                "total": len(results),
                "query": query,
                "collection_name": collection_name,
                "tenant_id": tenant_id,
            }

        except Exception as e:
            logger.error(
                f"Error performing BM25 search on collection {collection_name}: {e}"
            )
            return {
                "error": str(e),
                "results": [],
                "total": 0,
                "query": query,
                "collection_name": collection_name,
                "tenant_id": tenant_id,
            }

    def _perform_hybrid_search(
        query: str,
        collection_name: str,
        tenant_id: str | None = None,
        alpha: float = 0.3,
        limit: int = 5,
        query_properties: list[str] | None = None,
        where_filter: dict[str, Any] | None = None,
        rerank: dict[str, Any] | None = None,
        return_properties: list[str] | None = None,
        max_chars: int | None = None,
    ) -> dict[str, Any]:
        """Internal helper function to perform hybrid search.

        This function contains the actual hybrid search logic that can be
        called by both the hybrid_search and search MCP tools.
        """
        try:
            # Validate alpha parameter
            if not 0 <= alpha <= 1:
                return {
                    "error": "Alpha must be between 0 and 1",
                    "results": [],
                    "total": 0,
                    "query": query,
                    "collection_name": collection_name,
                    "tenant_id": tenant_id,
                    "alpha": alpha,
                }

            # Use appropriate method based on whether tenant_id is provided
            if tenant_id:
                collection = client_manager.get_collection_with_tenant(
                    collection_name, tenant_id
                )
            else:
                client = client_manager.get_client()
                collection = client.collections.get(collection_name)

            requested = _prepare_selection(collection_name, return_properties, max_chars)

            # Build filter if provided
            weaviate_filter = None
            if where_filter:
                weaviate_filter = build_filter(where_filter)

            # Build rerank if provided
            weaviate_rerank = None
            if rerank:
                weaviate_rerank = build_rerank(rerank)

            # Perform hybrid search
            response = collection.query.hybrid(
                query=query,
                alpha=alpha,
                limit=limit,
                query_properties=query_properties,
                filters=weaviate_filter,
                rerank=weaviate_rerank,
                return_metadata=MetadataQuery(score=True),
                return_properties=properties_to_fetch(requested, where_filter),
            )

            results = []
            for obj in response.objects:
                result: dict[str, Any] = {
                    "id": str(obj.uuid),
                    "collection": collection_name,
                    "properties": obj.properties,
                }

                # Add score if available
                if hasattr(obj.metadata, "score") and obj.metadata.score is not None:
                    result["score"] = float(obj.metadata.score)

                # Add rerank score if available
                if hasattr(obj.metadata, "rerank_score") and obj.metadata.rerank_score is not None:
                    result["rerank_score"] = float(obj.metadata.rerank_score)

                results.append(result)

            # Client-side validation: catch silently ignored filters
            results = _apply_post_filter(results, where_filter, logger)
            results = shape_results(results, requested, max_chars)

            return {
                "results": results,
                "total": len(results),
                "query": query,
                "collection_name": collection_name,
                "tenant_id": tenant_id,
                "alpha": alpha,
            }

        except Exception as e:
            logger.error(
                f"Error performing hybrid search on collection {collection_name}: {e}"
            )
            return {
                "error": str(e),
                "results": [],
                "total": 0,
                "query": query,
                "collection_name": collection_name,
                "tenant_id": tenant_id,
                "alpha": alpha,
            }

    @mcp.tool
    def hybrid_search(
        query: str,
        collection_name: str,
        tenant_id: str | None = None,
        alpha: float = 0.3,
        limit: int = 5,
        query_properties: list[str] | None = None,
        where_filter: dict[str, Any] | None = None,
        rerank: dict[str, Any] | None = None,
        return_properties: list[str] | None = None,
        max_chars: int | None = None,
    ) -> dict[str, Any]:
        """Search for objects using hybrid search (BM25 + vector).

        Combines keyword-based BM25 search with semantic vector search
        using Reciprocal Rank Fusion (RRF) to leverage both exact term
        matching and semantic similarity. The alpha parameter controls
        the balance between the two approaches.

        Args:
            query: The search query text.
            collection_name: Name of the collection to search in.
            tenant_id: Optional tenant ID for multi-tenant collections.
            alpha: Balance between vector and keyword search (0.0-1.0):
                - 1.0 = pure vector search (100% semantic)
                - 0.0 = pure BM25 search (100% keyword)
                - 0.5 = equal weight (50% each)
                - 0.3 = default (30% vector, 70% keyword)
            limit: Maximum number of results to return (default: 5).
            query_properties: Optional list of property names to search in
                (applies to the BM25 component). If not specified, all text
                properties are searched. Supports boost weights, e.g.:
                    ["body"]  — search only the body field
                    ["body^10", "postTitle"]  — boost body 10x over postTitle
            where_filter: Optional filter to narrow results. Supports:
                - Single: {"property": "age", "operator": "GreaterThan", "value": 18}
                - And: {"operator": "And", "operands": [filter1, filter2]}
                - Or: {"operator": "Or", "operands": [filter1, filter2]}
                Operators: Equal, NotEqual, GreaterThan, GreaterThanEqual,
                LessThan, LessThanEqual, Like, ContainsAny, ContainsAll, IsNone.
            rerank: Optional reranking configuration. Requires a reranker module
                enabled on the Weaviate server (e.g., reranker-cohere). Format:
                    {"property": "content"}
                    {"property": "content", "query": "custom rerank query"}
                The rerank property does not need to be in return_properties.
            return_properties: Optional list of property names to return on
                each result, e.g. ["videoId", "videoTitle", "uploadDate"].
                Omit it to return every property, which can be large (full
                transcripts, descriptions). Passing a short list is recommended;
                fetch full text later with get_objects_by_id. [] returns no
                properties, only ids and scores. Names are exact and
                case-sensitive; an unknown name is an error.
            max_chars: Optional cap on the length of every returned string
                property (at least 1). Cut properties are listed in the
                result's "truncated" field. Applied after reranking.

        Returns:
            dict: Search results including:
                - results: list of matching objects with:
                    - id: object UUID
                    - collection: collection name
                    - properties: object properties (only those in
                      return_properties, if given)
                    - truncated: names of properties cut by max_chars (if any)
                    - score: combined relevance score
                    - rerank_score: reranking score (if rerank was used)
                - total: number of results returned
                - query: the original query
                - collection_name: searched collection
                - tenant_id: tenant ID if specified
                - alpha: alpha value used
                - error: error message if search failed (optional)
        """
        return _perform_hybrid_search(
            query=query,
            collection_name=collection_name,
            tenant_id=tenant_id,
            alpha=alpha,
            limit=limit,
            query_properties=query_properties,
            where_filter=where_filter,
            rerank=rerank,
            return_properties=return_properties,
            max_chars=max_chars,
        )

    @mcp.tool
    def search(
        query: str,
        collection_name: str,
        tenant_id: str | None = None,
        limit: int = 5,
        query_properties: list[str] | None = None,
        where_filter: dict[str, Any] | None = None,
        rerank: dict[str, Any] | None = None,
        return_properties: list[str] | None = None,
        max_chars: int | None = None,
    ) -> dict[str, Any]:
        """Search for objects in Weaviate (uses hybrid search by default).

        A simplified search interface that uses hybrid search with
        balanced default settings (alpha=0.3). This provides good
        results for most use cases by combining keyword and semantic
        search capabilities.

        Args:
            query: The search query text.
            collection_name: Name of the collection to search in.
            tenant_id: Optional tenant ID for multi-tenant collections.
            limit: Maximum number of results to return (default: 5).
            query_properties: Optional list of property names to search in
                (applies to the BM25 component). If not specified, all text
                properties are searched. Supports boost weights, e.g.:
                    ["body"]  — search only the body field
                    ["body^10", "postTitle"]  — boost body 10x over postTitle
            where_filter: Optional filter to narrow results. Supports:
                - Single: {"property": "age", "operator": "GreaterThan", "value": 18}
                - And: {"operator": "And", "operands": [filter1, filter2]}
                - Or: {"operator": "Or", "operands": [filter1, filter2]}
                Operators: Equal, NotEqual, GreaterThan, GreaterThanEqual,
                LessThan, LessThanEqual, Like, ContainsAny, ContainsAll, IsNone.
            rerank: Optional reranking configuration. Requires a reranker module
                enabled on the Weaviate server (e.g., reranker-cohere). Format:
                    {"property": "content"}
                    {"property": "content", "query": "custom rerank query"}
                The rerank property does not need to be in return_properties.
            return_properties: Optional list of property names to return on
                each result, e.g. ["videoId", "videoTitle", "uploadDate"].
                Omit it to return every property, which can be large (full
                transcripts, descriptions). Passing a short list is recommended;
                fetch full text later with get_objects_by_id. [] returns no
                properties, only ids and scores. Names are exact and
                case-sensitive; an unknown name is an error.
            max_chars: Optional cap on the length of every returned string
                property (at least 1). Cut properties are listed in the
                result's "truncated" field. Applied after reranking.

        Returns:
            dict: Search results (same format as hybrid_search).
        """
        # Use the helper function with default alpha value
        return _perform_hybrid_search(
            query=query,
            collection_name=collection_name,
            tenant_id=tenant_id,
            alpha=0.3,  # Default balanced towards keyword search
            limit=limit,
            query_properties=query_properties,
            where_filter=where_filter,
            rerank=rerank,
            return_properties=return_properties,
            max_chars=max_chars,
        )

    @mcp.tool
    def get_collection_objects(
        collection_name: str,
        tenant_id: str | None = None,
        limit: int = 10,
        offset: int = 0,
        where_filter: dict[str, Any] | None = None,
        return_properties: list[str] | None = None,
        max_chars: int | None = None,
    ) -> dict[str, Any]:
        """Get objects from a specific collection.

        Retrieves objects from a collection with pagination support.
        Useful for browsing collection contents or implementing
        paginated displays.

        Args:
            collection_name: Name of the collection to retrieve from.
            tenant_id: Optional tenant ID for multi-tenant collections.
            limit: Maximum number of objects to return (default: 10).
            offset: Number of objects to skip for pagination (default: 0).
            where_filter: Optional filter to narrow results. Supports:
                - Single: {"property": "age", "operator": "GreaterThan", "value": 18}
                - And: {"operator": "And", "operands": [filter1, filter2]}
                - Or: {"operator": "Or", "operands": [filter1, filter2]}
                Operators: Equal, NotEqual, GreaterThan, GreaterThanEqual,
                LessThan, LessThanEqual, Like, ContainsAny, ContainsAll, IsNone.
            return_properties: Optional list of property names to return on
                each result, e.g. ["videoId", "videoTitle", "uploadDate"].
                Omit it to return every property, which can be large (full
                transcripts, descriptions). Passing a short list is recommended;
                fetch full text later with get_objects_by_id. [] returns no
                properties, only ids and scores. Names are exact and
                case-sensitive; an unknown name is an error.
            max_chars: Optional cap on the length of every returned string
                property (at least 1). Cut properties are listed in the
                result's "truncated" field. Applied after reranking.

        Returns:
            dict: Retrieved objects including:
                - results: list of objects with:
                    - id: object UUID
                    - collection: collection name
                    - properties: object properties (only those in
                      return_properties, if given)
                    - truncated: names of properties cut by max_chars (if any)
                - total: number of objects returned
                - collection_name: collection name
                - tenant_id: tenant ID if specified
                - limit: limit used
                - offset: offset used
                - error: error message if retrieval failed (optional)
        """
        try:
            # Use appropriate method based on whether tenant_id is provided
            if tenant_id:
                collection = client_manager.get_collection_with_tenant(
                    collection_name, tenant_id
                )
            else:
                client = client_manager.get_client()
                collection = client.collections.get(collection_name)

            requested = _prepare_selection(collection_name, return_properties, max_chars)

            # Build filter if provided
            weaviate_filter = None
            if where_filter:
                weaviate_filter = build_filter(where_filter)

            response = collection.query.fetch_objects(
                limit=limit,
                offset=offset,
                filters=weaviate_filter,
                return_properties=properties_to_fetch(requested, where_filter),
            )

            results = []
            for obj in response.objects:
                results.append(
                    {
                        "id": str(obj.uuid),
                        "collection": collection_name,
                        "properties": obj.properties,
                    }
                )

            # Client-side validation: catch silently ignored filters
            results = _apply_post_filter(results, where_filter, logger)
            results = shape_results(results, requested, max_chars)

            return {
                "results": results,
                "total": len(results),
                "collection_name": collection_name,
                "tenant_id": tenant_id,
                "limit": limit,
                "offset": offset,
            }

        except Exception as e:
            logger.error(
                f"Error getting objects from collection {collection_name}: {e}"
            )
            return {
                "error": str(e),
                "results": [],
                "total": 0,
                "collection_name": collection_name,
                "tenant_id": tenant_id,
            }

    @mcp.tool
    def get_objects_by_id(
        collection_name: str,
        ids: list[str],
        return_properties: list[str] | None = None,
        tenant_id: str | None = None,
        max_chars: int | None = None,
    ) -> dict[str, Any]:
        """Fetch specific objects from a collection by their UUIDs.

        Use this for the second step of a two-step pattern: first search
        with a short return_properties list (titles, dates, ids), then
        fetch full text only for the few results worth reading, e.g.
        ids=["42c9eeca-d8b3-5b54-9f03-5528b26e3d36"],
        return_properties=["transcript"].

        Args:
            collection_name: Name of the collection the objects belong to.
            ids: 1 to 20 object UUIDs, as returned in the "id" field of
                search results. An invalid UUID is an error and nothing is
                fetched; a valid UUID with no object goes in "not_found".
            return_properties: Optional list of property names to return,
                e.g. ["transcript", "chunkTokens"]. Omit it to return every
                property. [] returns no properties. Names are exact and
                case-sensitive; an unknown name is an error.
            tenant_id: Optional tenant ID for multi-tenant collections.
            max_chars: Optional cap on the length of every returned string
                property (at least 1). Cut properties are listed in the
                result's "truncated" field.

        Returns:
            dict: Fetched objects including:
                - results: objects in the order of ids, each with:
                    - id: object UUID
                    - collection: collection name
                    - properties: object properties
                    - truncated: names of properties cut by max_chars (if any)
                - not_found: requested ids with no object
                - total: number of objects returned
                - collection_name: collection name
                - tenant_id: tenant ID if specified
                - error: error message if retrieval failed (optional)
        """
        try:
            wanted = normalize_ids(ids)

            if tenant_id:
                collection = client_manager.get_collection_with_tenant(
                    collection_name, tenant_id
                )
            else:
                client = client_manager.get_client()
                collection = client.collections.get(collection_name)

            requested = _prepare_selection(collection_name, return_properties, max_chars)

            response = collection.query.fetch_objects(
                filters=Filter.by_id().contains_any(wanted),
                limit=len(wanted),
                return_properties=requested,
            )

            by_id: dict[str, dict[str, Any]] = {}
            for obj in response.objects:
                object_id = str(obj.uuid)
                by_id[object_id] = {
                    "id": object_id,
                    "collection": collection_name,
                    "properties": obj.properties,
                }

            results = [by_id[i] for i in wanted if i in by_id]
            not_found = [i for i in wanted if i not in by_id]
            results = shape_results(results, requested, max_chars)

            return {
                "results": results,
                "not_found": not_found,
                "total": len(results),
                "collection_name": collection_name,
                "tenant_id": tenant_id,
            }

        except Exception as e:
            logger.error(f"Error fetching objects by id from {collection_name}: {e}")
            return {
                "error": str(e),
                "results": [],
                "not_found": [],
                "total": 0,
                "collection_name": collection_name,
                "tenant_id": tenant_id,
            }

    @mcp.tool
    def is_multi_tenancy_enabled(collection_name: str) -> dict[str, Any]:
        """Check if a collection has multi-tenancy enabled.

        Determines whether a specific collection is configured for
        multi-tenancy, allowing data isolation between different tenants.

        Args:
            collection_name: Name of the collection to check.

        Returns:
            dict: Multi-tenancy status including:
                - collection_name: name of the checked collection
                - multi_tenancy_enabled: bool indicating if enabled
                - error: error message if check failed (optional)
        """
        try:
            enabled = client_manager.is_multi_tenancy_enabled(collection_name)
            return {
                "collection_name": collection_name,
                "multi_tenancy_enabled": enabled,
            }
        except Exception as e:
            logger.error(
                f"Error checking multi-tenancy status for {collection_name}: {e}"
            )
            return {
                "error": str(e),
                "collection_name": collection_name,
                "multi_tenancy_enabled": False,
            }

    @mcp.tool
    def get_tenant_list(collection_name: str) -> dict[str, Any]:
        """Get list of tenants for a collection.

        Retrieves all tenant IDs configured for a multi-tenant collection.
        Returns an empty list if multi-tenancy is not enabled.

        Args:
            collection_name: Name of the collection to list tenants for.

        Returns:
            dict: Tenant information including:
                - collection_name: name of the collection
                - multi_tenancy_enabled: bool indicating if enabled
                - tenants: list of tenant IDs
                - tenant_count: total number of tenants
                - error: error message if operation failed (optional)
        """
        try:
            tenants = client_manager.get_tenant_list(collection_name)
            multi_tenancy_enabled = client_manager.is_multi_tenancy_enabled(
                collection_name
            )
            return {
                "collection_name": collection_name,
                "multi_tenancy_enabled": multi_tenancy_enabled,
                "tenants": tenants,
                "tenant_count": len(tenants),
            }
        except Exception as e:
            logger.error(f"Error getting tenant list for {collection_name}: {e}")
            return {
                "error": str(e),
                "collection_name": collection_name,
                "tenants": [],
                "tenant_count": 0,
            }
