"""Prepare oriented, bounded vision images without changing the source files."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

register_heif_opener()


@contextmanager
def prepared_photo_attachments(attachments):
    with TemporaryDirectory(prefix="SchoolPhotoImport-") as directory:
        prepared = []
        for index, attachment in enumerate(attachments):
            path = Path(attachment["path"])
            output = Path(directory) / f"photo-{index + 1}.jpg"
            try:
                with Image.open(path) as source:
                    source.seek(0)
                    oriented = ImageOps.exif_transpose(source)
                    oriented.thumbnail((3200, 3200), Image.Resampling.LANCZOS)
                    if oriented.mode in {"RGBA", "LA"} or "transparency" in oriented.info:
                        rgba = oriented.convert("RGBA")
                        image = Image.new("RGB", rgba.size, "white")
                        image.paste(rgba, mask=rgba.getchannel("A"))
                    else:
                        image = oriented.convert("RGB")
                    image.save(output, "JPEG", quality=94)
            except (OSError, ValueError, Image.DecompressionBombError) as exc:
                raise ValueError(f"Δεν διαβάζεται η φωτογραφία «{path.name}».") from exc
            prepared.append({"path": str(output)})
        yield prepared
