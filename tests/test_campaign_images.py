"""images: resize, convert and compress for email; cached by content."""

import io
import os
import random

import pytest
from PIL import Image

from mailerlm.campaigns import images


def photo(width=2400, height=1600):
    """A smooth, photo-like picture: small random noise scaled up."""
    random.seed(1)
    small = Image.new("RGB", (40, 30))
    small.putdata(
        [
            (random.randint(0, 255), random.randint(0, 255), random.randint(0, 255))
            for _ in range(1200)
        ]
    )
    return small.resize((width, height), Image.Resampling.BICUBIC)


def encode(image, fmt, **kwargs):
    buffer = io.BytesIO()
    image.save(buffer, fmt, **kwargs)
    return buffer.getvalue()


def test_a_large_photo_becomes_a_small_jpeg_displayed_at_600():
    prepared = images.prepare(encode(photo(), "PNG"), 60 * 1024)
    assert prepared.mime == "image/jpeg" and len(prepared.data) <= 60 * 1024
    assert prepared.display_width == 600 and prepared.display_height == 400
    assert Image.open(io.BytesIO(prepared.data)).width <= images.MAX_FILE_WIDTH


def test_line_art_stays_png():
    art = Image.new("RGB", (400, 200), "white")
    for x in range(400):
        art.putpixel((x, 100), (0, 0, 0))
    prepared = images.prepare(encode(art, "PNG"), 50 * 1024)
    assert prepared.mime == "image/png" and prepared.display_width == 400


def test_a_cmyk_jpeg_with_few_colors_can_be_prepared_as_png():
    source = encode(Image.new("CMYK", (400, 200), (255, 0, 0, 0)), "JPEG")
    with Image.open(io.BytesIO(source)) as original:
        assert original.mode == "CMYK"
        expected = original.convert("RGB").tobytes()

    prepared = images.prepare(source, 50 * 1024)

    assert prepared.mime == "image/png"
    assert len(prepared.data) <= 50 * 1024
    assert (prepared.display_width, prepared.display_height) == (400, 200)
    with Image.open(io.BytesIO(prepared.data)) as result:
        assert result.format == "PNG"
        assert result.size == (400, 200)
        assert result.convert("RGB").tobytes() == expected


def test_transparency_keeps_png():
    prepared = images.prepare(
        encode(Image.new("RGBA", (100, 100), (255, 0, 0, 80)), "PNG"), 50 * 1024
    )
    assert prepared.mime == "image/png"


def test_webp_is_converted_to_a_format_clients_render():
    prepared = images.prepare(encode(photo(800, 600), "WEBP"), 60 * 1024)
    assert prepared.mime in ("image/jpeg", "image/png")


def test_an_animated_gif_that_fits_is_kept():
    frames = [Image.new("RGB", (50, 50), c).convert("P") for c in ("red", "blue")]
    data = encode(frames[0], "GIF", save_all=True, append_images=frames[1:], duration=100, loop=0)
    assert images.prepare(data, 50 * 1024).mime == "image/gif"


def test_an_oversized_animated_gif_uses_its_first_frame_as_png():
    first = Image.new("RGB", (128, 128))
    first.putdata([(x * 2, y * 2, (x + y) % 256) for y in range(128) for x in range(128)])
    first = first.quantize(256)
    source = encode(
        first,
        "GIF",
        save_all=True,
        append_images=[first.transpose(Image.Transpose.FLIP_LEFT_RIGHT)],
        duration=100,
        loop=0,
    )
    budget = len(source) - 1
    with Image.open(io.BytesIO(source)) as original:
        assert original.n_frames == 2
        expected = original.convert("RGB").tobytes()
        assert len(encode(original, "PNG")) <= budget

    prepared = images.prepare(source, budget)

    assert prepared.mime == "image/png"
    assert prepared.extension == "png"
    assert len(prepared.data) <= budget
    with Image.open(io.BytesIO(prepared.data)) as result:
        assert result.format == "PNG"
        assert result.size == (128, 128)
        assert result.convert("RGB").tobytes() == expected


@pytest.mark.parametrize("width", [1200, 1600, 2400])
def test_a_one_pixel_high_separator_keeps_a_positive_height(width):
    source = encode(Image.new("RGB", (width, 1), "navy"), "PNG")

    prepared = images.prepare(source, 100 * 1024)

    assert prepared.display_width == 600
    assert prepared.display_height == 1
    with Image.open(io.BytesIO(prepared.data)) as result:
        assert result.height == 1
        assert result.width <= images.MAX_FILE_WIDTH


def test_a_thin_animated_gif_keeps_a_positive_display_height():
    frames = [Image.new("RGB", (1600, 1), color).convert("P") for color in ("red", "blue")]
    source = encode(frames[0], "GIF", save_all=True, append_images=frames[1:], duration=100, loop=0)

    prepared = images.prepare(source, 100 * 1024)

    assert prepared.mime == "image/gif"
    assert prepared.display_height == 1


def test_a_file_that_is_not_an_image_is_an_error_without_the_content():
    with pytest.raises(images.ImageTooLarge, match="not an image"):
        images.prepare(b"hello", 1000)


def test_an_impossible_budget_names_the_budget():
    noise = Image.frombytes("RGB", (400, 400), os.urandom(400 * 400 * 3))
    with pytest.raises(images.ImageTooLarge, match="500 bytes"):
        images.prepare(encode(noise, "PNG"), 500)


def test_the_same_bytes_and_budget_are_prepared_once():
    data = encode(photo(800, 600), "PNG")
    assert images.prepare_cached(data, 60 * 1024) is images.prepare_cached(data, 60 * 1024)
