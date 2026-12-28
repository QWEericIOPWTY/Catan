/**
 * Lightweight zero-asset Web Audio synthesizer for tabletop Catan cues.
 * Lazily initializes AudioContext on user gesture; zero idle CPU/battery cost.
 */

const MUTE_KEY = "catan_sound_muted_v1";

class SoundFX {
  constructor() {
    this.ctx = null;
    this.muted = false;
    try {
      this.muted = localStorage.getItem(MUTE_KEY) === "1";
    } catch (_) {}
  }

  isMuted() {
    return this.muted;
  }

  toggleMute() {
    this.muted = !this.muted;
    try {
      localStorage.setItem(MUTE_KEY, this.muted ? "1" : "0");
    } catch (_) {}
    if (!this.muted) this._tone(660, 0.08, "sine", 0.07);
    return this.muted;
  }

  _ensureCtx() {
    if (this.muted) return null;
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return null;
    if (!this.ctx) {
      try {
        this.ctx = new AudioCtx();
      } catch (_) {
        return null;
      }
    }
    if (this.ctx.state === "suspended") {
      this.ctx.resume().catch(() => {});
    }
    return this.ctx;
  }

  _tone(freq, dur, type = "sine", gainVal = 0.08, delay = 0) {
    const ctx = this._ensureCtx();
    if (!ctx) return;
    const now = ctx.currentTime + delay;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, now);
    gain.gain.setValueAtTime(0.0001, now);
    gain.gain.exponentialRampToValueAtTime(gainVal, now + 0.012);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + dur);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + dur + 0.02);
  }

  playTurn() {
    this._tone(523.25, 0.14, "triangle", 0.09, 0);
    this._tone(659.25, 0.18, "triangle", 0.09, 0.11);
  }

  playDice() {
    this._tone(240, 0.05, "triangle", 0.07, 0);
    this._tone(310, 0.05, "triangle", 0.07, 0.06);
    this._tone(420, 0.07, "sine", 0.06, 0.12);
  }

  playBuild() {
    this._tone(196, 0.09, "triangle", 0.1, 0);
    this._tone(392, 0.12, "sine", 0.07, 0.06);
  }

  playTrade() {
    this._tone(587.33, 0.11, "sine", 0.08, 0);
    this._tone(880, 0.16, "sine", 0.07, 0.09);
  }

  playRobber() {
    this._tone(260, 0.16, "sawtooth", 0.05, 0);
    this._tone(185, 0.24, "sawtooth", 0.06, 0.14);
  }

  playWin() {
    this._tone(523.25, 0.14, "triangle", 0.09, 0);
    this._tone(659.25, 0.14, "triangle", 0.09, 0.12);
    this._tone(783.99, 0.16, "triangle", 0.09, 0.24);
    this._tone(1046.5, 0.34, "triangle", 0.1, 0.36);
  }
}

export const soundFx = new SoundFX();
