"""Reply history survives deletion of its associated contact."""

import sqlite3

from mailerlm.inbox.schema import MIGRATION


def test_deleting_a_contact_preserves_reply_history():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        # Only the contact key is needed to exercise the inbox's deletion rule.
        connection.execute("CREATE TABLE contact (id INTEGER PRIMARY KEY)")
        connection.executemany("INSERT INTO contact VALUES (?)", [(1,), (2,)])
        connection.executescript(MIGRATION)
        stamp = "2026-01-01T00:00:00"
        for contact_id in (1, 2):
            connection.execute(
                "INSERT INTO reply (gmail_id, thread_id, contact_id, from_email, subject, "
                "received_at, body, our_excerpt, decision, decided_by, changes, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    f"message-{contact_id}",
                    f"thread-{contact_id}",
                    contact_id,
                    f"reader{contact_id}@example.com",
                    "Re: Keep in touch?",
                    stamp,
                    "Yes please!",
                    "Reply yes to confirm.",
                    "confirmed",
                    "owner",
                    '[{"list_id": 1, "previous": "pending", "new": "subscribed"}]',
                    stamp,
                ),
            )
        expected = [dict(row) for row in connection.execute("SELECT * FROM reply ORDER BY id")]
        assert [row["contact_id"] for row in expected] == [1, 2]
        expected[0]["contact_id"] = None

        connection.execute("DELETE FROM contact WHERE id = 1")

        assert [
            dict(row) for row in connection.execute("SELECT * FROM reply ORDER BY id")
        ] == expected
        assert [row[0] for row in connection.execute("SELECT id FROM contact")] == [2]
    finally:
        connection.close()
