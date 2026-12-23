"""Cut a character out of a finished render: a transparent PNG next to it (VN sprites).

Credits: rembg, MIT (github.com/danielgatis/rembg); isnet-anime model, Apache-2.0
(github.com/SkyTNT/anime-segmentation); BiRefNet model (github.com/ZhengPeng7/BiRefNet).
Needs rembg and both model files.
"""
import logging
from pathlib import Path, PurePosixPath

from PIL import Image

log = logging.getLogger(__name__)

ANIME_MODEL = 'isnet-anime'
GENERAL_MODEL = 'birefnet-general'


def pick_model(recipe):
    """isnet-anime for the Anima family, birefnet-general for every other family."""
    family = recipe.get('family')
    return ANIME_MODEL if isinstance(family, str) and family.casefold() == 'anima' else GENERAL_MODEL


def cut_out(output_dir, name, model):
    """Write `<stem>_cut.png` (RGBA) next to `name` and return its output-relative posix name.
    An existing cut file is returned as is. One rembg session per call, freed after use (8 GB card)."""
    cut_name = PurePosixPath(name).with_name(PurePosixPath(name).stem + '_cut.png').as_posix()
    target = Path(output_dir)/cut_name
    if target.is_file():
        return cut_name
    from rembg import new_session, remove
    session = new_session(model)
    try:
        with Image.open(Path(output_dir)/name) as source:
            cut = remove(source.convert('RGB'), session=session)
    finally:
        del session
    temporary = target.with_name(target.name + '.tmp')
    try:
        cut.convert('RGBA').save(temporary, format='PNG')
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return cut_name
