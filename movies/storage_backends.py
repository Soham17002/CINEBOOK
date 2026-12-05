"""Cloudinary-backed Django storage with backwards compatibility for local media."""

from io import BytesIO
from pathlib import PurePosixPath
from urllib.request import urlopen

import cloudinary
import cloudinary.uploader
import cloudinary.utils

from django.conf import settings
from django.core.files import File
from django.core.files.storage import FileSystemStorage, Storage
from django.utils.deconstruct import deconstructible


@deconstructible
class CloudinaryMediaStorage(Storage):
    """Store new uploads in Cloudinary and safely read legacy local media files.

    Existing database rows may contain paths such as ``tickets/2026/12/a.pdf``.
    Those names are not Cloudinary public IDs. Until the migration command
    regenerates them, read/URL/delete operations fall back to MEDIA_ROOT.
    """

    IMAGE_EXTENSIONS = {
        "png", "jpg", "jpeg", "webp", "gif", "bmp", "tif", "tiff", "svg", "avif"
    }

    def __init__(self):
        self.local_storage = FileSystemStorage(
            location=settings.MEDIA_ROOT,
            base_url=settings.MEDIA_URL,
        )
        cloudinary.config(
            cloud_name=settings.CLOUDINARY_CLOUD_NAME,
            api_key=settings.CLOUDINARY_API_KEY,
            api_secret=settings.CLOUDINARY_API_SECRET,
            secure=True,
        )

    @staticmethod
    def _is_cloudinary_name(name):
        return str(name).startswith(("image:", "raw:"))

    @staticmethod
    def _parts(name):
        kind, separator, public_id = str(name).partition(":")
        if not separator or kind not in {"image", "raw"} or not public_id:
            raise ValueError(f"Invalid Cloudinary media key: {name}")
        return kind, public_id

    def _save(self, name, content):
        name = str(name).replace("\\", "/").lstrip("/")
        extension = PurePosixPath(name).suffix.lower().lstrip(".")
        resource_type = "image" if extension in self.IMAGE_EXTENSIONS else "raw"

        public_id = (
            str(PurePosixPath(name).with_suffix("") )
            if resource_type == "image"
            else name
        )

        if hasattr(content, "seek"):
            content.seek(0)

        options = {
            "public_id": public_id,
            "resource_type": resource_type,
            "overwrite": True,
            "unique_filename": False,
            "use_filename": False,
        }
        if resource_type == "image" and extension:
            options["format"] = extension

        result = cloudinary.uploader.upload(content, **options)
        return f"{resource_type}:{result['public_id']}"

    def _open(self, name, mode="rb"):
        if not self._is_cloudinary_name(name):
            return self.local_storage.open(name, mode)
        if mode not in ("rb", "r"):
            raise ValueError("Cloudinary media is read-only through this handle")
        with urlopen(self.url(name), timeout=30) as response:
            return File(BytesIO(response.read()), name=str(name))

    def url(self, name):
        if str(name).startswith(("https://", "http://")):
            return str(name)
        if not self._is_cloudinary_name(name):
            return self.local_storage.url(name)

        resource_type, public_id = self._parts(name)
        if resource_type == "raw":
            return cloudinary.utils.cloudinary_url(
                public_id, resource_type="raw", secure=True
            )[0]

        extension = PurePosixPath(public_id).suffix.lower().lstrip(".")
        if extension:
            public_id = str(PurePosixPath(public_id).with_suffix(""))
        return cloudinary.utils.cloudinary_url(
            public_id,
            resource_type="image",
            secure=True,
            format=extension or None,
        )[0]

    def exists(self, name):
        if not self._is_cloudinary_name(name):
            return self.local_storage.exists(name)
        # get_available_name() intentionally allows deterministic overwrite.
        return False

    def get_available_name(self, name, max_length=None):
        return name

    def delete(self, name):
        if not name:
            return
        if not self._is_cloudinary_name(name):
            self.local_storage.delete(name)
            return
        resource_type, public_id = self._parts(name)
        cloudinary.uploader.destroy(public_id, resource_type=resource_type)
