export const IMAGE_QUALITY_ALGORITHM = "IMAGE_QUALITY_V1";

export type ImageQualityStatus = "PASS" | "WARNING" | "REJECT";

export type ImageQualityCheckKey =
  | "dimensions"
  | "sharpness"
  | "subject_coverage"
  | "cropping"
  | "white_background"
  | "text_overlay";

export type ImageQualityMetrics = {
  width: number;
  height: number;
  laplacianVariance: number;
  subjectCoverageBps: number;
  sourceMinPaddingBps: number;
  whiteBorderBps: number;
  edgeDensityBps: number;
};

export type ImageQualityCheck = {
  key: ImageQualityCheckKey;
  label: string;
  status: ImageQualityStatus;
  summary: string;
  metric: string;
};

export type ImageQualityReport = {
  algorithmVersion: typeof IMAGE_QUALITY_ALGORITHM;
  status: ImageQualityStatus;
  checks: ImageQualityCheck[];
  metrics: ImageQualityMetrics;
};

export type ImageQualityContext = {
  expectedSize: number;
  outputSubjectBox: { x: number; y: number; width: number; height: number };
  sourceSubjectBox: { x: number; y: number; width: number; height: number };
  workingWidth: number;
  workingHeight: number;
};

type PixelBuffer = {
  data: Uint8ClampedArray;
  width: number;
  height: number;
};

const STATUS_WEIGHT: Record<ImageQualityStatus, number> = {
  PASS: 0,
  WARNING: 1,
  REJECT: 2,
};

function worstStatus(checks: ImageQualityCheck[]): ImageQualityStatus {
  return checks.reduce<ImageQualityStatus>(
    (worst, check) => STATUS_WEIGHT[check.status] > STATUS_WEIGHT[worst] ? check.status : worst,
    "PASS",
  );
}

function check(
  key: ImageQualityCheckKey,
  label: string,
  status: ImageQualityStatus,
  summary: string,
  metric: string,
): ImageQualityCheck {
  return { key, label, status, summary, metric };
}

export function assessImageQuality(
  metrics: ImageQualityMetrics,
  expectedSize = 1500,
): ImageQualityReport {
  const dimensions = metrics.width === expectedSize && metrics.height === expectedSize
    ? check("dimensions", "Canvas size", "PASS", "Ready for the listing image slot.", `${metrics.width} × ${metrics.height}`)
    : check("dimensions", "Canvas size", "REJECT", "The output is not the required square size.", `${metrics.width} × ${metrics.height}`);

  const sharpness = metrics.laplacianVariance < 12
    ? check("sharpness", "Product detail", "REJECT", "The product looks too soft to retain.", `detail ${metrics.laplacianVariance}`)
    : metrics.laplacianVariance < 45
      ? check("sharpness", "Product detail", "WARNING", "Fine detail may look soft. Inspect at full size.", `detail ${metrics.laplacianVariance}`)
      : check("sharpness", "Product detail", "PASS", "Edges and fine detail look usable.", `detail ${metrics.laplacianVariance}`);

  const subjectCoverage = metrics.subjectCoverageBps < 350 || metrics.subjectCoverageBps > 8_200
    ? check("subject_coverage", "Product scale", "REJECT", "The product is framed at an unusable scale.", `${Math.round(metrics.subjectCoverageBps / 100)}% of canvas`)
    : metrics.subjectCoverageBps < 1_200 || metrics.subjectCoverageBps > 7_800
      ? check("subject_coverage", "Product scale", "WARNING", "The product scale is unusual. Check the preview.", `${Math.round(metrics.subjectCoverageBps / 100)}% of canvas`)
      : check("subject_coverage", "Product scale", "PASS", "The product has useful breathing room.", `${Math.round(metrics.subjectCoverageBps / 100)}% of canvas`);

  const cropping = metrics.sourceMinPaddingBps <= 0
    ? check("cropping", "Source framing", "REJECT", "The product touches the original frame and may be clipped.", "no source margin")
    : metrics.sourceMinPaddingBps <= 100
      ? check("cropping", "Source framing", "WARNING", "The original leaves very little room around the product.", `${(metrics.sourceMinPaddingBps / 100).toFixed(1)}% minimum margin`)
      : check("cropping", "Source framing", "PASS", "The original keeps the product inside the frame.", `${(metrics.sourceMinPaddingBps / 100).toFixed(1)}% minimum margin`);

  const whiteBackground = metrics.whiteBorderBps < 9_900
    ? check("white_background", "White background", "REJECT", "The outer canvas is not reliably pure white.", `${(metrics.whiteBorderBps / 100).toFixed(1)}% clean border`)
    : metrics.whiteBorderBps < 9_990
      ? check("white_background", "White background", "WARNING", "A small edge artifact may remain on the white canvas.", `${(metrics.whiteBorderBps / 100).toFixed(1)}% clean border`)
      : check("white_background", "White background", "PASS", "The listing border is clean white.", `${(metrics.whiteBorderBps / 100).toFixed(1)}% clean border`);

  const textOverlay = metrics.edgeDensityBps > 2_200
    ? check("text_overlay", "Text / watermark", "WARNING", "Dense repeated edges may be text or a watermark. Review visually.", `${Math.round(metrics.edgeDensityBps / 100)}% dense edges`)
    : check("text_overlay", "Text / watermark", "PASS", "No strong text-overlay pattern was detected.", "heuristic scan");

  const checks = [dimensions, sharpness, subjectCoverage, cropping, whiteBackground, textOverlay];
  return {
    algorithmVersion: IMAGE_QUALITY_ALGORITHM,
    status: worstStatus(checks),
    checks,
    metrics,
  };
}

function luminance(data: Uint8ClampedArray, offset: number): number {
  return data[offset] * 0.2126 + data[offset + 1] * 0.7152 + data[offset + 2] * 0.0722;
}

function measureDetail(
  image: PixelBuffer,
  box: ImageQualityContext["outputSubjectBox"],
): { laplacianVariance: number; edgeDensityBps: number } {
  const { data, width, height } = image;
  const inset = Math.max(2, Math.round(Math.min(box.width, box.height) * 0.015));
  const left = Math.max(1, box.x + inset);
  const top = Math.max(1, box.y + inset);
  const right = Math.min(width - 2, box.x + box.width - inset - 1);
  const bottom = Math.min(height - 2, box.y + box.height - inset - 1);
  const step = Math.max(1, Math.floor(Math.min(box.width, box.height) / 260));
  let count = 0;
  let mean = 0;
  let squaredDifference = 0;
  let edgeCount = 0;

  for (let y = top; y <= bottom; y += step) {
    for (let x = left; x <= right; x += step) {
      const offset = (y * width + x) * 4;
      const center = luminance(data, offset);
      const leftLuma = luminance(data, offset - 4);
      const rightLuma = luminance(data, offset + 4);
      const topLuma = luminance(data, offset - width * 4);
      const bottomLuma = luminance(data, offset + width * 4);
      const laplacian = 4 * center - leftLuma - rightLuma - topLuma - bottomLuma;
      count += 1;
      const delta = laplacian - mean;
      mean += delta / count;
      squaredDifference += delta * (laplacian - mean);
      if (Math.abs(center - rightLuma) > 55 || Math.abs(center - bottomLuma) > 55) {
        edgeCount += 1;
      }
    }
  }

  return {
    laplacianVariance: count > 1 ? Math.round(squaredDifference / (count - 1)) : 0,
    edgeDensityBps: count > 0 ? Math.round(edgeCount / count * 10_000) : 0,
  };
}

function measureWhiteBorder(image: PixelBuffer): number {
  const { data, width, height } = image;
  const band = Math.max(1, Math.round(Math.min(width, height) * 0.03));
  const step = Math.max(1, Math.floor(Math.min(width, height) / 500));
  let samples = 0;
  let white = 0;
  for (let y = 0; y < height; y += step) {
    for (let x = 0; x < width; x += step) {
      if (x >= band && x < width - band && y >= band && y < height - band) continue;
      const offset = (y * width + x) * 4;
      samples += 1;
      if (data[offset] >= 250 && data[offset + 1] >= 250 && data[offset + 2] >= 250) {
        white += 1;
      }
    }
  }
  return samples > 0 ? Math.round(white / samples * 10_000) : 0;
}

export function analyzeImageQuality(
  image: PixelBuffer,
  context: ImageQualityContext,
): ImageQualityReport {
  const detail = measureDetail(image, context.outputSubjectBox);
  const sourceBox = context.sourceSubjectBox;
  const minimumPadding = Math.min(
    sourceBox.x,
    sourceBox.y,
    context.workingWidth - sourceBox.x - sourceBox.width,
    context.workingHeight - sourceBox.y - sourceBox.height,
  );
  const metrics: ImageQualityMetrics = {
    width: image.width,
    height: image.height,
    laplacianVariance: detail.laplacianVariance,
    subjectCoverageBps: Math.round(
      context.outputSubjectBox.width * context.outputSubjectBox.height
      / (image.width * image.height) * 10_000,
    ),
    sourceMinPaddingBps: Math.round(
      minimumPadding / Math.min(context.workingWidth, context.workingHeight) * 10_000,
    ),
    whiteBorderBps: measureWhiteBorder(image),
    edgeDensityBps: detail.edgeDensityBps,
  };
  return assessImageQuality(metrics, context.expectedSize);
}

/**
 * True when a stored asset is a retained processed derivative whose IMAGE_QUALITY_V1 report
 * passed or carried only reviewed warnings. Mirrors the gate in create_tenant_listing_draft.
 */
export function isDraftReadyImage(asset: {
  asset_role: string;
  status: string;
  processing_metadata: Record<string, unknown> | null;
}): boolean {
  if (asset.asset_role !== "PROCESSED" || asset.status !== "UPLOADED") return false;
  const quality = asset.processing_metadata?.quality;
  if (!quality || typeof quality !== "object" || Array.isArray(quality)) return false;
  const status = (quality as Record<string, unknown>).status;
  return status === "PASS" || status === "WARNING";
}
