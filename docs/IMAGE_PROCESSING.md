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
6. Show the result for review before retaining it as a derivative in private R2 storage.

Migration `20260909_0019` links each `PROCESSED` asset to its `ORIGINAL`, fixes its dimensions and
processing profile at the database boundary, and retains the recipe metadata used by the browser.
The original remains untouched.

## Honest limitations

The deterministic cleanup is designed for plain, contrasting product-photo backdrops. It is not a
general-purpose segmentation model. Fine cables, glass, translucent products, shadows, backdrops
similar to the product colour, and subjects touching the frame can produce poor edges. The review
screen tells the seller to reject that result and use a better source photograph.

The next plan step adds deterministic dimension, blur, subject-coverage, cropping and likely
watermark/text checks. Those checks must evaluate the retained derivative and should fail closed
when the image is unsuitable.
