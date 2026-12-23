import { useState } from 'react';

import { useMountEffect } from '../../hooks/useMountEffect';
import { grabMagazineRelease, searchMagazines } from '../../services/api';
import type { MagazineFreeSearch } from '../../types';
import { ReleaseList, type GrabOutcome } from './ReleaseList';
import { BUTTON, errorText } from './shared';

/** One search of the indexers for `query`; remount it to search again. */
export const MagazineSearch = ({
  query,
  isAdmin,
  onPickTitle,
  onGrabbed,
}: {
  query: string;
  isAdmin: boolean;
  onPickTitle: (title: string) => void;
  onGrabbed: () => void;
}) => {
  const [found, setFound] = useState<MagazineFreeSearch | null>(null);
  const [failure, setFailure] = useState('');
  const [showOther, setShowOther] = useState(false);
  const [busyToken, setBusyToken] = useState<string | null>(null);
  const [outcomes, setOutcomes] = useState<Record<string, GrabOutcome>>({});

  useMountEffect(() => {
    searchMagazines(query)
      .then(setFound)
      .catch((error: unknown) => setFailure(errorText(error)));
  });

  const grab = async (token: string) => {
    setBusyToken(token);
    let outcome: GrabOutcome;
    try {
      await grabMagazineRelease(token);
      outcome = { ok: true, text: 'Pressarr is downloading it.' };
      onGrabbed();
    } catch (error) {
      outcome = { ok: false, text: errorText(error) };
    }
    setOutcomes((previous) => ({ ...previous, [token]: outcome }));
    setBusyToken(null);
  };

  if (failure) {
    return (
      <p role="status" className="mb-6 rounded-md border border-(--border-muted) p-3 text-sm">
        {failure}
      </p>
    );
  }
  if (!found) {
    return (
      <p role="status" className="mb-6 text-sm">
        Searching for “{query}”… this can take a minute.
      </p>
    );
  }

  const { magazine, titles, results, other } = found;
  const list = { busyToken, outcomes, onGrab: (token: string) => void grab(token) };

  return (
    <section className="mb-8">
      {titles.some((title) => title.title !== magazine.title) && (
        <div className="mb-4 flex flex-wrap gap-2" aria-label="Magazine titles">
          {titles.map((title) => (
            <button
              key={title.title}
              type="button"
              aria-pressed={title.title === magazine.title}
              className={`${BUTTON} text-left ${
                title.title === magazine.title ? 'bg-(--bg-soft) font-semibold' : ''
              }`}
              onClick={() => onPickTitle(title.title)}
            >
              {title.title}
              {title.publisher && (
                <span className="block text-xs font-normal opacity-70">{title.publisher}</span>
              )}
            </button>
          ))}
        </div>
      )}

      <h2 className="font-medium">
        {magazine.title}: {results.length} {results.length === 1 ? 'issue' : 'issues'} found
      </h2>
      <p className="mb-2 text-xs opacity-70">
        {isAdmin
          ? `Downloads are filed under “${magazine.title}” in Pressarr.`
          : 'Only an admin can download releases.'}
      </p>
      {results.length === 0 && <p className="text-sm">No issues of this magazine found.</p>}
      <ReleaseList releases={results} {...list} />

      {other.length > 0 && (
        <>
          <button
            type="button"
            className={`${BUTTON} my-3`}
            aria-expanded={showOther}
            onClick={() => setShowOther(!showOther)}
          >
            {showOther ? 'Hide' : 'Show'} {other.length} other releases
          </button>
          {showOther && <ReleaseList releases={other} {...list} />}
        </>
      )}
    </section>
  );
};
