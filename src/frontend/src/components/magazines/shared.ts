export const BUTTON =
  'hover-surface rounded-md border border-(--border-muted) px-3 py-1 text-sm disabled:opacity-50';

export const errorText = (error: unknown): string =>
  error instanceof Error ? error.message : 'Something went wrong';
