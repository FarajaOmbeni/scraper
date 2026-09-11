import { analyzeImageQuality, type ImageQualityReport } from "@/lib/image-quality";

export const LISTING_IMAGE_SIZE = 1500;
export const WHITE_CANVAS_PROFILE = "WHITE_CANVAS_V1";

const SUBJECT_MAX_PIXELS = 1320;
const BACKGROUND_TOLERANCE = 46;

export type ProcessingMetadata = {
  profile: typeof WHITE_CANVAS_PROFILE;
  sourceWidth: number;
  sourceHeight: number;
  workingWidth: number;
  workingHeight: number;
  subjectBox: { x: number; y: number; width: number; height: number };
  estimatedBackgroundRgb: [number, number, number];
  removedPixelBps: number;
  outputSubjectCoverageBps: number;
  backgroundTolerance: number;
  quality: ImageQualityReport;
};

export type ProcessedListingImage = {
  blob: Blob;
  metadata: ProcessingMetadata;
};

type DecodedImage = {
  image: HTMLImageElement;
  release: () => void;
};

function canvas(width: number, height: number): HTMLCanvasElement {
  const element = document.createElement("canvas");
  element.width = width;
  element.height = height;
  return element;
}

function context2d(element: HTMLCanvasElement): CanvasRenderingContext2D {
  const context = element.getContext("2d", { willReadFrequently: true });
  if (!context) throw new Error("This browser cannot prepare listing images.");
  context.imageSmoothingEnabled = true;
  context.imageSmoothingQuality = "high";
  return context;
}

async function decodeImage(source: Blob): Promise<DecodedImage> {
  const url = URL.createObjectURL(source);
  const image = new Image();
  image.decoding = "async";
  image.src = url;
  try {
    await image.decode();
  } catch {
    URL.revokeObjectURL(url);
    throw new Error("The original image could not be decoded in this browser.");
  }
  if (!image.naturalWidth || !image.naturalHeight) {
    URL.revokeObjectURL(url);
    throw new Error("The original image has invalid dimensions.");
  }
  return { image, release: () => URL.revokeObjectURL(url) };
}

function median(values: number[]): number {
  values.sort((left, right) => left - right);
  return values[Math.floor(values.length / 2)] ?? 255;
}

function estimateBackground(
  pixels: Uint8ClampedArray,
  width: number,
  height: number,
): [number, number, number] {
  const red: number[] = [];
  const green: number[] = [];
  const blue: number[] = [];
  const stride = Math.max(1, Math.floor(Math.min(width, height) / 160));
  const sample = (x: number, y: number) => {
    const offset = (y * width + x) * 4;
    if (pixels[offset + 3] < 16) return;
    red.push(pixels[offset]);
    green.push(pixels[offset + 1]);
    blue.push(pixels[offset + 2]);
  };
  for (let x = 0; x < width; x += stride) {
    sample(x, 0);
    sample(x, height - 1);
  }
  for (let y = stride; y < height - 1; y += stride) {
    sample(0, y);
    sample(width - 1, y);
  }
  return [median(red), median(green), median(blue)];
}

function removeConnectedBackground(
  imageData: ImageData,
  background: [number, number, number],
): { removedPixels: number; box: { x: number; y: number; width: number; height: number } } {
  const { data, width, height } = imageData;
  const pixelCount = width * height;
  const visited = new Uint8Array(pixelCount);
  const queue = new Int32Array(pixelCount);
  const threshold = BACKGROUND_TOLERANCE * BACKGROUND_TOLERANCE * 3;
  let queueStart = 0;
  let queueEnd = 0;
  let removedPixels = 0;

  const enqueueIfBackground = (index: number) => {
    if (visited[index]) return;
    visited[index] = 1;
    const offset = index * 4;
    const red = data[offset] - background[0];
    const green = data[offset + 1] - background[1];
    const blue = data[offset + 2] - background[2];
    if (data[offset + 3] < 16 || red * red + green * green + blue * blue <= threshold) {
      queue[queueEnd] = index;
      queueEnd += 1;
    }
  };

  for (let x = 0; x < width; x += 1) {
    enqueueIfBackground(x);
    enqueueIfBackground((height - 1) * width + x);
  }
  for (let y = 1; y < height - 1; y += 1) {
    enqueueIfBackground(y * width);
    enqueueIfBackground(y * width + width - 1);
  }

  while (queueStart < queueEnd) {
    const index = queue[queueStart];
    queueStart += 1;
    data[index * 4 + 3] = 0;
    removedPixels += 1;
    const x = index % width;
    if (x > 0) enqueueIfBackground(index - 1);
    if (x < width - 1) enqueueIfBackground(index + 1);
    if (index >= width) enqueueIfBackground(index - width);
    if (index < pixelCount - width) enqueueIfBackground(index + width);
  }

  let minimumX = width;
  let minimumY = height;
  let maximumX = -1;
  let maximumY = -1;
  for (let index = 0; index < pixelCount; index += 1) {
    if (data[index * 4 + 3] < 16) continue;
    const x = index % width;
    const y = Math.floor(index / width);
    minimumX = Math.min(minimumX, x);
    minimumY = Math.min(minimumY, y);
    maximumX = Math.max(maximumX, x);
    maximumY = Math.max(maximumY, y);
  }
  if (maximumX < minimumX || maximumY < minimumY) {
    throw new Error("No product subject remained after background cleanup.");
  }
  return {
    removedPixels,
    box: {
      x: minimumX,
      y: minimumY,
      width: maximumX - minimumX + 1,
      height: maximumY - minimumY + 1,
    },
  };
}

function jpegBlob(element: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) => {
    element.toBlob(
      (blob) => blob ? resolve(blob) : reject(new Error("The listing image could not be encoded.")),
      "image/jpeg",
      0.92,
    );
  });
}

export async function processListingImage(source: Blob): Promise<ProcessedListingImage> {
  const decoded = await decodeImage(source);
  try {
    const scale = Math.min(1, LISTING_IMAGE_SIZE / Math.max(
      decoded.image.naturalWidth,
      decoded.image.naturalHeight,
    ));
    const workingWidth = Math.max(1, Math.round(decoded.image.naturalWidth * scale));
    const workingHeight = Math.max(1, Math.round(decoded.image.naturalHeight * scale));
    const workingCanvas = canvas(workingWidth, workingHeight);
    const workingContext = context2d(workingCanvas);
    workingContext.drawImage(decoded.image, 0, 0, workingWidth, workingHeight);
    const imageData = workingContext.getImageData(0, 0, workingWidth, workingHeight);
    const estimatedBackgroundRgb = estimateBackground(imageData.data, workingWidth, workingHeight);

    await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
    const cleaned = removeConnectedBackground(imageData, estimatedBackgroundRgb);
    workingContext.putImageData(imageData, 0, 0);

    const output = canvas(LISTING_IMAGE_SIZE, LISTING_IMAGE_SIZE);
    const outputContext = context2d(output);
    outputContext.fillStyle = "#ffffff";
    outputContext.fillRect(0, 0, LISTING_IMAGE_SIZE, LISTING_IMAGE_SIZE);
    const outputScale = Math.min(
      SUBJECT_MAX_PIXELS / cleaned.box.width,
      SUBJECT_MAX_PIXELS / cleaned.box.height,
    );
    const outputWidth = Math.max(1, Math.round(cleaned.box.width * outputScale));
    const outputHeight = Math.max(1, Math.round(cleaned.box.height * outputScale));
    const outputX = Math.round((LISTING_IMAGE_SIZE - outputWidth) / 2);
    const outputY = Math.round((LISTING_IMAGE_SIZE - outputHeight) / 2);
    outputContext.drawImage(
      workingCanvas,
      cleaned.box.x,
      cleaned.box.y,
      cleaned.box.width,
      cleaned.box.height,
      outputX,
      outputY,
      outputWidth,
      outputHeight,
    );

    const quality = analyzeImageQuality(
      outputContext.getImageData(0, 0, LISTING_IMAGE_SIZE, LISTING_IMAGE_SIZE),
      {
        expectedSize: LISTING_IMAGE_SIZE,
        outputSubjectBox: { x: outputX, y: outputY, width: outputWidth, height: outputHeight },
        sourceSubjectBox: cleaned.box,
        workingWidth,
        workingHeight,
      },
    );

    return {
      blob: await jpegBlob(output),
      metadata: {
        profile: WHITE_CANVAS_PROFILE,
        sourceWidth: decoded.image.naturalWidth,
        sourceHeight: decoded.image.naturalHeight,
        workingWidth,
        workingHeight,
        subjectBox: cleaned.box,
        estimatedBackgroundRgb,
        removedPixelBps: Math.round(
          cleaned.removedPixels / (workingWidth * workingHeight) * 10_000,
        ),
        outputSubjectCoverageBps: Math.round(
          outputWidth * outputHeight / (LISTING_IMAGE_SIZE * LISTING_IMAGE_SIZE) * 10_000,
        ),
        backgroundTolerance: BACKGROUND_TOLERANCE,
        quality,
      },
    };
  } finally {
    decoded.release();
  }
}
