"""Pinned, non-promotional SPARK legal-address suffix-region recognition tests."""
from pathlib import Path
from esg_pipeline.geo_normalization import RegionReference
from esg_pipeline.spark_geo_completion import _postposed_region_prefix_matches


def _reference():
    return RegionReference.load(Path(__file__).resolve().parents[1] / "references" / "regions_current_20260930" / "regions_reference_v1.csv")


def test_known_postposed_variants_from_pinned_reference():
    ref=_reference()
    cases={
        "Башкортостан респ., г. Уфа, ул. Тестовая, д. 1":"02",
        "Татарстан респ., г. Казань":"16",
        "Пермский кр., г. Пермь":"59",
        "Краснодарский кр., г. Краснодар":"23",
        "Красноярский кр., г. Красноярск":"24",
        "Карелия респ., г. Петрозаводск":"10",
        "Крым респ., г. Симферополь":"91",
        "Мордовия респ., г. Саранск":"13",
        "Удмуртская респ., г. Ижевск":"18",
        "Хабаровский кр., г. Хабаровск":"27",
        "Ямало-Ненецкий а.окр., г. Салехард":"89",
        "Ямало-Ненецкий а.о., г. Салехард":"89",
        "Алтайский кр., г. Барнаул":"22",
        "Приморский кр., г. Владивосток":"25",
    }
    for address,code in cases.items():
        matches=_postposed_region_prefix_matches(ref,address)
        assert [m.region_code for m in matches]==[code],address


def test_no_loose_substring_or_invented_region():
    ref=_reference()
    for address in [
        "г. Уфа, ул. Башкортостан респ., д. 1",
        "Башкортостан респ. улица Тестовая, д. 1",
        "Неизвестный кр., г. Неизвестный",
        "",
    ]:
        assert _postposed_region_prefix_matches(ref,address)==[],address


def test_suffix_requires_pinned_known_region():
    assert [m.region_code for m in _postposed_region_prefix_matches(_reference(), "Алтай респ., г. Алтайск")]==["04"]
    ref=_reference()
    for addr in ["Карелия респ., г. Петрозаводск", "Краснодарский кр., г. Краснодар"]:
        found=_postposed_region_prefix_matches(ref,addr)
        assert len(found)==1
        assert ref.by_code[found[0].region_code] == found[0]
