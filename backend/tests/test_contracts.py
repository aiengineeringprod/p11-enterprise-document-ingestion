import pytest
from pydantic import ValidationError

from app.contracts import (
    Classification,
    DocumentSubmission,
    Principal,
    SearchRequest,
    at_most,
    max_classification,
    within_clearance,
)


def submission(**changes):
    base = {
        "tenant_id": "lab",
        "caller_id": "engineer",
        "purpose": "Load the handbook",
        "text": "Some policy text.",
    }
    return {**base, **changes}


def test_clearance_is_ordered_and_boundary_inclusive():
    assert at_most(Classification.INTERNAL) == ["public", "internal"]
    assert within_clearance("confidential", Classification.CONFIDENTIAL) is True
    assert within_clearance("restricted", Classification.CONFIDENTIAL) is False


def test_effective_classification_takes_the_most_sensitive_value():
    assert max_classification(Classification.PUBLIC, None) is Classification.PUBLIC
    assert (
        max_classification(Classification.PUBLIC, Classification.RESTRICTED)
        is Classification.RESTRICTED
    )
    assert max_classification() is Classification.PUBLIC


def test_principal_rejects_unknown_role_and_extra_fields():
    with pytest.raises(ValidationError):
        Principal(tenant_id="lab", caller_id="a", role="admin")
    with pytest.raises(ValidationError):
        Principal(tenant_id="lab", caller_id="a", role="reader", clearance="restricted")


def test_submission_purpose_boundary_is_five_characters():
    assert DocumentSubmission(**submission(purpose="abcde")).purpose == "abcde"
    with pytest.raises(ValidationError):
        DocumentSubmission(**submission(purpose="abcd"))


def test_submission_text_length_boundary():
    limit = 512 * 1024
    assert len(DocumentSubmission(**submission(text="a" * limit)).text) == limit
    with pytest.raises(ValidationError):
        DocumentSubmission(**submission(text="a" * (limit + 1)))


def test_submission_rejects_empty_nul_and_extra_fields():
    with pytest.raises(ValidationError):
        DocumentSubmission(**submission(text=""))
    with pytest.raises(ValidationError):
        DocumentSubmission(**submission(text="abc\x00def"))
    with pytest.raises(ValidationError):
        DocumentSubmission(**submission(tenant_override="other"))


def test_submission_rejects_unsafe_tenant_identifier():
    with pytest.raises(ValidationError):
        DocumentSubmission(**submission(tenant_id="lab; drop table"))


@pytest.mark.parametrize(("top_k", "valid"), [(0, False), (1, True), (10, True), (11, False)])
def test_search_top_k_boundaries(top_k, valid):
    if valid:
        assert SearchRequest(query="leave policy", top_k=top_k).top_k == top_k
    else:
        with pytest.raises(ValidationError):
            SearchRequest(query="leave policy", top_k=top_k)


def test_search_query_minimum_length():
    with pytest.raises(ValidationError):
        SearchRequest(query="ab")
