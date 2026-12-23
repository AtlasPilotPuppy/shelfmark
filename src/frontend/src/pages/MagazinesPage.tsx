import { useCallback, useRef, useState, type FormEvent } from 'react';
import { Link, useLocation, useSearchParams } from 'react-router-dom';

import { MagazineSearch } from '../components/magazines/MagazineSearch';
import { ReleaseList } from '../components/magazines/ReleaseList';
import { BUTTON, errorText } from '../components/magazines/shared';
import { useMountEffect } from '../hooks/useMountEffect';
import {
  getMagazineIssues,
  getMagazines,
  grabMagazineRelease,
  magazineCoverUrl,
  magazineIssueCoverUrl,
  magazineIssueFileUrl,
  searchMagazineIssue,
} from '../services/api';
import type { Magazine, MagazineIssue, MagazineSearchResult } from '../types';

const issueLabel = (issue: MagazineIssue): string => {
  if (issue.year && issue.month) {
    return new Date(Date.UTC(issue.year, issue.month - 1, issue.day || 1)).toLocaleDateString(
      undefined,
      { year: 'numeric', month: 'long', day: issue.day ? 'numeric' : undefined, timeZone: 'UTC' },
    );
  }
  return issue.title || (issue.number ? `Issue ${issue.number}` : `Issue ${issue.id}`);
};

const Cover = ({ src }: { src: string | null }) =>
  src ? (
    <img src={src} alt="" loading="lazy" className="aspect-3/4 w-full rounded-md object-cover" />
  ) : (
    <div className="aspect-3/4 w-full rounded-md bg-(--bg-soft)" />
  );

export const MagazinesPage = ({ isAdmin }: { isAdmin: boolean }) => {
  const [magazines, setMagazines] = useState<Magazine[] | null>(null);
  const [selected, setSelected] = useState<Magazine | null>(null);
  const [issues, setIssues] = useState<MagazineIssue[] | null>(null);
  const [searched, setSearched] = useState<MagazineIssue | null>(null);
  const [releases, setReleases] = useState<MagazineSearchResult | null>(null);
  const [busyToken, setBusyToken] = useState<string | null>(null);
  const [message, setMessage] = useState('');
  // Answers that arrive after the user moved on are dropped.
  const issuesRequest = useRef(0);
  const searchRequest = useRef(0);
  const [params, setParams] = useSearchParams();
  const query = params.get('q')?.trim() ?? '';
  // A new history entry searches again, even for the same words.
  const { key: visit } = useLocation();
  const searchBox = useRef<HTMLInputElement>(null);

  const loadMagazines = () => {
    getMagazines()
      .then((data) => setMagazines(data.magazines))
      .catch((error: unknown) => setMessage(errorText(error)));
  };

  useMountEffect(() => {
    loadMagazines();
    if (!query) searchBox.current?.focus();
  });

  const closeSearch = () => {
    searchRequest.current += 1;
    setSearched(null);
    setReleases(null);
  };

  const openMagazine = useCallback((magazine: Magazine | null) => {
    issuesRequest.current += 1;
    searchRequest.current += 1;
    const request = issuesRequest.current;
    setSelected(magazine);
    setIssues(null);
    setSearched(null);
    setReleases(null);
    setMessage('');
    if (!magazine) return;
    getMagazineIssues(magazine.id)
      .then((data) => {
        if (request === issuesRequest.current) setIssues(data.issues);
      })
      .catch((error: unknown) => setMessage(errorText(error)));
  }, []);

  const search = async (issue: MagazineIssue) => {
    searchRequest.current += 1;
    const request = searchRequest.current;
    setSearched(issue);
    setReleases(null);
    setMessage('');
    try {
      const result = await searchMagazineIssue(issue.id);
      if (request === searchRequest.current) setReleases(result);
    } catch (error) {
      if (request === searchRequest.current) {
        setMessage(errorText(error));
        setSearched(null);
      }
    }
  };

  const searchByName = (name: string) => {
    openMagazine(null);
    setParams(name ? { q: name } : {});
  };

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    searchByName(searchBox.current?.value.trim() ?? '');
  };

  const grab = async (token: string, title: string) => {
    setBusyToken(token);
    setMessage('');
    try {
      await grabMagazineRelease(token);
      closeSearch();
      setMessage(`Pressarr is downloading "${title}".`);
    } catch (error) {
      setMessage(errorText(error));
    } finally {
      setBusyToken(null);
    }
  };

  return (
    <main className="mx-auto min-h-screen max-w-6xl px-4 py-6">
      <div className="mb-4 flex items-center gap-3">
        {selected ? (
          <button type="button" className={BUTTON} onClick={() => openMagazine(null)}>
            All magazines
          </button>
        ) : (
          <Link to="/" className={BUTTON}>
            Back to books
          </Link>
        )}
        <h1 className="text-xl font-semibold">{selected ? selected.title : 'Magazines'}</h1>
      </div>

      {message && (
        <p role="status" className="mb-4 rounded-md border border-(--border-muted) p-3 text-sm">
          {message}
        </p>
      )}

      {!selected && (
        <form role="search" className="mb-4 flex gap-2" onSubmit={submit}>
          <input
            key={query}
            ref={searchBox}
            type="search"
            defaultValue={query}
            maxLength={200}
            aria-label="Search magazines"
            placeholder="Search magazines, e.g. National Geographic"
            className="min-w-0 flex-1 rounded-md border border-(--border-muted) bg-transparent px-3 py-2"
          />
          <button type="submit" className={BUTTON}>
            Search
          </button>
        </form>
      )}

      {query && (
        // Stays mounted behind an open magazine, so going back does not search again.
        <div hidden={selected !== null}>
          <MagazineSearch
            key={`${visit} ${query}`}
            query={query}
            isAdmin={isAdmin}
            onPickTitle={searchByName}
            onGrabbed={loadMagazines}
          />
        </div>
      )}

      {!selected && (
        <>
          <h2 className="mb-2 font-medium">Tracked by Pressarr</h2>
          {magazines === null && !message && <p>Loading…</p>}
          {magazines?.length === 0 && <p>Pressarr is not tracking any magazines.</p>}
          <ul className="grid grid-cols-2 gap-4 sm:grid-cols-4 lg:grid-cols-6">
            {magazines?.map((magazine) => (
              <li key={magazine.id}>
                <button
                  type="button"
                  className="hover-surface w-full rounded-md p-2 text-left"
                  onClick={() => openMagazine(magazine)}
                >
                  <Cover src={magazine.has_cover ? magazineCoverUrl(magazine.id) : null} />
                  <span className="mt-2 block text-sm font-medium">{magazine.title}</span>
                  <span className="block text-xs opacity-70">
                    {magazine.available_count} of {magazine.issue_count} issues
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </>
      )}

      {selected && searched && (
        <section className="mb-6 rounded-md border border-(--border-muted) p-3">
          <div className="mb-2 flex items-center justify-between gap-3">
            <h2 className="font-medium">Releases for {issueLabel(searched)}</h2>
            <button type="button" className={BUTTON} onClick={closeSearch}>
              Close
            </button>
          </div>
          {releases === null && <p className="text-sm">Searching… this can take a minute.</p>}
          {releases?.auto_grabbed && (
            <p className="mb-2 text-sm">
              Pressarr grabbed “{releases.auto_grabbed}” automatically.
            </p>
          )}
          {releases && releases.indexer_error_count > 0 && (
            <p className="mb-2 text-sm">
              Some indexers failed ({releases.indexer_error_count}); results may be incomplete.
            </p>
          )}
          {releases?.results.length === 0 && <p className="text-sm">Nothing found.</p>}
          <ReleaseList
            releases={releases?.results ?? []}
            busyToken={busyToken}
            onGrab={(token, title) => void grab(token, title)}
          />
        </section>
      )}

      {selected && (
        <>
          {issues === null && !message && <p>Loading…</p>}
          {issues?.length === 0 && <p>No issues yet.</p>}
          <ul className="grid grid-cols-2 gap-4 sm:grid-cols-4 lg:grid-cols-6">
            {issues?.map((issue) => (
              <li key={issue.id} className="flex flex-col gap-1">
                <Cover src={issue.has_cover ? magazineIssueCoverUrl(issue.id) : null} />
                <span className="text-sm font-medium">{issueLabel(issue)}</span>
                <span className="text-xs opacity-70">{issue.status}</span>
                {issue.file && (
                  <a className={`${BUTTON} text-center`} href={magazineIssueFileUrl(issue.id)}>
                    Download
                  </a>
                )}
                {isAdmin && (
                  <button type="button" className={BUTTON} onClick={() => void search(issue)}>
                    Search
                  </button>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </main>
  );
};
