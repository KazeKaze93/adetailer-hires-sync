"""Patch txt2img ✨ upscale to reuse the selected image's expanded prompts.

Hooks modules.txt2img.txt2img_upscale_function so Gradio's already-bound
wrapper still picks up the fix (it calls the function by name at runtime).
"""
from __future__ import annotations

import json
import logging
import sys
from contextlib import closing
from pathlib import Path

from modules import script_callbacks
from modules.infotext_utils import image_from_url_text, parse_generation_parameters
from modules.ui import plaintext_to_html
from PIL import Image

_EXT_ROOT = Path(__file__).resolve().parent.parent
if str(_EXT_ROOT) not in sys.path:
    sys.path.insert(0, str(_EXT_ROOT))

from prompt_resolve import parse_gallery_indices, prepare_upscale_args  # noqa: E402

logger = logging.getLogger(__name__)

_PATCHED = False
_ORIG = None


def _keep_gallery_item(item):
    """Carry an untouched gallery entry into the new gallery.

    Newer reForge hands the gallery over as (PIL image, caption) tuples and ships
    modules.txt2img._preserve_gallery_item for them; older Gradio builds pass
    {"name": ...} dicts, which get the 1x1 placeholder that points at the saved file.
    """
    import modules.txt2img as txt2img

    helper = getattr(txt2img, "_preserve_gallery_item", None)
    if helper is not None:
        return helper(item)

    src = item[0] if isinstance(item, (tuple, list)) else item
    name = src.get("name") if isinstance(src, dict) else getattr(src, "already_saved_as", None)
    if not name:
        return item
    fake_image = Image.new(mode="RGB", size=(1, 1))
    fake_image.already_saved_as = name.rsplit("?", 1)[0]
    return fake_image


def _run_upscale_with_resolved(
    id_task,
    request,
    gallery,
    gallery_index,
    generation_info,
    args,
    resolved,
):
    """Same control flow as modules.txt2img.txt2img_upscale_function, with fixed prompts/seeds."""
    import modules.processing as processing
    import modules.scripts
    import modules.shared as shared
    import modules.txt2img as txt2img

    assert len(gallery) > 0, "No image to upscale"
    assert 0 <= gallery_index < len(gallery), f"Bad image index: {gallery_index}"

    p = txt2img.txt2img_create_processing(id_task, request, *args, force_enable_hr=True)
    p.batch_size = 1
    p.n_iter = 1
    p.txt2img_upscale = True

    geninfo = json.loads(generation_info) if isinstance(generation_info, str) else dict(generation_info)

    image_info = gallery[gallery_index] if 0 <= gallery_index < len(gallery) else gallery[0]
    p.firstpass_image = image_from_url_text(image_info)

    if resolved is not None:
        p.seed = resolved.seed
        p.subseed = resolved.subseed
        # Keep p.prompt / all_prompts aligned for ADetailer blank ad_prompt inheritance.
        p.prompt = resolved.prompt
        p.negative_prompt = resolved.negative_prompt
    else:
        parameters = parse_generation_parameters(geninfo.get("infotexts")[gallery_index], [])
        p.seed = parameters.get("Seed", -1)
        p.subseed = parameters.get("Variation seed", -1)

    p.override_settings["save_images_before_highres_fix"] = False

    with closing(p):
        processed = modules.scripts.scripts_txt2img.run(p, *p.script_args)
        if processed is None:
            processed = processing.process_images(p)

    shared.total_tqdm.clear()

    new_gallery = []
    for i, image in enumerate(gallery):
        if i == gallery_index:
            if shared.opts.hires_button_gallery_inset:
                new_gallery.append(_keep_gallery_item(image))
                geninfo["infotexts"][gallery_index + 1 : gallery_index + 1] = processed.infotexts
            else:
                geninfo["infotexts"][gallery_index : gallery_index + 1] = processed.infotexts
            new_gallery.extend(processed.images)
        else:
            new_gallery.append(_keep_gallery_item(image))

    return (
        new_gallery,
        json.dumps(geninfo),
        plaintext_to_html(processed.info),
        plaintext_to_html(processed.comments, classname="comments"),
    )


def _normalize_gallery_index(gallery_index, generation_info, gallery_len: int) -> int:
    """Mirror reForge (2026-12) txt2img_upscale_function: Gradio may pass the index as str; -1 = first image."""
    index = int(gallery_index)
    if index < 0:
        try:
            geninfo = json.loads(generation_info) if isinstance(generation_info, str) else dict(generation_info or {})
            first = int(geninfo.get("index_of_first_image", 0))
        except (TypeError, ValueError):
            first = 0
        index = first if 0 <= first < gallery_len else 0
    return index


def _run_upscale_queue(id_task, request, gallery, indices, generation_info, args):
    """✨ on several selected images in one request, one after another on the server.

    The browser used to click ✨ once per image, and a hidden tab stops sending
    those clicks; here the whole selection runs without the page.
    """
    import modules.shared as shared

    gallery = list(gallery or [])
    try:
        geninfo = json.loads(generation_info) if isinstance(generation_info, str) else dict(generation_info or {})
        first = int(geninfo.get("index_of_first_image", 0))
    except (TypeError, ValueError):
        first = 0
    # Slots before index_of_first_image are the grid / control images: never upscaled.
    indices = [i for i in indices if first <= i < len(gallery)]
    assert indices, "No selected image to upscale"

    shared.state.job_count = len(indices)
    current_gallery = gallery
    current_info = generation_info
    html_info = ""
    html_comments = ""
    offset = 0
    done = 0
    for original_index in indices:
        if shared.state.interrupted:
            break
        if shared.state.skipped:
            shared.state.skipped = False
        position = original_index + offset
        # Prompts and seeds come from the batch as generated: index = original slot.
        new_args, resolved = prepare_upscale_args(generation_info, original_index, args)
        if resolved is None:
            logger.warning(
                "[adetailer-hires-sync] no expanded prompt for gallery index %d; "
                "using the prompt field and the image's infotext seed",
                original_index,
            )
        before = len(current_gallery)
        current_gallery, current_info, html_info, html_comments = _run_upscale_with_resolved(
            id_task, request, current_gallery, position, current_info, new_args, resolved
        )
        # Later slots move by however much the gallery grew (results inserted
        # after the original, or replacing it).
        offset += len(current_gallery) - before
        done += 1
        logger.info("[adetailer-hires-sync] ✨ queue: %d of %d done (gallery index %d)", done, len(indices), original_index)

    return current_gallery, current_info, html_info, html_comments


def _patched_txt2img_upscale_function(id_task, request, gallery, gallery_index, generation_info, *args):
    indices = parse_gallery_indices(gallery_index)
    if indices is not None and len(indices) > 1:
        return _run_upscale_queue(id_task, request, gallery, indices, generation_info, args)

    gallery_index = _normalize_gallery_index(gallery_index, generation_info, len(gallery or []))
    new_args, resolved = prepare_upscale_args(generation_info, gallery_index, args)
    if resolved is None:
        logger.warning(
            "[adetailer-hires-sync] generation_info missing/empty or gallery index "
            "out of range (gallery_index=%r); using stock txt2img_upscale behaviour "
            "(prompt field may still contain wildcards).",
            gallery_index,
        )
        return _ORIG(id_task, request, gallery, gallery_index, generation_info, *args)

    logger.info(
        "[adetailer-hires-sync] ✨ using expanded prompt from generation_info "
        "all_prompts[%d] (len=%d); seed=%s subseed=%s",
        resolved.prompt_index,
        len(resolved.prompt),
        resolved.seed,
        resolved.subseed,
    )
    return _run_upscale_with_resolved(
        id_task, request, gallery, gallery_index, generation_info, new_args, resolved
    )


def apply_patch() -> bool:
    global _PATCHED, _ORIG
    if _PATCHED:
        return True
    try:
        import modules.txt2img as txt2img
    except Exception:
        logger.exception("[adetailer-hires-sync] cannot import modules.txt2img")
        return False

    _ORIG = txt2img.txt2img_upscale_function
    txt2img.txt2img_upscale_function = _patched_txt2img_upscale_function
    _PATCHED = True
    logger.info("[adetailer-hires-sync] patched txt2img_upscale_function for expanded prompts")
    return True


def on_app_started(demo, app):
    apply_patch()


# Patch as early as possible (script import) and again after UI start.
apply_patch()
script_callbacks.on_app_started(on_app_started)
