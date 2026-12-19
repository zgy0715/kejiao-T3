import pytest

from kg_pipeline.contracts import validate_record


def test_preview_requires_the_original_file_and_one_based_page():
    preview = {
        "schema_version": "1.0", "record_type": "Asset", "course_id": "ds",
        "asset_id": "asset:ds:preview", "asset_kind": "preview",
        "parent_asset_id": "asset:ds:deck", "page_no": 1,
        "local_path": "local/one.png", "media_type": "image/png",
        "content_hash": "a" * 64, "available": True,
    }
    assert validate_record(preview).page_no == 1
    for change in ({"page_no": 0}, {"page_no": True}, {"schema_version": "2.0"},
                   {"parent_asset_id": None}, {"parent_asset_id": "asset:db:deck"},
                   {"asset_id": "chunk:ds:preview"}, {"typo": 1}):
        with pytest.raises(ValueError):
            validate_record(preview | change)
