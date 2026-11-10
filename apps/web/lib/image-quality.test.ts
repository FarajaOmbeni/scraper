import { describe, expect, it } from "vitest";

import {
  analyzeImageQuality,
  assessImageQuality,
  isDraftReadyImage,
  type ImageQualityMetrics,
} from "./image-quality";

const PASSING_METRICS: ImageQualityMetrics = {
  width: 1500,
  height: 1500,
  laplacianVariance: 70,
  subjectCoverageBps: 5_000,
  sourceMinPaddingBps: 300,
  whiteBorderBps: 10_000,
  edgeDensityBps: 900,
};

function withMetric(overrides: Partial<ImageQualityMetrics>) {
  return assessImageQuality({ ...PASSING_METRICS, ...overrides });
}

describe("assessImageQuality", () => {
  it("passes a well-sized, sharp and clean image", () => {
    const report = withMetric({});

    expect(report.status).toBe("PASS");
    expect(report.checks).toHaveLength(6);
    expect(report.checks.every((item) => item.status === "PASS")).toBe(true);
    expect(JSON.stringify(report).length).toBeLessThan(4_096);
  });

  it.each([
    ["wrong dimensions", { width: 1499 }, "dimensions"],
    ["severe blur", { laplacianVariance: 5 }, "sharpness"],
    ["tiny subject", { subjectCoverageBps: 200 }, "subject_coverage"],
    ["frame-touching subject", { sourceMinPaddingBps: 0 }, "cropping"],
    ["contaminated border", { whiteBorderBps: 9_750 }, "white_background"],
  ])("rejects %s", (_name, metrics, failedCheck) => {
    const report = withMetric(metrics as Partial<ImageQualityMetrics>);

    expect(report.status).toBe("REJECT");
    expect(report.checks.find((item) => item.key === failedCheck)?.status).toBe("REJECT");
  });

  it("warns instead of rejecting a likely text or watermark pattern", () => {
    const report = withMetric({ edgeDensityBps: 2_800 });

    expect(report.status).toBe("WARNING");
    expect(report.checks.find((item) => item.key === "text_overlay")?.status).toBe("WARNING");
  });
});

describe("analyzeImageQuality", () => {
  it("measures the rendered canvas rather than trusting declared output facts", () => {
    const width = 40;
    const height = 40;
    const data = new Uint8ClampedArray(width * height * 4);
    for (let index = 0; index < width * height; index += 1) {
      data[index * 4] = 255;
      data[index * 4 + 1] = 255;
      data[index * 4 + 2] = 255;
      data[index * 4 + 3] = 255;
    }
    for (let y = 8; y < 32; y += 1) {
      for (let x = 8; x < 32; x += 1) {
        const offset = (y * width + x) * 4;
        const tone = (x + y) % 4 < 2 ? 25 : 210;
        data[offset] = tone;
        data[offset + 1] = tone;
        data[offset + 2] = tone;
      }
    }

    const report = analyzeImageQuality(
      { data, width, height },
      {
        expectedSize: 40,
        outputSubjectBox: { x: 8, y: 8, width: 24, height: 24 },
        sourceSubjectBox: { x: 5, y: 5, width: 30, height: 30 },
        workingWidth: 40,
        workingHeight: 40,
      },
    );

    expect(report.metrics.whiteBorderBps).toBe(10_000);
    expect(report.metrics.laplacianVariance).toBeGreaterThan(45);
    expect(report.metrics.subjectCoverageBps).toBe(3_600);
  });
});

describe("isDraftReadyImage", () => {
  const processed = (status: unknown, overrides: Record<string, unknown> = {}) => ({
    asset_role: "PROCESSED",
    status: "UPLOADED",
    processing_metadata: { quality: { status } },
    ...overrides,
  });

  it("accepts retained derivatives that passed or carry reviewed warnings", () => {
    expect(isDraftReadyImage(processed("PASS"))).toBe(true);
    expect(isDraftReadyImage(processed("WARNING"))).toBe(true);
  });

  it("rejects rejected, pending, original or unreported assets", () => {
    expect(isDraftReadyImage(processed("REJECT"))).toBe(false);
    expect(isDraftReadyImage(processed("pass"))).toBe(false);
    expect(isDraftReadyImage(processed("PASS", { status: "PENDING_UPLOAD" }))).toBe(false);
    expect(isDraftReadyImage(processed("PASS", { asset_role: "ORIGINAL" }))).toBe(false);
    expect(isDraftReadyImage({ ...processed("PASS"), processing_metadata: null })).toBe(false);
  });
});
