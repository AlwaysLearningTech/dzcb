import pytest

import dzcb.brandmeister
import dzcb.model


@pytest.mark.parametrize(
    "dmrid,expected",
    (
        (3153, ("WA", "United States")),
        (31531, ("WA", "United States")),
        (3141, ("OR", "United States")),
        (3100, ("", "United States")),
        (3027, ("", "Canada")),
        (91, ("", "")),
        (9998, ("", "")),
    ),
)
def test_decode_location(dmrid, expected):
    assert dzcb.brandmeister.decode_location(dmrid) == expected


def test_talkgroup_metadata_remarks():
    meta = dzcb.brandmeister.TalkgroupMetadata(
        names={3153: "Washington - 10 Minute Limit", 3100: "USA Bridge"}
    )
    wa = dzcb.model.Talkgroup("Washington 1", 3153, dzcb.model.ContactType.GROUP, timeslot=1)
    assert meta(wa) == {
        "State": "WA",
        "Country": "United States",
        "Remarks": "BM: Washington - 10 Minute Limit",
    }
    same = dzcb.model.Talkgroup("USA Bridge", 3100, dzcb.model.ContactType.GROUP, timeslot=1)
    assert meta(same)["Remarks"] == ""
    unknown = dzcb.model.Talkgroup("Local 1", 3181, dzcb.model.ContactType.GROUP, timeslot=1)
    assert meta(unknown)["Remarks"] == ""


def test_offline_lookup_returns_empty(monkeypatch, tmp_path):
    import requests

    def fail(*args, **kwargs):
        raise requests.ConnectionError("offline")

    monkeypatch.setattr(dzcb.brandmeister.requests, "get", fail)
    assert dzcb.brandmeister.cached_talkgroup_names(cache_dir=tmp_path) == {}
