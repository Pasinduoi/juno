// Turns what the mic hears into 16 kHz, 16-bit sound, 64 ms at a time.
class Mic extends AudioWorkletProcessor {
  constructor() { super(); this.step = sampleRate / 16000; this.at = 0; this.sum = 0; this.n = 0; this.out = new Int16Array(1024); this.filled = 0; }
  process([input]) {
    const sound = input[0];
    if (sound) for (const v of sound) {
      this.sum += v; this.n++; this.at++;
      if (this.at >= this.step) {
        this.at -= this.step;
        this.out[this.filled++] = Math.max(-1, Math.min(1, this.sum / this.n)) * 32767;
        this.sum = this.n = 0;
        if (this.filled === 1024) { this.port.postMessage(this.out.buffer, [this.out.buffer]); this.out = new Int16Array(1024); this.filled = 0; }
      }
    }
    return true;
  }
}
registerProcessor("mic", Mic);
