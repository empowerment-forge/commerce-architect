from io import BytesIO

from PIL import Image
from rest_framework.exceptions import ValidationError

from catalog.media import verify_product_image
from media_storage.errors import MediaError

from .models import MAX_GRAPHIC_BYTES


def normalize_graphic(upload):
    try:
        if not 0 < upload.size <= MAX_GRAPHIC_BYTES:
            raise ValueError
        source = upload.read(MAX_GRAPHIC_BYTES + 1)
        with Image.open(BytesIO(source), formats=["PNG", "JPEG"]) as image:
            if max(image.size) > 2_000:
                raise ValueError
            verify_product_image(source)
            mode = "RGBA" if image.format == "PNG" else "RGB"
            # Rebuild from pixels only so ICC, EXIF and ancillary chunks are discarded.
            pixels = image.convert(mode)
            raster = Image.frombytes(mode, pixels.size, pixels.tobytes())
            output = BytesIO()
            raster.save(output, format="PNG" if mode == "RGBA" else "JPEG")
        if output.tell() > MAX_GRAPHIC_BYTES:
            raise ValueError
        return output.getvalue()
    except (MediaError, OSError, ValueError, Image.DecompressionBombError):
        raise ValidationError({"graphic": ["Upload one PNG or JPEG up to 2 MiB and 2,000 pixels per side."]}) from None
