from esg_pipeline.dadata_evidence import parse_dadata_payload


def payload(address):
    return {"suggestions":[{"data":{"inn":"1234567890","address":address}}]}


def test_nested_dadata_response_coordinates():
    d=parse_dadata_payload(payload({"value":"test","data":{"geo_lat":44.4867157,"geo_lon":34.1405451}}))
    assert d["lat_dadata"]=="44.4867157" and d["lon_dadata"]=="34.1405451"


def test_top_level_legacy_coordinates_preserved():
    d=parse_dadata_payload(payload({"geo_lat":"55.0","geo_lon":"37.1","data":{"geo_lat":"44.0","geo_lon":"35.0"}}))
    assert (d["lat_dadata"],d["lon_dadata"]) == ("55.0","37.1")


def test_explicit_zero_pair_preserved():
    d=parse_dadata_payload(payload({"data":{"geo_lat":0,"geo_lon":0}}))
    assert (d["lat_dadata"],d["lon_dadata"]) == ("0","0")


def test_missing_and_partial_pairs_never_cross_levels():
    d=parse_dadata_payload(payload({"geo_lat":"55","data":{"geo_lon":"37"}}))
    assert (d["lat_dadata"],d["lon_dadata"]) == ("55","")
    d=parse_dadata_payload(payload({"data":{}}))
    assert (d["lat_dadata"],d["lon_dadata"]) == ("","")
