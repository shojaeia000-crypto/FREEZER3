// Adapted from the TinyASR web demo. Flushes the last short buffer on release.
class Pcm extends AudioWorkletProcessor {
    constructor() {
        super();
        this.ratio = sampleRate / 16000;
        this.phase = 0;
        this.previousInput = 0;
        this.previousFiltered = 0;
        this.pending = [];
        this.port.onmessage = () => {
            this.emit();
            this.port.postMessage("drained");
        };
    }

    emit() {
        if (!this.pending.length) return;
        const chunk = Float32Array.from(this.pending);
        this.pending = [];
        this.port.postMessage(chunk, [chunk.buffer]);
    }

    process(inputs) {
        const input = inputs[0][0];
        if (!input) return true;
        const length = input.length;
        const filtered = new Float32Array(length);
        for (let i = 0; i < length; i++) {
            const before = i ? input[i - 1] : this.previousInput;
            const after = input[Math.min(i + 1, length - 1)];
            filtered[i] = this.ratio >= 2 ? (before + input[i] + after) / 3 : input[i];
        }
        let t = this.phase;
        while (t < length - 1) {
            const i = Math.floor(t);
            const before = i < 0 ? this.previousFiltered : filtered[i];
            this.pending.push(before + (filtered[i + 1] - before) * (t - i));
            t += this.ratio;
        }
        this.phase = t - length;
        this.previousInput = input[length - 1];
        this.previousFiltered = filtered[length - 1];
        if (this.pending.length >= 640) this.emit();
        return true;
    }
}

registerProcessor("pcm", Pcm);
