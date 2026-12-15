# adetailer-hires-sync

A lightweight extension for **SD WebUI Forge / reForge** that automatically enables [ADetailer](https://github.com/Bing-su/adetailer) when you trigger a post-process hires fix on an already-generated image, then disables it once generation completes.

## Problem

Running ADetailer on every generation is expensive — it adds a full inpaint pass even when you don't need it. But clicking ✨ (hires fix post-process) without ADetailer means faces won't be corrected at the final resolution. Manually toggling the checkbox each time is friction.

## Solution

This extension hooks into the ✨ hires fix button and manages the ADetailer checkbox automatically:

1. You click ✨ on a finished image.
2. If ADetailer is **off** — the extension enables it and remembers it did so.
3. Generation runs (hires pass + ADetailer inpaint).
4. When generation completes — ADetailer is automatically turned back off (only if the extension enabled it for this run).
5. If ADetailer was already **on** when you clicked ✨ — it is left on and not touched on completion.

### Batch gallery: pick images for hires + ADetailer

After each batch, the script injects small circular checkboxes (**class `adhc-sel`**) on **txt2img** thumbnail buttons inside the gallery strip (not the main preview viewer):

- Thumbnails are resolved under `#txt2img_gallery`: container `.thumbnails` or `[class*='thumbnails']`, then `button` elements that contain an `<img>`.
- Buttons whose `id` or any ancestor `id` up to `#txt2img_gallery` contains `selected` or `preview` (case-insensitive) are skipped — avoids the large viewer slot.

**✨ behavior:**

- **No checkboxes ticked**, or **only one thumbnail** in the strip — same as above (single hires pass on whatever is currently selected).
- **One or more checkboxes ticked** and **two or more thumbnails** — enables ADetailer if needed and sends **one** ✨ request carrying all ticked indices (`"1,2,3"` in place of the single gallery index). The server runs hires on them one after another and returns the whole gallery at once, so the queue keeps going when the browser tab is hidden or covered (Chrome stops a hidden tab from sending per-image clicks). Grid/control slots are skipped, Interrupt stops the rest of the queue, Skip skips only the current image. After the run, injected checkboxes are removed and the selection list resets.

During active generation (`#txt2img_interrupt` visible), gallery `MutationObserver` updates do not touch the DOM (debounced reinjection otherwise).

## Installation

**Via URL:**

1. Open **Extensions -> Install from URL**
2. Paste: `https://github.com/KazeKaze93/adetailer-hires-sync.git`
3. Click **Install**, then **Apply and restart UI**

**Manual:**

Clone or download this repo into your `extensions/` folder, then restart the WebUI.

## Requirements

- SD WebUI Forge or reForge (tested on reForge by Panchovix)
- [ADetailer](https://github.com/Bing-su/adetailer) extension installed and configured

## How it works

Frontend (`javascript/adetailer_hires_sync.js`, ES5): manages the ADetailer checkbox around `#txt2img_upscale` (✨), gallery multi-select (ticked indices go to the server in one ✨ request via a wrapper around `submit_txt2img_upscale`), and completion via `#txt2img_interrupt`.

Backend (`scripts/adetailer_hires_sync.py` + `prompt_resolve.py`): runs a multi-index ✨ request as a server-side queue (each image with its own expanded prompt and seed), and patches `modules.txt2img.txt2img_upscale_function` so the second pass uses the selected image's expanded `all_prompts[k]` / `all_negative_prompts[k]` (and seeds) from `generation_info`, instead of re-reading the wildcard template from the prompt field. Empty ADetailer `ad_prompt` then inherits the same expanded `p.prompt`. If `generation_info` is missing/empty or the gallery index is out of range, stock behaviour is kept and a warning is logged.

- **`#txt2img_upscale`** (✨): click handler enables ADetailer when unchecked (tracks `autoEnabledByScript`), arms completion observer; with ticked thumbnails it also puts their indices into the ✨ request.
- **`[id*="adetailer"] input[type="checkbox"]`**: ADetailer enable toggle (clicked only when the script decides to turn it on for hires).
- **`#txt2img_interrupt`**: `MutationObserver` on the `style` attribute — when `display` goes from visible generation state to `none` while `autoEnabledByScript` is true, completion runs (toggle ADetailer off, disconnect observer; after a multi-image run, clear the ticked checkboxes).
- **`#txt2img_gallery`**: `MutationObserver` (debounced) reinjects thumbnail checkboxes after gallery DOM updates; injects one-off `#adhc-sel-styles` into `document.head` for checkbox appearance.

## Troubleshooting

If the extension does not trigger, verify selectors in DevTools (`F12 -> Console`):

```javascript
// ADetailer checkbox
gradioApp().querySelector('[id*="adetailer"] input[type="checkbox"]')

// Hires fix button
gradioApp().querySelector('#txt2img_upscale')

// Interrupt button (used for completion detection)
gradioApp().querySelector('#txt2img_interrupt')

// Gallery root (thumbnails + preview live here)
gradioApp().querySelector('#txt2img_gallery')
```

All must return an element where relevant, not `null`. If any returns `null`, update the selectors in `javascript/adetailer_hires_sync.js` to match your build.

## License

MIT
