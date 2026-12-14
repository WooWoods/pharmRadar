export function getGaMeasurementId(): string {
  return (import.meta.env.VITE_GA_MEASUREMENT_ID ?? '').trim();
}

export const GA_MEASUREMENT_ID: string = getGaMeasurementId();

export type AnalyticsEventParams = Record<string, string | number | boolean | undefined>;

declare global {
  interface Window {
    dataLayer?: unknown[];
    gtag?: (
      command: 'js' | 'config' | 'event',
      targetOrDate: string | Date,
      params?: AnalyticsEventParams,
    ) => void;
  }
}

/**
 * Safely send a custom event to Google Analytics 4.
 * No-ops when gtag is unavailable (SSR, tests, or blocked by ad blockers).
 */
export function trackEvent(eventName: string, params?: AnalyticsEventParams): void {
  if (typeof window === 'undefined' || typeof window.gtag !== 'function') {
    return;
  }
  window.gtag('event', eventName, params);
}

/**
 * Manually send a page_view event to Google Analytics 4 if needed.
 * Note: GA4 Enhanced Measurement automatically tracks BrowserRouter history changes.
 */
export function trackPageView(pagePath: string, pageTitle?: string): void {
  if (typeof window === 'undefined' || typeof window.gtag !== 'function') {
    return;
  }
  window.gtag('event', 'page_view', {
    page_path: pagePath,
    page_title: pageTitle,
    page_location: window.location.href,
  });
}
