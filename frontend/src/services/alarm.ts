/** Repeating alarm tone. Browsers only allow audio after a user gesture, so it starts disabled. */

const BEEP_INTERVAL_MS = 1500;
const BEEP_LENGTH_S = 0.6;
const BEEP_HZ = 880;
const BEEP_GAIN = 0.2;

let context: AudioContext | null = null;
let timer: number | null = null;

function beep() {
  if (!context || context.state !== "running") return;
  const osc = context.createOscillator();
  const gain = context.createGain();
  osc.frequency.value = BEEP_HZ;
  gain.gain.value = BEEP_GAIN;
  gain.gain.exponentialRampToValueAtTime(0.001, context.currentTime + BEEP_LENGTH_S);
  osc.connect(gain).connect(context.destination);
  osc.start();
  osc.stop(context.currentTime + BEEP_LENGTH_S);
}

/** Call from a click handler. Resolves true when sound can play. */
export async function enableSound(): Promise<boolean> {
  try {
    context ??= new AudioContext();
    await context.resume();
    return context.state === "running";
  } catch {
    return false;
  }
}

export function disableSound() {
  stopAlarm();
  void context?.suspend();
}

export function startAlarm() {
  if (timer !== null) return;
  beep();
  timer = window.setInterval(beep, BEEP_INTERVAL_MS);
}

export function stopAlarm() {
  if (timer === null) return;
  window.clearInterval(timer);
  timer = null;
}
