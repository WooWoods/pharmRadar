import { afterEach, describe, expect, it, vi } from 'vitest';
import { getGaMeasurementId, trackEvent, trackPageView } from '../utils/analytics';

describe('analytics utility', () => {
  afterEach(() => {
    delete window.gtag;
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
  });

  it('reads and trims VITE_GA_MEASUREMENT_ID from env', () => {
    vi.stubEnv('VITE_GA_MEASUREMENT_ID', '  G-TEST123456  ');
    expect(getGaMeasurementId()).toBe('G-TEST123456');
  });

  it('returns empty string when VITE_GA_MEASUREMENT_ID is unset or blank', () => {
    vi.stubEnv('VITE_GA_MEASUREMENT_ID', '');
    expect(getGaMeasurementId()).toBe('');
  });

  it('calls window.gtag with event params when gtag is defined', () => {
    const gtagMock = vi.fn();
    window.gtag = gtagMock;

    trackEvent('search_drugs', { query: 'EGFR', scope: 'pipeline', count: 12 });

    expect(gtagMock).toHaveBeenCalledTimes(1);
    expect(gtagMock).toHaveBeenCalledWith('event', 'search_drugs', {
      query: 'EGFR',
      scope: 'pipeline',
      count: 12,
    });
  });

  it('calls window.gtag with page_view params when gtag is defined', () => {
    const gtagMock = vi.fn();
    window.gtag = gtagMock;

    trackPageView('/drugs', 'Drugs Pipeline');

    expect(gtagMock).toHaveBeenCalledTimes(1);
    expect(gtagMock).toHaveBeenCalledWith('event', 'page_view', {
      page_path: '/drugs',
      page_title: 'Drugs Pipeline',
      page_location: window.location.href,
    });
  });

  it('safely no-ops without throwing when window.gtag is undefined', () => {
    delete window.gtag;

    expect(() => trackEvent('click_button', { label: 'export' })).not.toThrow();
    expect(() => trackPageView('/targets', 'Targets')).not.toThrow();
  });
});
