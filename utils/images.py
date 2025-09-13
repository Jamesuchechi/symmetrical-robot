from PIL import Image
import os

def make_thumbnail(src_path, dest_path, size=(1200, 800)):
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    with Image.open(src_path) as im:
        im.thumbnail(size)
        im.save(dest_path, optimize=True, quality=85)
