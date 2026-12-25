import { describe, it, expect } from 'vitest';
import { readPage } from '../services/api';

describe('readPage', () => {
  it('reads pagination metadata the response interceptor hid on the array', () => {
    // Shape produced by the axios response interceptor for a DRF page.
    const rows = Array.from({ length: 10 }, (_, i) => ({ id: i }));
    Object.defineProperty(rows, '_pagination', {
      value: { count: 532, next: '/api/x/?page=2', previous: null },
      enumerable: false,
    });

    const page = readPage(rows);
    expect(page.results).toHaveLength(10);
    expect(page.count).toBe(532);
    expect(page.next).toBe('/api/x/?page=2');
    expect(page.previous).toBeNull();
  });

  it('reads a raw DRF paginated object', () => {
    const page = readPage({ count: 25, next: null, previous: '/api/x/?page=1', results: [{ id: 1 }] });
    expect(page.count).toBe(25);
    expect(page.previous).toBe('/api/x/?page=1');
    expect(page.results).toHaveLength(1);
  });

  it('treats a plain unpaginated array as one complete page', () => {
    const page = readPage([{ id: 1 }, { id: 2 }]);
    expect(page.count).toBe(2);
    expect(page.next).toBeNull();
  });

  it('returns an empty page for unexpected data', () => {
    expect(readPage(undefined)).toEqual({ results: [], count: 0, next: null, previous: null });
  });
});
