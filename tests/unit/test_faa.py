"""FAA registry parsing. Fixture rows use the real MASTER/ACFTREF headers with made-up values."""

import zipfile

import pandas as pd
import pytest

from aeroscope.errors import BadFileError
from aeroscope.faa import read_registry, registry_date

MASTER_HDR = ("N-NUMBER,SERIAL NUMBER,MFR MDL CODE,ENG MFR MDL,YEAR MFR,TYPE REGISTRANT,NAME,STREET,STREET2,CITY,STATE,"
              "ZIP CODE,REGION,COUNTY,COUNTRY,LAST ACTION DATE,CERT ISSUE DATE,CERTIFICATION,TYPE AIRCRAFT,TYPE ENGINE,"
              "STATUS CODE,MODE S CODE,FRACT OWNER,AIR WORTH DATE,OTHER NAMES(1),OTHER NAMES(2),OTHER NAMES(3),"
              "OTHER NAMES(4),OTHER NAMES(5),EXPIRATION DATE,UNIQUE ID,KIT MFR,KIT MODEL,MODE S CODE HEX,")


def master_row(n, code, year, name="JANE PRIVATE OWNER", street="12 EXAMPLE LANE"):
    vals = [n, "SN1", code, "", year, "1", name, street, "", "SOMEWHERE", "ZZ", "00000", "", "", "US", "20260101",
            "20200101", "", "5", "5", "V", "", "", "20200102", "", "", "", "", "", "20290101", "1", "", "", "A1B2C3", ""]
    return ",".join(vals)


ACFTREF = ("CODE,MFR,MODEL,TYPE-ACFT,TYPE-ENG,AC-CAT,BUILD-CERT-IND,NO-ENG,NO-SEATS,AC-WEIGHT,SPEED,TC-DATA-SHEET,TC-DATA-HOLDER,\n"
           "1384001,BOEING                        ,737-8               ,5,5,1,0,02,189,CLASS 3,0000,,,\n")


def make_registry(path, rows):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("MASTER.txt", "﻿" + MASTER_HDR + "\n" + "\n".join(rows) + "\n")
        zf.writestr("ACFTREF.txt", "﻿" + ACFTREF)
    return path


def test_read_registry_allow_list(tmp_path):
    p = make_registry(tmp_path / "r.zip", [master_row("8701Q", "1384001", "2019"), master_row("12AB  ", "9999999", "1890")])
    df = read_registry(p)
    a = df.set_index("tail_number").loc["N8701Q"]
    assert (a.manufacturer, a.model, a.num_seats, a.num_engines, a.year_mfr) == ("BOEING", "737-8", 189, 2, 2019)
    assert a.aircraft_type == "Fixed wing multi engine" and a.engine_type == "Turbo-fan" and a.mode_s_hex == "A1B2C3"
    b = df.set_index("tail_number").loc["N12AB"]
    assert pd.isna(b.manufacturer)  # unknown model code -> no reference data, not guessed
    assert pd.isna(b.year_mfr)  # implausible year (1890) dropped
    # Privacy: nothing identifying an owner is carried into the output.
    flat = df.astype(str).to_string()
    assert "JANE PRIVATE OWNER" not in flat and "EXAMPLE LANE" not in flat and "SOMEWHERE" not in flat
    assert not {"NAME", "STREET", "CITY", "ZIP CODE"} & set(df.columns)


def test_registry_date_and_bad_files(tmp_path):
    p = make_registry(tmp_path / "r.zip", [master_row("1", "1384001", "2010")])
    assert registry_date(p).year >= 2026
    bad = tmp_path / "bad.zip"
    bad.write_text("<html>403 Forbidden</html>")
    with pytest.raises(BadFileError):
        read_registry(bad)
    with zipfile.ZipFile(tmp_path / "nomaster.zip", "w") as zf:
        zf.writestr("ACFTREF.txt", ACFTREF)
    with pytest.raises(BadFileError, match="MASTER"):
        read_registry(tmp_path / "nomaster.zip")
