/// <reference types="@cloudflare/workers-types" />

import { AwsClient } from "aws4fetch";

type Env = {
  NEXT_PUBLIC_SUPABASE_URL: string;
  NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY: string;
  R2_BUCKET: string;
  R2_ENDPOINT_URL: string;
  R2_ACCESS_KEY_ID: string;
  R2_SECRET_ACCESS_KEY: string;
};

type ImageAsset = {
  image_asset_id: string;
  listing_project_id: string;
  opportunity_score_id: string;
  source_image_asset_id?: string | null;
  asset_role?: "ORIGINAL" | "PROCESSED";
  object_key: string;
  original_filename: string;
  content_type: string;
  size_bytes: number;
  content_sha256: string;
  width_pixels?: number | null;
  height_pixels?: number | null;
  processing_profile?: string | null;
  processing_metadata?: Record<string, unknown> | null;
  status: "PENDING_UPLOAD" | "UPLOADED";
  created_at: string;
  uploaded_at: string | null;
};

type SignRequest = {
  action: "sign";
  listingProjectId: string;
  originalFilename: string;
  contentType: string;
  sizeBytes: number;
  sha256: string;
};

type CompleteRequest = {
  action: "complete";
  imageAssetId: string;
};

type ReadRequest = {
  action: "read";
  imageAssetId: string;
};

type ProcessedSignRequest = {
  action: "signProcessed";
  sourceImageAssetId: string;
  sizeBytes: number;
  sha256: string;
  processingMetadata: Record<string, unknown>;
};

const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
const SIGNED_URL_SECONDS = 10 * 60;
const IMAGE_TYPES = new Set(["image/jpeg", "image/png", "image/webp"]);
const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const SHA256_PATTERN = /^[0-9a-f]{64}$/;

class RequestError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

function json(data: unknown, status = 200): Response {
  return Response.json(data, {
    status,
    headers: {
      "Cache-Control": "no-store",
      "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
      "X-Content-Type-Options": "nosniff",
    },
  });
}

function bearerToken(request: Request): string {
  const authorization = request.headers.get("Authorization") ?? "";
  const match = authorization.match(/^Bearer ([A-Za-z0-9._~-]+)$/);
  if (!match) {
    throw new RequestError("Sign in again before uploading an image.", 401);
  }
  return match[1];
}

function requireEnvironment(env: Env): void {
  const required: Array<keyof Env> = [
    "NEXT_PUBLIC_SUPABASE_URL",
    "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY",
    "R2_BUCKET",
    "R2_ENDPOINT_URL",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
  ];
  const missing = required.filter((name) => !env[name]);
  if (missing.length > 0) {
    throw new RequestError("Image storage is not configured.", 503);
  }
}

function safeFilename(value: unknown): string {
  if (typeof value !== "string") {
    throw new RequestError("Choose a valid image file.", 400);
  }
  const basename = value.split(/[\\/]/).at(-1)?.trim() ?? "";
  if (!basename || basename.length > 255) {
    throw new RequestError("The image filename must be 255 characters or fewer.", 400);
  }
  return basename;
}

function objectUrl(env: Env, objectKey: string): URL {
  const endpoint = env.R2_ENDPOINT_URL.replace(/\/+$/, "");
  const path = [env.R2_BUCKET, ...objectKey.split("/")]
    .map((part) => encodeURIComponent(part))
    .join("/");
  return new URL(`${endpoint}/${path}`);
}

function r2Client(env: Env): AwsClient {
  return new AwsClient({
    accessKeyId: env.R2_ACCESS_KEY_ID,
    secretAccessKey: env.R2_SECRET_ACCESS_KEY,
    service: "s3",
    region: "auto",
    retries: 2,
  });
}

async function supabaseRequest<T>(
  env: Env,
  token: string,
  path: string,
  init: RequestInit,
): Promise<T> {
  const response = await fetch(`${env.NEXT_PUBLIC_SUPABASE_URL.replace(/\/+$/, "")}${path}`, {
    ...init,
    headers: {
      apikey: env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY,
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
      ...init.headers,
    },
  });
  const body = (await response.json().catch(() => null)) as
    | T
    | { message?: string; details?: string }
    | null;
  if (!response.ok) {
    const message = body
      && typeof body === "object"
      && "message" in body
      && typeof body.message === "string"
      ? body.message
      : "The image record could not be updated.";
    throw new RequestError(message, response.status === 401 ? 401 : 400);
  }
  return body as T;
}

async function beginUpload(
  request: SignRequest,
  env: Env,
  token: string,
): Promise<Response> {
  if (!UUID_PATTERN.test(request.listingProjectId ?? "")) {
    throw new RequestError("The listing workspace is invalid.", 400);
  }
  if (!IMAGE_TYPES.has(request.contentType)) {
    throw new RequestError("Use a JPEG, PNG, or WebP image.", 400);
  }
  if (!Number.isSafeInteger(request.sizeBytes)
      || request.sizeBytes < 1
      || request.sizeBytes > MAX_IMAGE_BYTES) {
    throw new RequestError("Images must be no larger than 10 MB.", 400);
  }
  if (!SHA256_PATTERN.test(request.sha256 ?? "")) {
    throw new RequestError("The image fingerprint is invalid.", 400);
  }

  const assets = await supabaseRequest<ImageAsset[]>(
    env,
    token,
    "/rest/v1/rpc/begin_tenant_image_upload",
    {
      method: "POST",
      body: JSON.stringify({
        selected_listing_project_id: request.listingProjectId,
        selected_original_filename: safeFilename(request.originalFilename),
        selected_content_type: request.contentType,
        selected_size_bytes: request.sizeBytes,
        selected_content_sha256: request.sha256,
      }),
    },
  );
  const asset = assets[0];
  if (!asset) {
    throw new RequestError("The image upload could not be allocated.", 500);
  }
  if (asset.status === "UPLOADED") {
    return json({ asset, alreadyUploaded: true });
  }

  return signedPutResponse(asset, env);
}

async function signedPutResponse(asset: ImageAsset, env: Env): Promise<Response> {
  const url = objectUrl(env, asset.object_key);
  url.searchParams.set("X-Amz-Expires", String(SIGNED_URL_SECONDS));
  const signedRequest = await r2Client(env).sign(url, {
    method: "PUT",
    headers: { "Content-Type": asset.content_type },
    aws: { signQuery: true, allHeaders: true },
  });
  return json({
    asset,
    alreadyUploaded: false,
    uploadUrl: signedRequest.url,
    expiresInSeconds: SIGNED_URL_SECONDS,
  });
}

async function beginProcessedUpload(
  request: ProcessedSignRequest,
  env: Env,
  token: string,
): Promise<Response> {
  if (!UUID_PATTERN.test(request.sourceImageAssetId ?? "")) {
    throw new RequestError("The source original is invalid.", 400);
  }
  if (!Number.isSafeInteger(request.sizeBytes)
      || request.sizeBytes < 1
      || request.sizeBytes > MAX_IMAGE_BYTES) {
    throw new RequestError("The processed image must be no larger than 10 MB.", 400);
  }
  if (!SHA256_PATTERN.test(request.sha256 ?? "")) {
    throw new RequestError("The processed image fingerprint is invalid.", 400);
  }
  if (!request.processingMetadata
      || typeof request.processingMetadata !== "object"
      || Array.isArray(request.processingMetadata)
      || JSON.stringify(request.processingMetadata).length > 4_096) {
    throw new RequestError("The processing record is invalid.", 400);
  }
  const assets = await supabaseRequest<ImageAsset[]>(
    env,
    token,
    "/rest/v1/rpc/begin_tenant_processed_image_upload",
    {
      method: "POST",
      body: JSON.stringify({
        selected_source_image_asset_id: request.sourceImageAssetId,
        selected_size_bytes: request.sizeBytes,
        selected_content_sha256: request.sha256,
        selected_processing_metadata: request.processingMetadata,
      }),
    },
  );
  const asset = assets[0];
  if (!asset) {
    throw new RequestError("The processed image upload could not be allocated.", 500);
  }
  if (asset.status === "UPLOADED") {
    return json({ asset, alreadyUploaded: true });
  }
  return signedPutResponse(asset, env);
}

async function readOriginal(
  request: ReadRequest,
  env: Env,
  token: string,
): Promise<Response> {
  if (!UUID_PATTERN.test(request.imageAssetId ?? "")) {
    throw new RequestError("The source original is invalid.", 400);
  }
  const query = new URLSearchParams({
    select: "id,object_key,content_type,status,asset_role",
    id: `eq.${request.imageAssetId}`,
    asset_role: "eq.ORIGINAL",
    status: "eq.UPLOADED",
    limit: "1",
  });
  const rows = await supabaseRequest<Array<{
    id: string;
    object_key: string;
    content_type: string;
    status: string;
    asset_role: string;
  }>>(env, token, `/rest/v1/listing_image_assets?${query}`, { method: "GET" });
  const asset = rows[0];
  if (!asset) {
    throw new RequestError("The uploaded original is unavailable for this workspace.", 404);
  }
  const url = objectUrl(env, asset.object_key);
  url.searchParams.set("X-Amz-Expires", String(SIGNED_URL_SECONDS));
  const signedRequest = await r2Client(env).sign(url, {
    method: "GET",
    aws: { signQuery: true },
  });
  return json({
    downloadUrl: signedRequest.url,
    contentType: asset.content_type,
    expiresInSeconds: SIGNED_URL_SECONDS,
  });
}

async function completeUpload(
  request: CompleteRequest,
  env: Env,
  token: string,
): Promise<Response> {
  if (!UUID_PATTERN.test(request.imageAssetId ?? "")) {
    throw new RequestError("The image upload is invalid.", 400);
  }
  const query = new URLSearchParams({
    select: "id,listing_project_id,opportunity_score_id,source_image_asset_id,asset_role,object_key,original_filename,content_type,size_bytes,content_sha256,width_pixels,height_pixels,processing_profile,processing_metadata,status,created_at,uploaded_at",
    id: `eq.${request.imageAssetId}`,
    limit: "1",
  });
  const rows = await supabaseRequest<Array<Omit<ImageAsset, "image_asset_id"> & { id: string }>>(
    env,
    token,
    `/rest/v1/listing_image_assets?${query}`,
    { method: "GET" },
  );
  const stored = rows[0];
  if (!stored) {
    throw new RequestError("The image upload is unavailable for this workspace.", 404);
  }
  if (stored.status === "UPLOADED") {
    return json({ asset: { ...stored, image_asset_id: stored.id } });
  }

  const head = await r2Client(env).fetch(objectUrl(env, stored.object_key), { method: "HEAD" });
  if (!head.ok) {
    throw new RequestError("R2 has not received the image yet. Try uploading it again.", 409);
  }
  const storedSize = Number(head.headers.get("Content-Length"));
  const storedType = head.headers.get("Content-Type")?.split(";", 1)[0].trim();
  if (storedSize !== stored.size_bytes || storedType !== stored.content_type) {
    throw new RequestError("The stored image does not match the selected file.", 409);
  }

  const assets = await supabaseRequest<ImageAsset[]>(
    env,
    token,
    "/rest/v1/rpc/complete_tenant_image_upload",
    {
      method: "POST",
      body: JSON.stringify({
        selected_image_asset_id: stored.id,
        selected_etag: head.headers.get("ETag") ?? "",
      }),
    },
  );
  if (!assets[0]) {
    throw new RequestError("The image upload could not be completed.", 500);
  }
  return json({
    asset: {
      ...stored,
      image_asset_id: stored.id,
      status: "UPLOADED",
      uploaded_at: assets[0].uploaded_at,
    },
  });
}

export const onRequestPost: PagesFunction<Env> = async ({ request, env }) => {
  try {
    requireEnvironment(env);
    const token = bearerToken(request);
    const body = (await request.json()) as
      | SignRequest
      | ProcessedSignRequest
      | ReadRequest
      | CompleteRequest
      | null;
    if (!body || typeof body !== "object") {
      throw new RequestError("The image request is invalid.", 400);
    }
    if (body.action === "sign") {
      return await beginUpload(body, env, token);
    }
    if (body.action === "signProcessed") {
      return await beginProcessedUpload(body, env, token);
    }
    if (body.action === "read") {
      return await readOriginal(body, env, token);
    }
    if (body.action === "complete") {
      return await completeUpload(body, env, token);
    }
    throw new RequestError("The image action is invalid.", 400);
  } catch (error) {
    if (error instanceof RequestError) {
      return json({ error: error.message }, error.status);
    }
    return json({ error: "Image storage is temporarily unavailable." }, 500);
  }
};
