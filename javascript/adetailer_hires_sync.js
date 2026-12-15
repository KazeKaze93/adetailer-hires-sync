var autoEnabledByScript = false;
var interruptObserver = null;
var galleryObserver = null;
var galleryDebounceTimer = null;
var galleryInjecting = false;
var selectedIndices = [];
// Indices for the next ✨ request: sent to the server in one request, which
// runs them one after another (a hidden tab cannot click ✨ per image).
var pendingUpscaleIndices = null;
var multiUpscaleActive = false;
var infoBeforeUpscale = null;
var internalUpscaleClick = false;

var ADH_SEL_CLASS = "adhc-sel";

function injectAdhcSelStylesOnce() {
  if (document.getElementById("adhc-sel-styles")) {
    return;
  }
  var styleEl = document.createElement("style");
  styleEl.id = "adhc-sel-styles";
  styleEl.type = "text/css";
  styleEl.appendChild(
    document.createTextNode(
      "#txt2img_gallery .adhc-sel {\n" +
        "    position: absolute;\n" +
        "    top: 3px;\n" +
        "    left: 3px;\n" +
        "    width: 12px;\n" +
        "    height: 12px;\n" +
        "    z-index: 50;\n" +
        "    pointer-events: all !important;\n" +
        "    cursor: pointer;\n" +
        "    appearance: none;\n" +
        "    -webkit-appearance: none;\n" +
        "    border-radius: 50%;\n" +
        "    border: 1.5px solid rgba(255,255,255,0.85);\n" +
        "    background: rgba(0,0,0,0.35);\n" +
        "    transition: background 0.15s, border-color 0.15s;\n" +
        "}\n" +
        "#txt2img_gallery .adhc-sel:checked {\n" +
        "    background: #f97316;\n" +
        "    border-color: #f97316;\n" +
        "}\n",
    ),
  );
  document.head.appendChild(styleEl);
}

function disconnectInterruptObserver() {
  if (interruptObserver) {
    if (interruptObserver._pollTimer) {
      clearInterval(interruptObserver._pollTimer);
    }
    interruptObserver.disconnect();
    interruptObserver = null;
  }
}

function getGalleryThumbnails(root) {
  var gallery = root.querySelector("#txt2img_gallery");
  if (!gallery) {
    return null;
  }

  var strip = gallery.querySelector(".thumbnails");
  if (!strip) {
    strip = gallery.querySelector("[class*='thumbnails']");
  }
  if (!strip) {
    strip = gallery;
  }

  var nodes = strip.querySelectorAll("button");
  var result = [];
  var i;
  for (i = 0; i < nodes.length; i++) {
    if (nodes[i].querySelector("img")) {
      result.push(nodes[i]);
    }
  }
  return result.length > 0 ? result : null;
}

function shouldSkipThumbInjection(thumb) {
  var boundary = thumb.closest && thumb.closest("#txt2img_gallery");
  var cur = thumb;
  while (cur) {
    if (cur.id) {
      var lid = String(cur.id).toLowerCase();
      if (lid.indexOf("selected") !== -1 || lid.indexOf("preview") !== -1) {
        return true;
      }
    }
    if (boundary && cur === boundary) {
      break;
    }
    cur = cur.parentElement;
  }
  return false;
}

function injectGallerySelectionCheckboxes() {
  var root = gradioApp();
  if (!root) {
    return;
  }
  var gallery = root.querySelector("#txt2img_gallery");
  if (!gallery) {
    return;
  }

  if (galleryInjecting) {
    return;
  }
  galleryInjecting = true;

  try {
    var oldBoxes = gallery.querySelectorAll("." + ADH_SEL_CLASS);
    var o;
    for (o = 0; o < oldBoxes.length; o++) {
      if (oldBoxes[o].parentNode) {
        oldBoxes[o].parentNode.removeChild(oldBoxes[o]);
      }
    }

    var thumbs = getGalleryThumbnails(root);
    if (!thumbs || thumbs.length === 0) {
      return;
    }

    var i;
    for (i = 0; i < thumbs.length; i++) {
      (function (thumb, index) {
        if (shouldSkipThumbInjection(thumb)) {
          return;
        }

        var computed = window.getComputedStyle(thumb);
        if (computed.position === "static") {
          thumb.style.position = "relative";
        }

        var cb = document.createElement("input");
        cb.type = "checkbox";
        cb.className = ADH_SEL_CLASS;
        cb.style.cssText = "pointer-events: all !important;";
        cb.setAttribute("data-adh-idx", String(index));

        if (selectedIndices.indexOf(index) !== -1) {
          cb.checked = true;
        }

        cb.addEventListener("mousedown", function (ev) {
          ev.stopImmediatePropagation();
          ev.preventDefault();
          cb.checked = !cb.checked;
          var idx = parseInt(cb.getAttribute("data-adh-idx"), 10);
          if (isNaN(idx)) {
            return;
          }
          if (cb.checked) {
            if (selectedIndices.indexOf(idx) === -1) {
              selectedIndices.push(idx);
            }
          } else {
            var pos = selectedIndices.indexOf(idx);
            if (pos !== -1) {
              selectedIndices.splice(pos, 1);
            }
          }
        });

        thumb.appendChild(cb);
      })(thumbs[i], i);
    }
  } finally {
    galleryInjecting = false;
  }
}

function setupGalleryObserver(gallery) {
  if (!gallery) return;
  if (galleryObserver) {
    galleryObserver.disconnect();
    galleryObserver = null;
  }

  galleryObserver = new MutationObserver(function () {
    if (multiUpscaleActive) {
      return;
    }

    var root = gradioApp();
    if (root) {
      var interruptBtn = root.querySelector("#txt2img_interrupt");
      if (interruptBtn && interruptBtn.style.display === "block") {
        return;
      }
    }

    if (galleryDebounceTimer) {
      clearTimeout(galleryDebounceTimer);
    }
    galleryDebounceTimer = setTimeout(function () {
      galleryDebounceTimer = null;
      injectGallerySelectionCheckboxes();
    }, 400);
  });

  galleryObserver.observe(gallery, { childList: true, subtree: true });
}

function showQueueBadge(count) {
  var badge = document.getElementById("adhc-queue-badge");
  if (!badge) {
    badge = document.createElement("span");
    badge.id = "adhc-queue-badge";
    badge.style.cssText =
      "position:fixed;bottom:16px;right:16px;z-index:9999;" +
      "background:#f97316;color:#fff;font-size:12px;font-weight:600;" +
      "padding:4px 10px;border-radius:12px;pointer-events:none;" +
      "box-shadow:0 2px 6px rgba(0,0,0,0.4);";
    document.body.appendChild(badge);
  }
  badge.textContent = "Hires: " + count + " images";
}

function hideQueueBadge() {
  var badge = document.getElementById("adhc-queue-badge");
  if (badge && badge.parentNode) {
    badge.parentNode.removeChild(badge);
  }
}

function clearGallerySelection() {
  var root = gradioApp();
  var gallery = root ? root.querySelector("#txt2img_gallery") : null;
  var clears, c;
  if (gallery) {
    clears = gallery.querySelectorAll("." + ADH_SEL_CLASS);
    for (c = 0; c < clears.length; c++) {
      if (clears[c].parentNode) {
        clears[c].parentNode.removeChild(clears[c]);
      }
    }
  }
  selectedIndices = [];
}

// reForge's ✨ request carries the gallery index in res[2]; with a selection
// it carries "i,j,k" instead and the server runs them in one go.
function wrapUpscaleSubmitOnce() {
  if (typeof window.submit_txt2img_upscale !== "function") {
    return false;
  }
  if (window.submit_txt2img_upscale._adhcWrapped) {
    return true;
  }
  var original = window.submit_txt2img_upscale;
  var wrapped = function () {
    var res = original.apply(this, arguments);
    if (pendingUpscaleIndices && pendingUpscaleIndices.length > 0) {
      res[2] = pendingUpscaleIndices.join(",");
    }
    pendingUpscaleIndices = null;
    return res;
  };
  wrapped._adhcWrapped = true;
  window.submit_txt2img_upscale = wrapped;
  return true;
}

function handleGenerationComplete() {
  if (autoEnabledByScript) {
    var root = gradioApp();
    if (root) {
      var checkbox = root.querySelector(
        '[id*="adetailer"] input[type="checkbox"]',
      );
      if (checkbox && checkbox.checked) {
        checkbox.click();
      }
    }
  }

  autoEnabledByScript = false;
  disconnectInterruptObserver();

  if (multiUpscaleActive) {
    multiUpscaleActive = false;
    hideQueueBadge();
    clearGallerySelection();
    refreshViewedInfotext(infoBeforeUpscale);
    infoBeforeUpscale = null;
  }
}

function readGenerationInfo() {
  var root = gradioApp();
  var box = root ? root.querySelector("#generation_info_txt2img textarea") : null;
  return box ? box.value : null;
}

// After a run on ticked images the viewer may still show an image that was
// not upscaled, while reForge puts the run's infotext under it. Once the new
// generation info has arrived, reForge's own hidden button reloads the text
// of the image that is actually shown.
function refreshViewedInfotext(previousInfo) {
  var tries = 0;
  function tick() {
    var root = gradioApp();
    var button = root ? root.querySelector("#txt2img_generation_info_button") : null;
    if (!button) {
      return;
    }
    if (previousInfo !== null && readGenerationInfo() === previousInfo && tries < 40) {
      tries += 1;
      setTimeout(tick, 250);
      return;
    }
    button.click();
  }
  tick();
}

function armInterruptObserver() {
  var root = gradioApp();
  if (!root) {
    return;
  }

  var initialBtn = root.querySelector("#txt2img_interrupt");
  if (!initialBtn) {
    return;
  }

  disconnectInterruptObserver();

  var generationStarted = false;
  var fired = false;
  var pollTimer = null;

  function getLiveBtn() {
    var r = gradioApp();
    return r ? r.querySelector("#txt2img_interrupt") : null;
  }

  function isVisible(btn) {
    if (!btn) return false;
    if (btn.style.display === "block") return true;
    var computed = window.getComputedStyle(btn);
    return computed.display !== "none" && computed.visibility !== "hidden";
  }

  function onMaybeComplete() {
    if (fired) return;
    if (!generationStarted) return;
    if (autoEnabledByScript || multiUpscaleActive) {
      fired = true;
      if (pollTimer) {
        clearInterval(pollTimer);
        pollTimer = null;
      }
      handleGenerationComplete();
    }
  }

  interruptObserver = new MutationObserver(function () {
    var btn = getLiveBtn();
    if (isVisible(btn)) {
      generationStarted = true;
    } else if (generationStarted) {
      onMaybeComplete();
    }
  });
  interruptObserver.observe(initialBtn, {
    attributes: true,
    attributeFilter: ["style", "class"],
  });

  pollTimer = setInterval(function () {
    if (fired) {
      clearInterval(pollTimer);
      pollTimer = null;
      return;
    }
    var btn = getLiveBtn();
    if (isVisible(btn)) {
      generationStarted = true;
    } else if (generationStarted) {
      onMaybeComplete();
    }
  }, 250);

  interruptObserver._pollTimer = pollTimer;
}

onUiLoaded(function () {
  injectAdhcSelStylesOnce();

  var root = gradioApp();
  if (!root) {
    return;
  }

  var hiresButton = root.querySelector("#txt2img_upscale");
  if (!hiresButton) {
    return;
  }

  var gallery = root.querySelector("#txt2img_gallery");
  setupGalleryObserver(gallery);
  injectGallerySelectionCheckboxes();

  root.addEventListener(
    "click",
    function (ev) {
      var cur = ev.target;
      while (cur && cur !== root) {
        if (cur === hiresButton) {
          handleHiresClick(ev, hiresButton);
          return;
        }
        cur = cur.parentElement;
      }
    },
    true,
  );
});

function handleHiresClick(ev, hiresButton) {
  if (internalUpscaleClick) {
    return;
  }

  ev.stopPropagation();
  ev.stopImmediatePropagation();
  ev.preventDefault();

  if (multiUpscaleActive) {
    return;
  }

  var currentRoot = gradioApp();
  if (!currentRoot) {
    return;
  }

  var thumbs = getGalleryThumbnails(currentRoot);
  var thumbCount = thumbs ? thumbs.length : 0;

  var sorted = [];
  var i;
  if (thumbCount > 1) {
    sorted = selectedIndices.slice().sort(function (a, b) {
      return a - b;
    });
    for (i = sorted.length - 1; i >= 0; i--) {
      if (sorted[i] < 0 || sorted[i] >= thumbCount) {
        sorted.splice(i, 1);
      }
    }
  }

  var checkbox = currentRoot.querySelector(
    '[id*="adetailer"] input[type="checkbox"]',
  );
  autoEnabledByScript = false;
  if (checkbox && !checkbox.checked) {
    checkbox.click();
    autoEnabledByScript = true;
  }

  if (sorted.length > 0) {
    if (!wrapUpscaleSubmitOnce()) {
      console.warn("[adetailer-hires-sync] submit_txt2img_upscale not found; running ✨ on the viewed image only");
    } else {
      pendingUpscaleIndices = sorted;
      multiUpscaleActive = true;
      infoBeforeUpscale = readGenerationInfo();
      showQueueBadge(sorted.length);
    }
  }

  armInterruptObserver();
  internalUpscaleClick = true;
  hiresButton.click();
  internalUpscaleClick = false;
}
