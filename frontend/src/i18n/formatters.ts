import type { TFunction } from 'i18next';
import type { Locale } from './localeContext';

export function formatNumber(value: number, locale: Locale): string {
  return value.toLocaleString(locale === 'zh' ? 'zh-CN' : 'en-US');
}

export function formatDate(value: string | null | undefined, locale: Locale): string {
  if (!value) return '—';
  const dateOnly = value.slice(0, 10);
  const parsed = new Date(`${dateOnly}T00:00:00Z`);
  if (Number.isNaN(parsed.getTime())) return dateOnly;
  return new Intl.DateTimeFormat(locale === 'zh' ? 'zh-CN' : 'en-US', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    timeZone: 'UTC',
  }).format(parsed);
}

function translateEnum(t: TFunction, group: string, key: string | null | undefined, fallback?: string): string {
  if (!key) return fallback ?? t('common.unknown');
  const fullKey = `enums.${group}.${key}`;
  const translated = t(fullKey);
  return translated === fullKey ? key : translated;
}

export function getModalityLabel(t: TFunction, modality: string | null | undefined): string {
  return translateEnum(t, 'modality', modality);
}

export function getPhaseLabel(t: TFunction, phase: string | null | undefined): string {
  return translateEnum(t, 'phase', phase, t('common.unknownPhase'));
}

export function getOverallStatusLabel(t: TFunction, status: string | null | undefined): string {
  return translateEnum(t, 'overallStatus', status);
}

export function getEventTypeLabel(t: TFunction, eventType: string | null | undefined): string {
  return translateEnum(t, 'eventType', eventType);
}

export function getEvidenceTierLabel(t: TFunction, tier: string | null | undefined): string {
  return translateEnum(t, 'evidenceTier', tier);
}

export function getReviewStatusLabel(t: TFunction, status: string | null | undefined): string {
  return translateEnum(t, 'reviewStatus', status);
}

export function getDocTypeLabel(t: TFunction, docType: string | null | undefined): string {
  return translateEnum(t, 'docType', docType);
}
