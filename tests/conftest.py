"""Shared fixtures: a tiny BTS-shaped monthly file built in memory (real column names)."""

from __future__ import annotations

import csv
import io
import zipfile
from pathlib import Path

import pytest

from aeroscope.config import load_config

ROOT = Path(__file__).resolve().parents[1]

# Real BTS header subset (order does not matter; extra BTS columns are ignored by the parser).
HEADER = ["Year", "FlightDate", "DayOfWeek", "Reporting_Airline", "Flight_Number_Reporting_Airline", "Tail_Number",
          "OriginAirportID", "Origin", "OriginCityName", "OriginState", "OriginStateName",
          "DestAirportID", "Dest", "DestCityName", "DestState", "DestStateName",
          "CRSDepTime", "DepTime", "DepDelay", "DepDel15", "TaxiOut", "TaxiIn", "CRSArrTime", "ArrTime", "ArrDelay",
          "ArrDel15", "Cancelled", "CancellationCode", "Diverted", "CRSElapsedTime", "ActualElapsedTime", "AirTime",
          "Distance", "CarrierDelay", "WeatherDelay", "NASDelay", "SecurityDelay", "LateAircraftDelay", "Div1Airport"]

BASE = {
    "Year": "2026", "FlightDate": "2026-09-10", "DayOfWeek": "4", "Reporting_Airline": "DL",
    "Flight_Number_Reporting_Airline": "1372", "Tail_Number": "N699DL",
    "OriginAirportID": "10397", "Origin": "ATL", "OriginCityName": "Atlanta, GA", "OriginState": "GA", "OriginStateName": "Georgia",
    "DestAirportID": "13204", "Dest": "MCO", "DestCityName": "Orlando, FL", "DestState": "FL", "DestStateName": "Florida",
    "CRSDepTime": "1400", "DepTime": "1357", "DepDelay": "-3.00", "DepDel15": "0.00", "TaxiOut": "14.00", "TaxiIn": "6.00",
    "CRSArrTime": "1538", "ArrTime": "1523", "ArrDelay": "-15.00", "ArrDel15": "0.00", "Cancelled": "0.00",
    "CancellationCode": "", "Diverted": "0.00", "CRSElapsedTime": "98.00", "ActualElapsedTime": "86.00", "AirTime": "66.00",
    "Distance": "404.00", "CarrierDelay": "", "WeatherDelay": "", "NASDelay": "", "SecurityDelay": "", "LateAircraftDelay": "",
    "Div1Airport": "",
}

DELAYED = {"Flight_Number_Reporting_Airline": "1373", "Origin": "MCO", "Dest": "ATL", "OriginAirportID": "13204",
           "DestAirportID": "10397", "OriginCityName": "Orlando, FL", "DestCityName": "Atlanta, GA",
           "CRSDepTime": "1640", "DepTime": "1641", "DepDelay": "1.00", "ArrDelay": "20.00", "ArrDel15": "1.00",
           "CarrierDelay": "0.00", "WeatherDelay": "0.00", "NASDelay": "20.00", "SecurityDelay": "0.00", "LateAircraftDelay": "0.00"}

CANCELLED = {"Flight_Number_Reporting_Airline": "200", "Reporting_Airline": "WN", "Tail_Number": "", "CRSDepTime": "0600",
             "DepTime": "", "DepDelay": "", "DepDel15": "", "TaxiOut": "", "TaxiIn": "", "ArrTime": "", "ArrDelay": "",
             "ArrDel15": "", "Cancelled": "1.00", "CancellationCode": "B", "ActualElapsedTime": "", "AirTime": ""}

ALLEGIANT = {"Reporting_Airline": "G4", "Flight_Number_Reporting_Airline": "55", "Tail_Number": "327NV"}


def row(**changes) -> dict:
    return {**BASE, **changes}


def make_zip(rows: list[dict], path: Path) -> Path:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=HEADER)
    w.writeheader()
    w.writerows(rows)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("On_Time_Reporting_Carrier_On_Time_Performance_(1987_present)_2026_9.csv", buf.getvalue())
        zf.writestr("readme.html", "<html></html>")
    return path


@pytest.fixture
def cfg():
    return load_config()


@pytest.fixture
def good_rows():
    return [row(), row(**DELAYED), row(**CANCELLED), row(**ALLEGIANT)]
