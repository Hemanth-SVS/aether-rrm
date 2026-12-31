import { useEffect, useState } from 'react';
import { API_BASE_URL } from '../config';

/**
 * Connects to FastAPI Server-Sent Events (/api/v1/stream) for live telemetry ticks.
 * Falls back gracefully to polling status if SSE drops or is unavailable.
 */
export const useLiveStream = (onEvent) => {
  const [streamStatus, setStreamStatus] = useState(() =>
    typeof EventSource === 'undefined' ? 'polling' : 'connecting',
  );
  const [lastEvent, setLastEvent] = useState(null);

  useEffect(() => {
    if (typeof EventSource === 'undefined') {
      return undefined;
    }

    let closed = false;
    const es = new EventSource(`${API_BASE_URL}/stream`);

    es.addEventListener('connected', () => {
      if (!closed) setStreamStatus('live');
    });

    es.addEventListener('telemetry', (evt) => {
      if (closed) return;
      try {
        const parsed = JSON.parse(evt.data);
        setLastEvent({ type: 'telemetry', ...parsed });
        setStreamStatus('live');
        if (onEvent) onEvent('telemetry', parsed);
      } catch {
        // ignore malformed chunk
      }
    });

    es.addEventListener('rollback', (evt) => {
      if (closed) return;
      try {
        const parsed = JSON.parse(evt.data);
        setLastEvent({ type: 'rollback', ...parsed });
        if (onEvent) onEvent('rollback', parsed);
      } catch {
        // ignore
      }
    });

    es.onerror = () => {
      if (!closed) setStreamStatus('polling');
    };

    return () => {
      closed = true;
      es.close();
    };
  }, [onEvent]);

  return { streamStatus, lastEvent };
};
