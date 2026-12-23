from io import BytesIO

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from apps.stations.models.service_models import validate_image_or_svg

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"></svg>'


def raster_file(fmt, name):
    buffer = BytesIO()
    mode = "P" if fmt == "GIF" else "RGB"
    Image.new(mode, (8, 8)).save(buffer, format=fmt)
    return SimpleUploadedFile(name, buffer.getvalue())


class TestValidateImageOrSvg:
    @pytest.mark.parametrize(
        "fmt, name",
        [("JPEG", "icon.jpg"), ("PNG", "icon.png")],
    )
    def test_allowed_raster_image_success(self, fmt, name):
        file = raster_file(fmt, name)

        validate_image_or_svg(file)

        assert file.tell() == 0

    def test_mpo_phone_photo_success(self):
        buffer = BytesIO()
        Image.new("RGB", (8, 8)).save(
            buffer,
            format="MPO",
            save_all=True,
            append_images=[Image.new("RGB", (8, 8))],
        )

        validate_image_or_svg(SimpleUploadedFile("photo.jpg", buffer.getvalue()))

    def test_raster_image_named_like_anything_success(self):
        validate_image_or_svg(raster_file("PNG", "icon.bin"))

    def test_svg_success(self):
        validate_image_or_svg(SimpleUploadedFile("icon.svg", SVG))

    def test_file_position_is_restored_success(self):
        file = raster_file("PNG", "icon.png")
        file.seek(3)

        validate_image_or_svg(file)

        assert file.tell() == 3

    @pytest.mark.parametrize(
        "content, name",
        [
            (b"not an image at all", "icon.png"),
            (b"", "icon.png"),
            (SVG, "icon.png"),
        ],
    )
    def test_non_image_fail(self, content, name):
        with pytest.raises(ValidationError):
            validate_image_or_svg(SimpleUploadedFile(name, content))

    @pytest.mark.parametrize("fmt, name", [("GIF", "icon.gif"), ("BMP", "icon.bmp")])
    def test_disallowed_raster_format_fail(self, fmt, name):
        with pytest.raises(ValidationError):
            validate_image_or_svg(raster_file(fmt, name))

    def test_decompression_bomb_fail(self, monkeypatch):
        monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 10)

        with pytest.raises(ValidationError):
            validate_image_or_svg(raster_file("PNG", "icon.png"))
