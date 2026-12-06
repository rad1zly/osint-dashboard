import React from 'react';

export default function AccountIssueHistory({ issues, onOpen }) {
  if (!issues?.length) return null;
  return (
    <details className="account-issue-history">
      <summary>Semua isu akun ({issues.length})</summary>
      <ul className="lean-details" aria-label="Semua isu akun">
        {issues.map(({ name, activity, network_only: networkOnly }) => {
          const metrics = [
            [activity?.original, 'unggahan asli'], [activity?.reply, 'balasan'],
            [activity?.repost, 'repost'], [activity?.quote, 'kutipan'], [activity?.unknown, 'tipe belum diketahui'],
          ].filter(([count]) => count).map(([count, label]) => `${count.toLocaleString('id-ID')} ${label}`);
          return (
            <li key={name}>
              {onOpen && !networkOnly
                ? <button type="button" className="chip sm" onClick={() => onOpen(name)}>{name} ↗</button>
                : <span>{name}</span>}
              <span className="muted small">{networkOnly ? 'Terpantau dari interaksi' : metrics.join(' · ')}</span>
            </li>
          );
        })}
      </ul>
    </details>
  );
}
