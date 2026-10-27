/** Live incident feed: keeps the active incidents current over the WebSocket and drives the alarm. */
import {
  type ReactNode,
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { type Incident, api, freshAccessToken } from "./api";
import { disableSound, enableSound, startAlarm, stopAlarm } from "./alarm";

const RECONNECT_MIN_MS = 1000;
const RECONNECT_MAX_MS = 15000;

interface LiveState {
  /** Open and acknowledged incidents, newest first. */
  active: Incident[];
  connected: boolean;
  soundOn: boolean;
  toggleSound: () => Promise<void>;
  /** Changes whenever an incident is created or updated, so pages can refetch. */
  version: number;
  /** Apply a response from an action immediately, without waiting for the socket. */
  apply: (incident: Incident) => void;
}

const LiveContext = createContext<LiveState | null>(null);

function isActive(incident: Incident): boolean {
  return incident.status === "open" || incident.status === "acknowledged";
}

function upsert(list: Incident[], incident: Incident): Incident[] {
  const rest = list.filter((i) => i.id !== incident.id);
  return isActive(incident) ? [incident, ...rest].sort((a, b) => b.id - a.id) : rest;
}

export function LiveProvider({ children }: { children: ReactNode }) {
  const [active, setActive] = useState<Incident[]>([]);
  const [connected, setConnected] = useState(false);
  const [soundOn, setSoundOn] = useState(false);
  const [version, setVersion] = useState(0);
  const stopped = useRef(false);

  const loadActive = useCallback(async () => {
    const [open, acknowledged] = await Promise.all([
      api.incidents({ status: "open", limit: 100 }),
      api.incidents({ status: "acknowledged", limit: 100 }),
    ]);
    setActive([...open.items, ...acknowledged.items].sort((a, b) => b.id - a.id));
  }, []);

  useEffect(() => {
    stopped.current = false;
    let socket: WebSocket | null = null;
    let retryTimer: number | undefined;
    let delay = RECONNECT_MIN_MS;

    const connect = async () => {
      const token = await freshAccessToken();
      if (stopped.current || !token) return;
      const scheme = window.location.protocol === "https:" ? "wss" : "ws";
      socket = new WebSocket(`${scheme}://${window.location.host}/api/v1/ws/events`);
      socket.onopen = () => socket?.send(JSON.stringify({ token }));
      socket.onmessage = (message) => {
        const event = JSON.parse(message.data as string);
        if (event.type === "ready") {
          delay = RECONNECT_MIN_MS;
          setConnected(true);
          void loadActive(); // anything missed while disconnected
          setVersion((v) => v + 1);
        } else if (event.type === "incident_created" || event.type === "incident_updated") {
          setActive((list) => upsert(list, event.incident as Incident));
          setVersion((v) => v + 1);
        }
      };
      socket.onclose = () => {
        setConnected(false);
        if (stopped.current) return;
        retryTimer = window.setTimeout(connect, delay);
        delay = Math.min(delay * 2, RECONNECT_MAX_MS);
      };
    };

    void connect();
    return () => {
      stopped.current = true;
      window.clearTimeout(retryTimer);
      socket?.close();
    };
  }, [loadActive]);

  const hasOpen = active.some((i) => i.status === "open");
  useEffect(() => {
    if (soundOn && hasOpen) startAlarm();
    else stopAlarm();
    return stopAlarm;
  }, [soundOn, hasOpen]);

  const toggleSound = useCallback(async () => {
    if (soundOn) {
      disableSound();
      setSoundOn(false);
    } else {
      setSoundOn(await enableSound());
    }
  }, [soundOn]);

  const apply = useCallback((incident: Incident) => {
    setActive((list) => upsert(list, incident));
    setVersion((v) => v + 1);
  }, []);

  const value = useMemo(
    () => ({ active, connected, soundOn, toggleSound, version, apply }),
    [active, connected, soundOn, toggleSound, version, apply],
  );
  return <LiveContext.Provider value={value}>{children}</LiveContext.Provider>;
}

export function useLive(): LiveState {
  const value = useContext(LiveContext);
  if (!value) throw new Error("useLive must be used inside LiveProvider");
  return value;
}
