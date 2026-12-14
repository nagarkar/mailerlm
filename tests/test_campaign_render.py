"""front matter (starters) and rendering: tables, images, raw HTML left out, footer, values."""

import io
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from PIL import Image

from mailerlm.campaigns import frontmatter, render, repository

FRAME_HTML = "<html><body>{{ body_html | safe }}<footer>{{ unsubscribe_line }} {{ sender_name }}, {{ postal_address }}</footer></body></html>"
FRAME_TEXT = (
    "{{ body_text }}\n--\n{{ unsubscribe_line }}\n{{ sender_name }}, {{ postal_address }}\n"
)

BODY = """Hi {{ first_name }}, about {{ book_title }}.

| A | B |
|---|---|
| 1 | 2 |

![cover](cover.png)

<script>alert(1)</script>

A [link](https://example.com/x) here.
"""


def png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (800, 400), "navy").save(buffer, "PNG")
    return buffer.getvalue()


def email(body=BODY, **overrides):
    arguments = dict(
        subject="Hello {{ book_title }}",
        body=body,
        preview_text="",
        frame_html=FRAME_HTML,
        frame_text=FRAME_TEXT,
        variables={"book_title": "The Book"},
        sender_name="Ann",
        postal_address="1 Main St",
        reply_to="ann+book@example.com",
        unsubscribe_line="If you'd rather not hear from me, just reply and say so.",
        resolve_image=lambda name: png() if name == "cover.png" else None,
        image_budget_bytes=100 * 1024,
    )
    arguments.update(overrides)
    return render.render(**arguments)


def test_starter_front_matter_is_parsed_and_validated():
    campaign = frontmatter.parse('---\nsubject: "S"\nlists: [a]\ntags: [t]\n---\nbody here')
    assert campaign.lists == ("a",) and campaign.tags == ("t",) and campaign.body == "body here"
    assert campaign.track_clicks is False and campaign.kind == "campaign"


@pytest.mark.parametrize(
    "text, message",
    [
        ("no front matter", "must start with"),
        ("---\nsubject: x\n", "not closed"),
        ("---\nlists: [a]\n---\nbody", "needs a 'subject'"),
        ("---\nsubject: x\nbogus: 1\n---\nb", "unknown front matter key 'bogus'"),
        ("---\nsubject: x\nkind: weird\n---\nb", "'kind' must be"),
        ("---\nsubject: x\ntrack_clicks: yes please\n---\nb", "true or false"),
    ],
)
def test_bad_front_matter_names_the_problem(text, message):
    with pytest.raises(frontmatter.CampaignFileError, match=message):
        frontmatter.parse(text)


def test_the_email_has_a_table_an_inline_image_a_footer_and_no_raw_html():
    result = email()
    assert result.subject == "Hello The Book"
    assert "<table" in result.html and "<th" in result.html
    assert 'src="cid:image1"' in result.html and result.images[0].content_id == "image1"
    assert "<script>" not in result.html and "&lt;script&gt;" in result.html
    assert "1 Main St" in result.html and "just reply and say so." in result.text
    assert "Hi there, about The Book." in result.text and "A | B" in result.text
    assert "link (https://example.com/x)" in result.text
    assert result.unsubscribe_mailto == "mailto:ann+book@example.com?subject=unsubscribe"


@pytest.mark.parametrize(
    "body, expected",
    [
        ("Text **bold** and `code`.\nNext  \nLast.", "Text bold and code.\nNext\nLast."),
        ("![cover](cover.png) ![](cover.png)", "[cover] [image]"),
        (
            "| [A](https://example.com/a) | B |\n|---|---|\n| `one` | *two* |",
            "A (https://example.com/a) | B\none | two",
        ),
        (
            "[first\nsecond](https://example.com/x)",
            "first\nsecond (https://example.com/x)",
        ),
    ],
)
def test_plain_text_preserves_inline_content(body, expected):
    result = email(body, frame_text="{{ body_text }}")
    assert result.text == expected


@pytest.mark.parametrize("first_url", ["https://example.com/news", "https://example.com"])
def test_plain_text_keeps_each_links_destination(first_url):
    result = email(
        f"[article]({first_url}) and [home](https://example.com).",
        frame_text="{{ body_text }}",
    )
    assert result.text == f"article ({first_url}) and home (https://example.com)."


@pytest.mark.parametrize(
    "body",
    ["<https://example.com>", "[https://example.com](https://example.com)"],
)
def test_plain_text_does_not_repeat_a_links_visible_url(body):
    result = email(body, frame_text="{{ body_text }}")
    assert result.text == "https://example.com"


@pytest.mark.parametrize("start", [0, 4, 12])
def test_plain_text_keeps_the_ordered_lists_start_number(start):
    result = email(
        f"{start}. First item\n{start + 1}. Second item\n",
        frame_text="{{ body_text }}",
    )
    assert f'start="{start}"' in result.html
    assert result.text.splitlines() == [f"{start}. First item", f"{start + 1}. Second item"]


@pytest.mark.parametrize(
    "body",
    [
        "```\n    first()\n    second()\n```",
        "        first()\n        second()\n",
    ],
)
def test_plain_text_preserves_indentation_when_the_letter_starts_with_code(body):
    result = email(body, frame_text="{{ body_text }}")
    assert "    first()\n    second()\n</code>" in result.html
    assert result.text == "    first()\n    second()"


@pytest.mark.parametrize("first, second", [("1.", "2."), ("9.", "10."), ("-", "-")])
def test_plain_text_list_continuations_do_not_gain_extra_markers(first, second):
    indent = " " * (len(first) + 1)
    result = email(
        f"{first} First paragraph.\n\n{indent}More detail.\n\n{second} Next item.",
        frame_text="{{ body_text }}",
    )

    assert result.html.count("<li ") == 2
    assert result.text.splitlines() == [
        f"{first} First paragraph.",
        f"{indent}More detail.",
        f"{second} Next item.",
    ]


@pytest.mark.parametrize(
    "reply_to",
    ["ann%20book@example.com", "ann?book@example.com", "ann#book@example.com"],
)
def test_unsubscribe_links_preserve_reserved_characters_in_the_mailbox(reply_to):
    result = email("Hello.", reply_to=reply_to)
    link = urlsplit(result.unsubscribe_mailto)

    assert link.scheme == "mailto"
    assert unquote(link.path) == reply_to
    assert parse_qs(link.query) == {"subject": ["unsubscribe"]}
    assert link.fragment == ""


def test_missing_postal_address_and_empty_values_warn():
    result = email(postal_address="", variables={"book_title": ""})
    assert any("postal address" in w for w in result.warnings)
    assert any("'book_title' is empty" in w for w in result.warnings)


def test_a_web_image_or_an_unknown_image_is_rejected():
    with pytest.raises(render.RenderError, match="web address"):
        email("![x](https://example.com/a.png)")
    with pytest.raises(render.RenderError, match="not uploaded"):
        email("![x](gone.png)")


def test_an_unknown_value_is_an_error():
    with pytest.raises(render.RenderError, match="unknown value"):
        email("Hi {{ nope }}")


def test_a_broken_template_is_an_error_not_a_crash():
    with pytest.raises(render.RenderError, match="template"):
        email(frame_html="{{ body_html | safe }} {{ undefined_thing }}")


def test_missing_alt_text_warns():
    assert any("alt text" in w for w in email("![](cover.png)").warnings)


def test_inline_images_preserve_occurrence_order_and_warning_order():
    source = png()
    result = email(
        "![second](b.png) ![](a.png) ![again](b.png)",
        resolve_image={"a.png": source, "b.png": source}.get,
        variables={"book_title": ""},
        frame_text="{{ body_text }}",
    )

    assert [(image.content_id, image.filename) for image in result.images] == [
        ("image1", "image1.png"),
        ("image2", "image2.png"),
    ]
    assert result.html.count('src="cid:image1"') == 2
    assert result.html.count('src="cid:image2"') == 1
    assert result.html.index('src="cid:image1"') < result.html.index('src="cid:image2"')
    assert result.html.rindex('src="cid:image1"') > result.html.index('src="cid:image2"')
    assert result.html.count('width="600" height="300"') == 3
    assert result.text == "[second] [image] [again]"
    assert result.warnings == ("the value 'book_title' is empty", "image 'a.png' has no alt text")


def test_reusing_an_animated_image_does_not_reduce_its_attachment_budget():
    frames = [Image.new("RGB", (50, 50), color).convert("P") for color in ("red", "blue")]
    buffer = io.BytesIO()
    frames[0].save(buffer, "GIF", save_all=True, append_images=frames[1:], duration=100, loop=0)
    source = buffer.getvalue()
    arguments = {
        "resolve_image": lambda name: source if name == "motion.gif" else None,
        "image_budget_bytes": len(source),
    }
    single = email("![animation](motion.gif)", **arguments)
    assert single.images[0].mime == "image/gif"
    assert single.images[0].data == source

    repeated = email("![animation](motion.gif)\n\n![again](motion.gif)", **arguments)

    assert len(repeated.images) == 1
    assert repeated.images == single.images
    assert repeated.html.count('src="cid:image1"') == 2
    assert sum(len(image.data) for image in repeated.images) <= len(source)


def test_a_template_must_keep_the_place_for_the_letter():
    import sqlite3

    connection = sqlite3.connect(":memory:")
    with pytest.raises(repository.CampaignsError, match="body_html"):
        repository.template_save(connection, "x", "<html></html>", "{{ body_text }}")


def test_the_opt_out_line_is_rendered_as_given_in_both_versions():
    line = "I've assumed it's okay to send you these notes. Reply and I'll stop."
    result = email(unsubscribe_line=line)
    assert line in result.text
    assert "I&#39;ve assumed it&#39;s okay" in result.html
    assert not any("opt-out line" in w for w in result.warnings)


@pytest.mark.parametrize("line", ["", "   ", "Click here to leave the list."])
def test_an_opt_out_line_that_is_empty_or_does_not_say_reply_warns(line):
    result = email(unsubscribe_line=line)
    assert any("opt-out line" in w and "reply" in w for w in result.warnings)
