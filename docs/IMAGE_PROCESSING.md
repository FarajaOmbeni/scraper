# Local listing-image processing

The launch-tier image processor runs entirely in the seller's browser. It does not send the private
original to an image-search, background-removal or paid image API.

## White-canvas profile

`WHITE_CANVAS_V1` performs a deterministic pipeline:

1. Decode the original locally and downscale only when an edge exceeds 1500 pixels.
2. Estimate the backdrop colour from median border samples.
3. Remove only border-connected pixels within the fixed colour tolerance.
4. Find the remaining subject bounds and fit them within a 1320-pixel safe area.
5. Centre the subject on an RGB `#ffffff` canvas and encode a 1500×1500 JPEG.
6. Evaluate the completed canvas with the deterministic `IMAGE_QUALITY_V1` gate.
7. Show the result and its check-by-check verdict before retaining it as a derivative in private R2
   storage.

Migration `20260909_0019` links each `PROCESSED` asset to its `ORIGINAL`, fixes its dimensions and
processing profile at the database boundary, and retains the recipe metadata used by the browser.
The original remains untouched.

## Image-quality gate

`IMAGE_QUALITY_V1` records six explainable checks with the derivative recipe:

- exact 1500×1500 dimensions;
- Laplacian-variance sharpness inside the detected product bounds;
- subject bounding-box coverage of the output canvas;
- minimum product padding in the source frame as a cropping signal;
- pure-white coverage around the outer three percent of the output; and
- a high edge-density warning for likely text or watermark overlays.

Dimension, severe blur, unusable scale, edge-touching crops, and contaminated canvas borders fail
closed: the UI disables retention and asks for a better original. Borderline sharpness, scale,
padding, or likely text/watermark patterns stay visible as warnings and require the seller to review
the preview before approving it. The thresholds are versioned with the report so future calibration
does not rewrite the evidence used for an existing derivative.

## Honest limitations

The deterministic cleanup is designed for plain, contrasting product-photo backdrops. It is not a
general-purpose segmentation model. Fine cables, glass, translucent products, shadows, backdrops
similar to the product colour, and subjects touching the frame can produce poor edges. The review
screen tells the seller to reject that result and use a better source photograph.

The text/watermark result is deliberately a heuristic, not OCR. Dense packaging graphics and
textured products can trigger it, so it never rejects an image by itself. All results still require a
visual edge review because deterministic metrics cannot prove marketplace policy compliance.
