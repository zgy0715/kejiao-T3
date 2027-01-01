import json


def test_release_read_cache_holds_all_current_releases(tmp_path):
    from kg_pipeline.contracts import stable_id
    from kg_pipeline.portal.release import _checked, read

    _checked.cache_clear()
    try:
        ids = []
        for number in range(10):
            release = {"course_id": "ds", "purpose": "trial", "number": number}
            rid = stable_id("release", "ds", [release, {}])
            path = tmp_path / (rid.split(":")[-1] + ".json")
            path.write_text(json.dumps({"release": {**release, "release_id": rid}},
                                       ensure_ascii=False), encoding="utf-8")
            ids.append(rid)
        for rid in ids:
            read(tmp_path, rid)
        first = _checked.cache_info()
        for rid in ids:
            read(tmp_path, rid)
        second = _checked.cache_info()
        assert first.misses == 10 and second.misses == 10
        assert second.hits == 10
    finally:
        _checked.cache_clear()
