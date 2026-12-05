import pytest

from services.validation import UploadError, read_dataframe, validate_dataframe

RULES = {"mandatory_fields": ["plant_id", "month", "fuel_type", "generation_mwh"],
         "types": {"month": "month", "generation_mwh": "number", "contact_email": "email"},
         "ranges": {"plant_load_factor": {"min": 0, "max": 100}},
         "allowed": {"fuel_type": ["Coal", "Gas", "Solar"]}}


def check(csv_text):
    return validate_dataframe(read_dataframe(csv_text.encode(), "x.csv"), RULES)


def test_valid_file_passes():
    s = check("Plant ID,Month,Fuel Type,Generation MWh\nP1,2026-09,Coal,100.5\nP2,2026-09,gas,20\n")
    assert s.is_valid and s.records_read == 2


def test_missing_and_format_errors_counted_with_file_row_numbers():
    s = check("plant_id,month,fuel_type,generation_mwh,plant_load_factor,contact_email\n"
              "P1,2026-09,Coal,10,50,a@b.in\n"
              ",2026-09,Gas,10,50,a@b.in\n"          # row 3: plant_id missing
              "P3,Sept,Solar,abc,150,bad\n")           # row 4: month, number, range, email
    assert s.missing_fields == 1
    assert s.format_errors == 4
    assert {i["row"] for i in s.issues} == {3, 4}


def test_missing_mandatory_column():
    s = check("plant_id,month\nP1,2026-09\n")
    assert set(s.missing_columns) == {"fuel_type", "generation_mwh"}
    assert not s.is_valid


@pytest.mark.parametrize("data,name", [(b"", "a.csv"), (b"a,b\n", "a.csv"), (b"junk", "a.xlsx"),
                                       (b"[1,2]", "a.json"), (b"x", "a.exe"), (b"\x00\x01", "a.csv")])
def test_bad_files_raise_friendly_error(data, name):
    with pytest.raises(UploadError):
        read_dataframe(data, name)


def test_json_records_supported():
    df = read_dataframe(b'{"records": [{"plant_id": "P1", "month": "2026-09", "fuel_type": "Coal", "generation_mwh": 5}]}', "a.json")
    assert validate_dataframe(df, RULES).is_valid
