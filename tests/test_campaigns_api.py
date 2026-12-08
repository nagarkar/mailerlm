"""campaigns, templates, settings and images through the typed API on a throwaway workspace."""

import io
import re

import pytest
from PIL import Image

from mailerlm import api
from mailerlm.campaigns import repository
from mailerlm.campaigns.repository import CampaignsError
from mailerlm.errors import MailerlmError, NotFoundError


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    env_file = tmp_path / "env" / ".env"
    env_file.parent.mkdir()
    api.setup(env_file=env_file, workspace_pointer=str(tmp_path / "ws"))
    monkeypatch.setenv("MAILERLM_WORKSPACE", str(tmp_path / "ws"))
    api.settings_save("Ann", "ann@mail.example.com", "ann+b@example.com", "1 Main St")
    return tmp_path / "ws"


def png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (300, 100), "red").save(buffer, "PNG")
    return buffer.getvalue()


def test_create_from_a_starter_in_the_database_and_never_overwrite(workspace):
    api.lists_add("book-interest")
    assert api.campaigns_create("a", "update", dry_run=True)["dry_run"] is True
    assert api.campaigns_list()["campaigns"] == []
    api.campaigns_create("a", "update")
    campaign = api.campaigns_get("a")["campaign"]
    assert campaign["lists"] == ["book-interest"] and campaign["variables"] == {"book_title": ""}
    assert campaign["template"] == "Plain letter"
    with pytest.raises(MailerlmError, match="already exists"):
        api.campaigns_create("a", "update")
    with pytest.raises(MailerlmError, match="Choose one of"):
        api.campaigns_create("b", "nope")


def test_values_belong_to_the_campaign(workspace):
    api.campaigns_create("a", "update")
    api.campaigns_create("b", "update")
    api.campaigns_save("a", {"variables": {"book_title": "Book A"}})
    api.campaigns_save("b", {"variables": {"book_title": "Book B"}, "sender_name": "Bea"})
    assert api.campaigns_preview("a", write_files=False)["subject"] == "An update on Book A"
    assert api.campaigns_preview("b", write_files=False)["subject"] == "An update on Book B"
    assert "Bea" in api.campaigns_preview("b", write_files=False)["html"]
    assert "Ann" in api.campaigns_preview("a", write_files=False)["html"]


def test_reserved_and_malformed_value_names_are_rejected(workspace):
    api.campaigns_create("a", "update")
    for bad in ("first_name", "Bad Name", "1x"):
        with pytest.raises(MailerlmError, match="variable name"):
            api.campaigns_save("a", {"variables": {bad: "x"}})


def test_every_starter_renders_with_its_values_filled(workspace):
    api.lists_add("book-interest")
    for starter in api.campaigns_starters()["starters"]:
        api.campaigns_create(starter, starter)
        api.campaigns_save(
            starter, {"lists": ["book-interest"], "variables": {"book_title": "The Book"}}
        )
        board = api.campaigns_check(starter)
        assert board["problems"] == [], (starter, board["problems"])


def test_check_counts_only_subscribed_members_and_says_why_others_are_skipped(workspace):
    api.lists_add("book-interest")
    api.contacts_add(email="a@example.com", list_name="book-interest")
    api.contacts_add(email="b@example.com", list_name="book-interest")
    api.campaigns_create("u", "update")
    api.campaigns_save("u", {"variables": {"book_title": "T"}})
    assert api.campaigns_check("u")["would_reach"] == 0
    assert api.campaigns_check("u")["skipped"] == {"status imported": 2}
    api.campaigns_create("c", "confirmation")
    api.campaigns_save("c", {"lists": ["book-interest"], "variables": {"book_title": "T"}})
    assert api.campaigns_check("c")["would_reach"] == 2


def test_check_reports_a_campaign_with_no_list(workspace):
    api.campaigns_create("c", "confirmation")
    assert any("no list" in p for p in api.campaigns_check("c")["problems"])


def test_images_are_uploaded_to_the_campaign_and_appear_inline(workspace):
    api.campaigns_create("u", "update")
    api.campaigns_save(
        "u", {"body": "Hello\n\n![a red bar](bar.png)\n", "variables": {"book_title": "T"}}
    )
    with pytest.raises(MailerlmError, match="not uploaded"):
        api.campaigns_preview("u", write_files=False)
    api.campaigns_image_add("u", "bar.png", png())
    board = api.campaigns_preview("u", first_name="Ada", write_files=False)
    assert "data:image/" in board["html"] and board["inline_images"] == 1
    assert api.campaigns_get("u")["campaign"]["images"][0]["filename"] == "bar.png"
    assert api.campaigns_image_data("u", "bar.png")[1] == "image/png"
    api.campaigns_image_remove("u", "bar.png")
    assert api.campaigns_get("u")["campaign"]["images"] == []


@pytest.mark.parametrize("preview_kind", ["campaign", "draft"])
def test_preview_inlines_ten_images_without_corrupting_the_last_address(workspace, preview_kind):
    api.lists_add("book-interest")
    api.campaigns_create("u", "update")
    names = [f"picture{i}.png" for i in range(1, 11)]
    data = png()
    for name in names:
        api.campaigns_image_add("u", name, data)
    api.campaigns_save(
        "u",
        {
            "body": "\n\n".join(f"![red bar]({name})" for name in names),
            "variables": {"book_title": "T"},
        },
    )
    if preview_kind == "draft":
        api.contacts_add(
            email="ada@example.com", list_name="book-interest", confirm_reason="known personally"
        )
        contact = api.drafts_make("u")["added"][0]["contact"]
        board = api.drafts_preview("u", contact)
    else:
        board = api.campaigns_preview("u", write_files=False)
    sources = re.findall(r'src="([^"]+)"', board["html"])
    assert len(sources) == 10
    assert sources[0].startswith("data:image/png;base64,")
    assert sources == [sources[0]] * 10


def test_a_bad_image_or_name_is_rejected(workspace):
    api.campaigns_create("u", "update")
    with pytest.raises(MailerlmError, match="not an image"):
        api.campaigns_image_add("u", "x.png", b"hello")
    with pytest.raises(MailerlmError, match="image name"):
        api.campaigns_image_add("u", "../x.png", png())


def test_duplicate_and_delete(workspace):
    api.campaigns_create("a", "update")
    api.campaigns_image_add("a", "bar.png", png())
    api.campaigns_duplicate("a", "b")
    assert api.campaigns_get("b")["campaign"]["images"][0]["filename"] == "bar.png"
    api.campaigns_delete("a")
    assert [c["name"] for c in api.campaigns_list()["campaigns"]] == ["b"]
    assert api.campaigns_image_data("b", "bar.png") is not None
    with pytest.raises(NotFoundError):
        api.campaigns_get("a")


@pytest.mark.parametrize("new_name", [" copy", "copy ", " copy "])
def test_duplicate_trims_the_name_and_keeps_the_template_and_images(new_name):
    from pathlib import Path

    from mailerlm import store

    connection = store.initialize(Path(":memory:"))
    try:
        repository.ensure_default_template(connection)
        repository.template_duplicate(connection, "Plain letter", "Custom")
        repository.campaign_create(connection, "original", {"subject": "News", "body": "Hello."})
        repository.campaign_save(connection, "original", {"template": "Custom"})
        data = png()
        repository.image_add(connection, "original", "bar.png", data)

        repository.campaign_duplicate(connection, "original", new_name)

        copy = repository.campaign_get(connection, "copy")
        original = repository.campaign_get(connection, "original")
        for field in ("subject", "body", "template", "images"):
            assert copy[field] == original[field]
        assert repository.image_bytes(connection, "copy", "bar.png") == data
    finally:
        connection.close()


def test_templates_are_editable_duplicable_and_the_built_in_resets(workspace):
    name = "Plain letter"
    template = api.templates_get(name)["template"]
    api.templates_draft_save(name, template["html"].replace("#f6f6f4", "#ffffff"), template["text"])
    api.templates_publish(name)
    assert "#ffffff" in api.templates_get(name)["template"]["html"]
    api.templates_reset(name)
    assert "#f6f6f4" in api.templates_get(name)["template"]["html"]
    api.templates_duplicate(name, "Mine")
    api.campaigns_create("a", "update")
    api.campaigns_save("a", {"template": "Mine"})
    with pytest.raises(MailerlmError, match="use this template"):
        api.templates_delete("Mine")
    api.campaigns_save("a", {"template": name})
    api.templates_delete("Mine")
    with pytest.raises(MailerlmError, match="built-in"):
        api.templates_delete(name)


@pytest.mark.parametrize("footer_somewhere", [False, True])
def test_sender_problems_preserve_required_fields_and_footer_exception(footer_somewhere):
    sender = {
        "sender_name": "Ann",
        "sender_address": "ann@mail.example.com",
        "reply_to": "ann+b@example.com",
        "postal_address": "1 Main St",
    }
    assert api._sender_problems(sender, footer_somewhere) == []
    postal_problem = "no postal address set (Settings, or this campaign's Sender section)"
    sender["postal_address"] = ""
    assert api._sender_problems(sender, footer_somewhere) == (
        [postal_problem] if footer_somewhere else []
    )
    expected = [
        "no sender name set (Settings, or this campaign's Sender section)",
        "no sender address set (Settings, or this campaign's Sender section)",
        "no reply-to address set (Settings, or this campaign's Sender section)",
    ]
    if footer_somewhere:
        expected.append(postal_problem)
    assert api._sender_problems(dict.fromkeys(sender, ""), footer_somewhere) == expected


def test_settings_round_trip(workspace):
    assert api.settings_get()["settings"]["postal_address"] == "1 Main St"
    with pytest.raises(CampaignsError, match="unknown setting"):
        with api._transaction() as connection:
            repository.settings_set(connection, {"bogus": "x"})


def test_overview_requires_the_sender_address_to_report_complete_defaults(workspace):
    settings = api.settings_get()["settings"]
    assert api.overview()["sender_set"] is True

    api.settings_save(**{**settings, "sender_address": ""})
    assert api.settings_get()["settings"]["sender_address"] == ""
    assert api.overview()["sender_set"] is False

    api.settings_save(**settings)
    assert api.overview()["sender_set"] is True


def test_a_missing_thing_is_not_found(workspace):
    with pytest.raises(NotFoundError):
        api.campaigns_get("ghost")
    with pytest.raises(NotFoundError):
        api.contacts_tag("ghost@example.com", "x")
    with pytest.raises(NotFoundError):
        api.templates_get("ghost")


def test_a_template_previews_around_a_sample_letter_without_any_campaign(workspace):
    template = api.templates_get("Plain letter")["template"]
    out = api.templates_preview(template["html"], template["text"])
    assert (
        "sample letter" in out["html"] and "<table" in out["html"] and "Hi Friend," in out["text"]
    )
    with pytest.raises(MailerlmError, match="template"):
        api.templates_preview("{{ body_html | safe }}{{ nope }}", "{{ body_text }}")


OWNER_LINE = (
    "I've assumed it's okay to send you these notes. If you'd rather not receive emails from me, "
    "just reply and let me know, and I'll stop."
)


def test_a_new_workspace_keeps_the_reply_unsubscribe_line(workspace):
    line = api.settings_get()["settings"]["unsubscribe_line"]
    assert line == repository.DEFAULT_UNSUBSCRIBE_LINE
    assert "reply" in line.lower()
    api.campaigns_create("a", "update")
    assert line in api.campaigns_preview("a", write_files=False)["text"]


def test_the_opt_out_line_is_a_sender_default_a_campaign_can_override(workspace):
    api.settings_save("Ann", "ann@mail.example.com", "ann+b@example.com", "1 Main St", OWNER_LINE)
    assert api.settings_get()["settings"]["unsubscribe_line"] == OWNER_LINE
    api.campaigns_create("a", "update")
    text = api.campaigns_preview("a", write_files=False)["text"]
    assert OWNER_LINE in text and "UNSUBSCRIBE" not in text
    own = "Reply 'stop' and I will stop writing."
    api.campaigns_save("a", {"unsubscribe_line": own})
    assert api.campaigns_get("a")["campaign"]["unsubscribe_line"] == own
    assert own in api.campaigns_preview("a", write_files=False)["text"]
    api.campaigns_duplicate("a", "b")
    assert api.campaigns_get("b")["campaign"]["unsubscribe_line"] == own
    api.campaigns_save("a", {"unsubscribe_line": ""})
    assert OWNER_LINE in api.campaigns_preview("a", write_files=False)["text"]


def test_an_empty_setting_falls_back_to_the_default_line(workspace):
    api.settings_save("Ann", "ann@mail.example.com", "ann+b@example.com", "1 Main St", "")
    assert api.settings_get()["settings"]["unsubscribe_line"] == repository.DEFAULT_UNSUBSCRIBE_LINE


def test_a_campaign_whose_opt_out_line_does_not_say_reply_is_flagged_by_check(workspace):
    api.lists_add("book-interest")
    api.campaigns_create("a", "update")
    api.campaigns_save("a", {"unsubscribe_line": "Click to leave."})
    assert any("opt-out line" in p for p in api.campaigns_check("a")["problems"])
