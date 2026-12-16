"""Fixed demonstration datasets.

The numbers are generated from this module so tests and the seeded workspace
describe the same population. Dates for projects are relative to an as-of date
supplied by the caller.
"""

from __future__ import annotations

from datetime import date, timedelta


STATIONS = {
    "DEL": "Delhi",
    "BOM": "Mumbai",
    "BLR": "Bengaluru",
    "HYD": "Hyderabad",
    "MAA": "Chennai",
    "CCU": "Kolkata",
    "GOI": "Goa",
    "PNQ": "Pune",
    "AMD": "Ahmedabad",
    "COK": "Kochi",
    "JAI": "Jaipur",
    "LKO": "Lucknow",
}

BASE_FLIGHTS = {
    "DEL": 4800,
    "BOM": 4500,
    "BLR": 3100,
    "HYD": 2600,
    "MAA": 2400,
    "CCU": 1800,
    "GOI": 900,
    "PNQ": 1100,
    "AMD": 1000,
    "COK": 1400,
    "JAI": 800,
    "LKO": 700,
}

NOVEMBER_FACTOR = {
    "DEL": 1.02,
    "BOM": 0.99,
    "BLR": 1.04,
    "HYD": 1.01,
    "MAA": 0.97,
    "CCU": 0.72,
    "GOI": 1.40,
    "PNQ": 1.15,
    "AMD": 0.82,
    "COK": 1.03,
    "JAI": 1.22,
    "LKO": 1.05,
}


def station_rows(period: str, factor: dict[str, float] | None = None) -> list[dict]:
    rows = []
    for code, base in BASE_FLIGHTS.items():
        flights = int(round(base * (factor or {}).get(code, 1)))
        rows.append(
            {
                "station": code,
                "city": STATIONS[code],
                "month": period,
                "flights_handled": flights,
                "on_time_departures": int(round(flights * 0.84)),
                "delayed_departures": int(round(flights * 0.12)),
                "baggage_mishandled": max(1, int(round(flights * 0.008))),
                "staff_hours": flights * 6,
                "incidents": max(1, int(round(flights * 0.002))),
            }
        )
    return rows


def october_station_rows() -> list[dict]:
    return station_rows("2026-10")


def november_station_rows() -> list[dict]:
    return station_rows("2026-11", NOVEMBER_FACTOR)


def expense_rows() -> list[dict]:
    """Amounts are INR. Categories are not stored; the finance engine infers them."""
    source = [
        ("2026-10-03", "BPCL", "ATF fuel uplift", 2400000, "2026-10"),
        ("2026-10-04", "Celebi", "Ground handling contract", 640000, "2026-10"),
        ("2026-10-06", "TajSATS", "Aircraft catering meals", 310000, "2026-10"),
        ("2026-10-08", "Helios payroll", "Station salary batch", 1800000, "2026-10"),
        ("2026-10-11", "AWS", "Software subscription", 42000, "2026-10"),
        ("2026-10-14", "City power", "Electricity utility bill", 28000, "2026-10"),
        ("2026-10-18", "AeroSpares", "Maintenance repair parts", 96000, "2026-10"),
        ("2026-10-21", "Mehta and Co", "Legal professional services retainer", 75000, "2026-10"),
        ("2026-11-03", "BPCL", "ATF fuel uplift", 2520000, "2026-11"),
        ("2026-11-04", "Celebi", "Ground handling contract", 655000, "2026-11"),
        ("2026-11-06", "TajSATS", "Aircraft catering meals", 298000, "2026-11"),
        ("2026-11-08", "Helios payroll", "Station salary batch", 1800000, "2026-11"),
        ("2026-11-12", "Northwind Hotels", "Executive offsite retreat travel", 850000, "2026-11"),
        ("2026-11-13", "AWS", "Software subscription", 42000, "2026-11"),
        ("2026-11-16", "City power", "Electricity utility bill", 31000, "2026-11"),
        ("2026-11-19", "AeroSpares", "Maintenance repair parts", 88000, "2026-11"),
        ("2026-11-22", "Mehta and Co", "Legal professional services retainer", 75000, "2026-11"),
        ("2026-11-25", "Unknown kiosk", "Counter miscellaneous", 12000, "2026-11"),
    ]
    return [
        {
            "date": txn_date,
            "vendor": vendor,
            "description": description,
            "amount": amount,
            "month": month,
            "department": "Operations",
        }
        for txn_date, vendor, description, amount, month in source
    ]


def project_rows(as_of: date) -> list[dict]:
    return [
        {
            "project": "Terminal B refit",
            "task": "Gate signage installation",
            "owner": "A. Desai",
            "status": "In progress",
            "start_date": (as_of - timedelta(days=40)).isoformat(),
            "due_date": (as_of - timedelta(days=6)).isoformat(),
            "percent_complete": 70,
            "priority": "High",
            "blocked": "No",
        },
        {
            "project": "Terminal B refit",
            "task": "Baggage belt inspection",
            "owner": "R. Khan",
            "status": "Blocked",
            "start_date": (as_of - timedelta(days=20)).isoformat(),
            "due_date": (as_of + timedelta(days=4)).isoformat(),
            "percent_complete": 35,
            "priority": "High",
            "blocked": "Yes",
        },
        {
            "project": "Crew rostering",
            "task": "Publish winter roster",
            "owner": "S. Iyer",
            "status": "In progress",
            "start_date": (as_of - timedelta(days=15)).isoformat(),
            "due_date": (as_of + timedelta(days=10)).isoformat(),
            "percent_complete": 80,
            "priority": "Medium",
            "blocked": "No",
        },
        {
            "project": "Crew rostering",
            "task": "Collect leave conflicts",
            "owner": "",
            "status": "Not started",
            "start_date": (as_of - timedelta(days=10)).isoformat(),
            "due_date": (as_of - timedelta(days=2)).isoformat(),
            "percent_complete": 0,
            "priority": "Medium",
            "blocked": "No",
        },
        {
            "project": "Safety audit",
            "task": "Close audit actions",
            "owner": "M. D'Souza",
            "status": "Completed",
            "start_date": (as_of - timedelta(days=30)).isoformat(),
            "due_date": (as_of - timedelta(days=3)).isoformat(),
            "percent_complete": 100,
            "priority": "High",
            "blocked": "No",
        },
        {
            "project": "Safety audit",
            "task": "Brief station managers",
            "owner": "M. D'Souza",
            "status": "In progress",
            "start_date": (as_of - timedelta(days=5)).isoformat(),
            "due_date": (as_of + timedelta(days=2)).isoformat(),
            "percent_complete": 40,
            "priority": "Low",
            "blocked": "No",
        },
    ]


def attendance_rows() -> list[dict]:
    rows = []
    pattern = {
        "EMP-101": (["present"] * 18) + ["absent", "absent", "absent", "late"],
        "EMP-102": ["present"] * 20 + ["late", "late"],
        "EMP-103": ["present"] * 16 + ["leave"] * 4 + ["late"] * 2,
        "EMP-104": ["present"] * 15 + ["absent"] * 5 + ["late"] * 2,
        "EMP-201": ["present"] * 21 + ["late"],
        "EMP-202": ["late"] * 4 + ["present"] * 18,
    }
    departments = {
        "EMP-101": "Ramp",
        "EMP-102": "Ramp",
        "EMP-103": "Passenger services",
        "EMP-104": "Passenger services",
        "EMP-201": "Security",
        "EMP-202": "Security",
    }
    day = date(2026, 11, 1)
    for employee_id, statuses in pattern.items():
        for offset, status in enumerate(statuses):
            rows.append(
                {
                    "employee_id": employee_id,
                    "department": departments[employee_id],
                    "date": (day + timedelta(days=offset)).isoformat(),
                    "status": status,
                    "hours": 0 if status in {"absent", "leave"} else 8,
                }
            )
    return rows


def sample_messages() -> list[dict]:
    return [
        {
            "message_id": "imported-1",
            "from": "accounts@aerospares.example",
            "to": "finance@helios.example",
            "subject": "Invoice AS-2041 is overdue",
            "date": "2026-11-18T09:12:00+00:00",
            "body": "Invoice AS-2041 for maintenance parts was due on 12 November. Please confirm the payment date.",
        },
        {
            "message_id": "imported-2",
            "from": "ops.director@helios.example",
            "to": "analyst@helios.example",
            "subject": "Need the November station report",
            "date": "2026-11-20T14:02:00+00:00",
            "body": "Please send the November operational summary before Friday, including stations with large volume changes.",
        },
        {
            "message_id": "imported-3",
            "from": "facilities@helios.example",
            "to": "analyst@helios.example",
            "subject": "Meeting: winter roster review",
            "date": "2026-11-21T08:30:00+00:00",
            "body": "Can we meet on Thursday at 11:00 to review the winter roster conflicts?",
        },
        {
            "message_id": "imported-4",
            "from": "news@industry.example",
            "to": "analyst@helios.example",
            "subject": "Weekly aviation newsletter",
            "date": "2026-11-22T06:00:00+00:00",
            "body": "This is a newsletter digest. Unsubscribe at the footer if you no longer want these updates.",
        },
    ]
