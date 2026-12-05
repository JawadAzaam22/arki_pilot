import json

import pytest

from data_hub.build import load_yield_input, yield_arithmetic_mismatches
from data_hub.ingest import ingest_csv
from tests.fixtures.local_data import requires_local_yield_data


def test_csv_ingestion_preserves_provenance_and_flags_missing_values(tmp_path):
    source = tmp_path / "observations.csv"
    source.write_text("date,province,crop,rain,unit\n2024-01-01,Hasakah,wheat,12,mm\n2024-01-02,Hasakah,wheat,,mm\n", encoding="utf-8")
    mapping = {"observed_at": "date", "geography": "province", "crop": "crop",
               "variable": "rain", "value": "rain", "unit": "unit", "spatial_level": "province"}
    result = ingest_csv(source, tmp_path / "out", dataset="rainfall_test", source="test-source", mapping=mapping,
                        source_url="https://example.invalid/data")
    assert result["canonical_rows"] == 2
    assert result["issue_count"] == 2
    record = json.loads((tmp_path / "out/rainfall_test.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert record["source"] == "test-source" and record["raw_sha256"]
    assert record["value"] == 12.0


def test_strict_mode_writes_no_output_when_invalid(tmp_path):
    source = tmp_path / "observations.csv"
    source.write_text("date,place,var,val,unit\n,,rain,,mm\n", encoding="utf-8")
    mapping = {"observed_at": "date", "geography": "place", "variable": "var", "value": "val", "unit": "unit"}
    with pytest.raises(ValueError):
        ingest_csv(source, tmp_path / "out", dataset="bad", source="test", mapping=mapping, strict=True)
    assert not (tmp_path / "out/bad.jsonl").exists()


@pytest.mark.integration
@requires_local_yield_data
def test_yield_arithmetic_mismatches_remain_flagged_for_review():
    rows = yield_arithmetic_mismatches(load_yield_input())
    keys = {(row["year"], row["gov"], row["crop"], row["regime"]) for row in rows}
    assert len(rows) == 7
    assert (2015, "hama", "cotton", "ir") in keys
    assert all(row["action"] == "retained; flagged for source review" for row in rows)
