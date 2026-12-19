import pytest

from kg_pipeline.contracts import validate_bundle, validate_record


def test_retry_never_becomes_a_vote_or_overwrites_an_accepted_attempt(samples):
    decision, request, attempt = (samples[k] for k in ("Decision", "Request", "Attempt"))
    retry = attempt | {"attempt_id": "attempt:ds:2", "error": "timeout", "response_ref": None}
    validate_bundle([request, decision, attempt, retry])
    for bad in (request | {"accepted_attempt_id": retry["attempt_id"]},
                request | {"accepted_attempt_id": None},
                request | {"object_key": "other"}, request | {"stage": "extraction"}):
        with pytest.raises(ValueError):
            validate_bundle([bad, decision, attempt, retry])
    for change in ({"cache_hit": True}, {"request_id": "request:ds:other"}, {"response_ref": None}):
        with pytest.raises(ValueError):
            validate_bundle([request, decision, attempt | change])
    with pytest.raises(ValueError):
        validate_record(decision | {"votes": decision["votes"] * 2})
    with pytest.raises(ValueError):
        validate_record(decision | {"verdict": "support"})
    with pytest.raises(ValueError):
        validate_record(attempt | {"started_at": "not-a-time"})
    with pytest.raises(ValueError):
        validate_record(attempt | {"finished_at": "2020-05-12T00:00:00Z"})
