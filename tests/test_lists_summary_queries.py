"""Check list-summary results and query counts using isolated SQLite tables."""

import sqlite3
from contextlib import closing

import pytest

from mailerlm.contacts.repository import lists_summary


@pytest.fixture
def connection():
    with closing(sqlite3.connect(":memory:")) as database:
        database.executescript(
            "CREATE TABLE mailing_list (id INTEGER PRIMARY KEY, name TEXT UNIQUE, "
            "sender_name TEXT, sender_address TEXT, is_test INTEGER, show_footer INTEGER);"
            "CREATE TABLE membership (contact_id INTEGER, list_id INTEGER, status TEXT, "
            "PRIMARY KEY (contact_id, list_id));"
        )
        yield database


@pytest.mark.parametrize("extra_lists", [0, 20])
def test_list_summaries_preserve_results_with_two_queries(connection, extra_lists):
    connection.executemany(
        "INSERT INTO mailing_list VALUES (?, ?, ?, ?, ?, ?)",
        [
            (1, "Zulu", "Author", None, 1, 0),
            (2, "Alpha", "", "alpha@example.com", 0, 1),
            (3, "Empty", None, None, 0, 1),
        ]
        + [(4 + i, f"Extra {i:02}", None, None, 0, 1) for i in reversed(range(extra_lists))],
    )
    connection.executemany(
        "INSERT INTO membership VALUES (?, ?, ?)",
        [
            (1, 1, "imported"),
            (1, 2, "subscribed"),
            (2, 2, "subscribed"),
            (3, 2, "pending"),
            (4, 2, "suppressed"),
            (5, 2, "unsubscribed"),
            (6, 2, "imported"),
        ],
    )
    statements = []
    connection.set_trace_callback(statements.append)
    try:
        result = lists_summary(connection)
    finally:
        connection.set_trace_callback(None)
    empty = {
        "name": "Empty",
        "test": False,
        "show_footer": True,
        "members": 0,
        "by_status": {},
        "sender_name": "",
        "sender_address": "",
        "sender_override": False,
    }
    assert result == [
        {
            **empty,
            "name": "Alpha",
            "members": 6,
            "by_status": {
                "imported": 1,
                "pending": 1,
                "subscribed": 2,
                "suppressed": 1,
                "unsubscribed": 1,
            },
            "sender_address": "alpha@example.com",
            "sender_override": True,
        },
        empty,
        *[{**empty, "name": f"Extra {i:02}"} for i in range(extra_lists)],
        {
            **empty,
            "name": "Zulu",
            "test": True,
            "show_footer": False,
            "members": 1,
            "by_status": {"imported": 1},
            "sender_name": "Author",
            "sender_override": True,
        },
    ]
    assert list(result[0]["by_status"]) == [
        "imported",
        "pending",
        "subscribed",
        "suppressed",
        "unsubscribed",
    ]
    assert len(statements) == 2


def test_no_lists_needs_only_one_query(connection):
    statements = []
    connection.set_trace_callback(statements.append)
    try:
        assert lists_summary(connection) == []
    finally:
        connection.set_trace_callback(None)
    assert len(statements) == 1
