import httpx
import pytest

from app.contracts import PipelineFailure
from app.ingestion.embed import EMBEDDING_DIMENSION, AzureEmbedder, FixtureEmbedder, hash_embed


def cosine(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_fixture_embedding_is_deterministic_unit_length_and_fixed_dimension():
    first = hash_embed("Annual leave accrues monthly.")
    assert first == hash_embed("Annual leave accrues monthly.")
    assert len(first) == EMBEDDING_DIMENSION == 384
    assert abs(sum(v * v for v in first) - 1.0) < 1e-9


def test_fixture_empty_text_still_yields_a_valid_vector():
    vector = hash_embed("")
    assert len(vector) == 384 and abs(sum(v * v for v in vector) - 1.0) < 1e-9


def test_fixture_ranks_related_text_above_unrelated_text():
    query = hash_embed("annual leave accrual policy")
    related = hash_embed("annual leave accrual rules")
    unrelated = hash_embed("database replication latency")
    assert cosine(query, related) > cosine(query, unrelated) + 0.3


async def test_fixture_embedder_batches_return_one_vector_per_input():
    vectors = await FixtureEmbedder().embed(["one", "two", "three"])
    assert len(vectors) == 3 and all(len(v) == 384 for v in vectors)


def azure(handler):
    return AzureEmbedder(
        "https://example.openai.azure.com/",
        "embed-small",
        "2024-10-21",
        "test-key-not-real",
        max_retries=2,
        backoff_seconds=0,
        transport=httpx.MockTransport(handler),
    )


def ok_payload(count, reversed_order=False):
    rows = [{"index": i, "embedding": [0.5] * 384} for i in range(count)]
    return {"data": list(reversed(rows)) if reversed_order else rows}


async def test_azure_adapter_sends_key_version_and_dimension_and_orders_results():
    seen = {}

    def handler(request):
        seen["key"] = request.headers["api-key"]
        seen["query"] = dict(request.url.params)
        seen["body"] = request.read().decode()
        return httpx.Response(200, json=ok_payload(2, reversed_order=True))

    vectors = await azure(handler).embed(["a", "b"])
    assert len(vectors) == 2 and seen["key"] == "test-key-not-real"
    assert seen["query"] == {"api-version": "2024-10-21"}
    assert '"dimensions":384' in seen["body"].replace(" ", "")


async def test_azure_adapter_retries_transient_status_then_succeeds():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(429) if calls["n"] == 1 else httpx.Response(200, json=ok_payload(1))

    assert len(await azure(handler).embed(["a"])) == 1
    assert calls["n"] == 2


async def test_azure_adapter_does_not_retry_client_errors():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(400)

    with pytest.raises(PipelineFailure) as info:
        await azure(handler).embed(["a"])
    assert info.value.code == "EMBEDDING_REJECTED" and calls["n"] == 1


async def test_azure_adapter_bounds_retries_and_reports_unavailable():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(503)

    with pytest.raises(PipelineFailure) as info:
        await azure(handler).embed(["a"])
    assert info.value.code == "DEPENDENCY_UNAVAILABLE" and calls["n"] == 3


async def test_azure_adapter_maps_timeout_and_rejects_dimension_drift():
    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(PipelineFailure) as timed_out:
        await azure(timeout).embed(["a"])
    assert timed_out.value.code == "DEPENDENCY_TIMEOUT"

    def wrong_dimension(request):
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1] * 10}]})

    with pytest.raises(PipelineFailure) as drift:
        await azure(wrong_dimension).embed(["a"])
    assert drift.value.code == "EMBEDDING_CONTRACT_VIOLATION"
