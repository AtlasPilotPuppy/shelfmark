import type { MagazineRelease } from '../../types';
import { BUTTON } from './shared';

export interface GrabOutcome {
  ok: boolean;
  text: string;
}

const megabytes = (bytes: number): string => `${Math.round(bytes / 1048576)} MB`;

const details = (release: MagazineRelease): string =>
  [
    release.indexer,
    release.protocol,
    megabytes(release.size),
    release.age === null ? null : `${release.age} d`,
    release.seeders === null ? null : `${release.seeders} seeders`,
    release.is_winner ? 'best match' : null,
    release.is_blocklisted ? 'blocklisted' : null,
    release.dropped_reason ? `filtered: ${release.dropped_reason}` : null,
  ]
    .filter(Boolean)
    .join(' · ');

export const ReleaseList = ({
  releases,
  busyToken,
  outcomes,
  onGrab,
}: {
  releases: MagazineRelease[];
  busyToken: string | null;
  outcomes?: Record<string, GrabOutcome>;
  onGrab: (token: string, title: string) => void;
}) => (
  <ul>
    {releases.map((release, index) => {
      const outcome = release.token ? outcomes?.[release.token] : undefined;
      let label = 'Grab';
      if (busyToken === release.token) label = 'Grabbing…';
      else if (outcome?.ok) label = 'Grabbed';
      return (
        <li
          key={release.token ?? `${release.title}-${index}`}
          className="flex items-center justify-between gap-3 border-t border-(--border-muted) py-2"
        >
          <div className="min-w-0">
            <div className={release.dropped_reason ? 'opacity-60' : undefined}>
              <p className="text-sm break-words">{release.title}</p>
              <p className="text-xs opacity-70">{details(release)}</p>
            </div>
            {outcome && (
              <p role="status" className="text-xs font-medium">
                {outcome.text}
              </p>
            )}
          </div>
          {release.token && (
            <button
              type="button"
              className={BUTTON}
              disabled={busyToken !== null || outcome?.ok}
              onClick={() => onGrab(release.token ?? '', release.title)}
            >
              {label}
            </button>
          )}
        </li>
      );
    })}
  </ul>
);
