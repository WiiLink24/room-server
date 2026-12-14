import io
import os
import pathlib
from typing import Union

import flask
from PIL import ImageFile, Image
from flask import send_from_directory, redirect
from wtforms import FileField
from room import s3
import config


class Asset(object):
    """Asset allows easy manipulation of an asset type on disk."""

    # The base asset directory used throughout this server.
    base_asset_dir = pathlib.Path("./assets")

    # The directory for this type of asset within the base folder.
    asset_dir: pathlib.Path

    # The filename of this asset within its directory.
    asset_name: str

    s3_tag: str

    always_save = False

    def asset_path(self) -> pathlib.Path:
        """The full path to this asset."""
        return self.asset_dir / self.asset_name

    def s3_path(self) -> str:
        return self.s3_tag + "/" + self.asset_name

    def ensure_exists(self):
        """Creates the parent directories for this asset."""
        self.asset_dir.mkdir(parents=True, exist_ok=True)

    # Override the width and height if this asset is an image.
    # Tuple is (width, height)
    dimensions: tuple[int, int] = (0, 0)

    def encode(self, in_bytes: Union[bytes, FileField]):
        """Encodes an image to a format suitable for the Wii."""
        if isinstance(in_bytes, FileField):
            content = in_bytes.data.read()
        else:
            content = in_bytes

        self.ensure_exists()

        ImageFile.LOAD_TRUNCATED_IMAGES = True
        im = Image.open(io.BytesIO(content))

        # Convert image to RGB
        if im.mode != "RGB":
            im = im.convert("RGB")

        im = im.resize(self.dimensions)

        # Max image size is observed to be 100KiB
        img = jpeg_under(im, 100 * 1024)
        if s3:
            self.upload_to_s3(img)
            if self.always_save:
                with open(self.asset_path(), "wb") as f:
                    f.write(img)
        else:
            with open(self.asset_path(), "wb") as f:
                f.write(img)

    def delete(self):
        if s3:
            self.remove_from_s3()
        else:
            os.remove(self.asset_path())

    def send_file(self) -> flask.Response:
        """Wraps around Flask's send_from_directory method."""
        return send_from_directory(self.asset_dir, self.asset_name)

    def upload_to_s3(self, im: bytes):
        # I don't know why we have to convert the BytesIO object to bytes then back, but if we don't it will upload
        # nothing.
        s3.upload_fileobj(
            io.BytesIO(im),
            config.r2_bucket_name,
            self.s3_path(),
            ExtraArgs={"ContentType": "image/jpeg"},
        )

    def remove_from_s3(self):
        s3.delete_object(Bucket=config.r2_bucket_name, Key=self.s3_path())


def jpeg_under(im: Image.Image, max_size: int) -> bytes:
    """Takes an Image.Image object, and returns the largest possible jpeg under the specified max_size."""
    min_quality = 1
    max_quality = 95
    best = None

    # Binary search to find the best possible quality
    while min_quality <= max_quality:
        quality = (min_quality + max_quality) // 2
        buffer = io.BytesIO()
        im.save(
            buffer,
            "jpeg",
            quality=quality,
            subsampling="4:2:0",
            progressive=False,
            optimize=True,
        )
        if buffer.tell() > max_size:
            max_quality = quality - 1
        else:
            best = buffer.getvalue()
            min_quality = quality + 1

    if not best:
        raise ValueError("Unable to fit beneath max size.")

    return best
