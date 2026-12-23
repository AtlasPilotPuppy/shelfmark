import { describe, it, expect } from 'vitest';

import type { Release } from '../types';
import { getBookTitleCandidates, sortReleasesByBookMatch } from '../utils/releaseScoring';

const release = (title: string): Release => ({ source: 'prowlarr', source_id: title, title });

describe('sortReleasesByBookMatch', () => {
  it.each([
    ['Les Misérables', 'Les Miserables'],
    ['Les Miserables', 'Les Misérables'],
  ])('matches %s to a release titled %s', (wanted, listed) => {
    const candidates = getBookTitleCandidates(null, {
      provider: 'hardcover',
      provider_id: '1',
      title: wanted,
    });
    const sorted = sortReleasesByBookMatch(
      [release('Les Mis Songbook'), release(listed)],
      candidates,
      [],
    );

    expect(sorted[0].title).toBe(listed);
  });
});
