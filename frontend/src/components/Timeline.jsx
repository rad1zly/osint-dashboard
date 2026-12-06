import React, { useEffect, useState } from 'react';
import { DAY_MS } from '../mockGraph.js';

const DAY_LABELS = ['D-6', 'D-5', 'D-4', 'D-3', 'D-2', 'D-1', 'Hari ini'];

export default function Timeline({ day, onDay, range }) {
  const [playing, setPlaying] = useState(false);

  useEffect(() => {
    if (!playing) return;
    const id = setInterval(() => {
      onDay((d) => {
        if (d >= 7) {
          setPlaying(false);
          return 7;
        }
        return d + 1;
      });
    }, 1100);
    return () => clearInterval(id);
  }, [playing, onDay]);

  function togglePlay() {
    if (!playing && day >= 7) onDay(1);
    setPlaying((p) => !p);
  }

  return (
    <div className="timeline">
      <button
        className={`chip sm ${playing ? 'primary' : ''}`}
        onClick={togglePlay}
        title={playing ? 'Jeda animasi timeline' : 'Putar animasi perkembangan 7 hari'}
      >
        {playing ? '❚❚ Jeda' : '▶ Putar'}
      </button>

      <input
        type="range"
        min={1}
        max={7}
        step={1}
        value={day}
        aria-label="Pilih hari pada timeline"
        onChange={(e) => {
          setPlaying(false);
          onDay(Number(e.target.value));
        }}
      />

      <div className="tl-days">
        {DAY_LABELS.map((lbl, idx) => (
          <button
            key={lbl}
            className={`tl-day-btn ${day === idx + 1 ? 'active' : ''}`}
            onClick={() => {
              setPlaying(false);
              onDay(idx + 1);
            }}
          >
            {lbl}
          </button>
        ))}
      </div>

      <span className="tl-label">
        s/d{' '}
        {new Date(range.start + day * DAY_MS).toLocaleDateString('id-ID', {
          day: 'numeric',
          month: 'short',
        })}
      </span>
    </div>
  );
}
