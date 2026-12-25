import axios from 'axios';

/** Turn any API failure into a sentence that is safe to show in a toast. */
export function errorMessage(err: unknown, fallback: string): string {
  if (!axios.isAxiosError(err)) return fallback;
  if (!err.response) return 'Cannot reach the server. Please try again in a moment.';

  const detail: unknown = err.response.data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    // FastAPI validation errors: [{ loc: ['body', 'name'], msg: '...' }]
    const messages = detail
      .map((d) => {
        const msg = String(d?.msg ?? '').replace(/^Value error, /, '');
        const field = d?.loc?.length > 1 ? String(d.loc[d.loc.length - 1]).replace(/_/g, ' ') : '';
        return field && !/^\d+$/.test(field) ? `${field}: ${msg}` : msg;
      })
      .filter(Boolean);
    if (messages.length > 0) return messages.join(', ');
  }
  return fallback;
}
