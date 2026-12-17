import { z, type ZodType, type ZodTypeDef } from 'zod';
import { getStoredLocale } from '../i18n/localeContext';
import { ApiErrorResponseSchema } from '../types/api';

const ValidationErrorResponseSchema = z.object({
  detail: z.array(
    z.object({
      loc: z.array(z.union([z.string(), z.number()])).optional(),
      msg: z.string(),
    }),
  ),
});

export class ApiError extends Error {
  public readonly status: number;
  public readonly errorCode: string;

  constructor(status: number, errorCode: string, message: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.errorCode = errorCode;
  }
}

export type QueryParams = Record<string, string | number | boolean | undefined | null>;

export function buildApiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) {
    return path;
  }
  const base = (import.meta.env.VITE_API_BASE_URL ?? '').trim().replace(/\/+$/, '');
  if (!base) {
    return path;
  }
  const normalized = path.startsWith('/') ? path : `/${path}`;
  return `${base}${normalized}`;
}

export function buildQueryUrl(path: string, params?: QueryParams): string {
  const resolvedPath = buildApiUrl(path);
  if (!params) return resolvedPath;
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== '') {
      search.set(key, String(value));
    }
  }
  const qs = search.toString();
  return qs ? `${resolvedPath}?${qs}` : resolvedPath;
}

async function parseErrorResponse(response: Response): Promise<ApiError> {
  let errorCode = 'HTTP_ERROR';
  let message = `请求失败 (${response.status})`;
  try {
    const rawError: unknown = await response.json();
    const apiErr = ApiErrorResponseSchema.safeParse(rawError);
    if (apiErr.success) {
      errorCode = apiErr.data.error_code;
      message = apiErr.data.message;
    } else {
      const valErr = ValidationErrorResponseSchema.safeParse(rawError);
      if (valErr.success && valErr.data.detail.length > 0) {
        errorCode = 'VALIDATION_ERROR';
        message = valErr.data.detail.map((d) => d.msg).join('; ');
      }
    }
  } catch {
    // Ignore non-JSON error body
  }
  return new ApiError(response.status, errorCode, message);
}

export async function apiGet<T>(
  path: string,
  schema: ZodType<T, ZodTypeDef, unknown>,
  params?: QueryParams,
): Promise<T> {
  const locale = getStoredLocale();
  const queryParams: QueryParams | undefined = path.startsWith('/api/v1/')
    ? { ...params, _lang: locale }
    : params;
  const url = buildQueryUrl(path, queryParams);
  const response = await fetch(url, {
    credentials: 'same-origin',
    headers: {
      Accept: 'application/json',
      'Accept-Language': locale,
    },
  });

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  const raw: unknown = await response.json();
  return schema.parse(raw);
}

export async function apiDelete<T>(
  path: string,
  schema: ZodType<T, ZodTypeDef, unknown>,
): Promise<T> {
  const response = await fetch(buildApiUrl(path), {
    method: 'DELETE',
    credentials: 'same-origin',
    headers: {
      Accept: 'application/json',
      'Accept-Language': getStoredLocale(),
    },
  });

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  const raw: unknown = await response.json();
  return schema.parse(raw);
}

export async function apiSend<T>(
  method: 'POST' | 'PATCH',
  path: string,
  body: unknown,
  schema: ZodType<T, ZodTypeDef, unknown>,
): Promise<T> {
  const response = await fetch(buildApiUrl(path), {
    method,
    credentials: 'same-origin',
    headers: {
      Accept: 'application/json',
      'Content-Type': 'application/json',
      'Accept-Language': getStoredLocale(),
    },
    body: JSON.stringify(body),
  });

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  const raw: unknown = await response.json();
  return schema.parse(raw);
}
