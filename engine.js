// The unmodified recognition Worker is loaded from the pinned TinyASR demo.
let worker, capture, committed = [], draft = [], fault = "";
let onResponse;
let model = "fa.tzf";
const loaded = new Set();
async function selectModel(mode) {
    // Persian v2 supports English code switching in the same sentence.
    const file = mode === "English" ? "en-ru-uk.tzf" : "fa.tzf";
    mixed = mode === "Mixed";
    if (mixed && !loaded.has("en-ru-uk.tzf")) {
        await selectModel("English");
        mixed = true;
    }
    if (!loaded.has(file)) {
        const buf = await bytes('/TinyASR/models/' + file + '.gz', true);
        await request({type:"model", file, buf}, "loaded", [buf]);
        loaded.add(file);
    }
    model = file;
}

async function bytes(url, gzip = false) {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
    const body = gzip ? response.body.pipeThrough(new DecompressionStream("gzip")) : response.body;
    return new Response(body).arrayBuffer();
}

async function wasm(name) {
    const relaxed = await bytes(`/TinyASR/web/${name}-relaxed.wasm`);
    return WebAssembly.validate(relaxed) ? relaxed : bytes(`/TinyASR/web/${name}.wasm`);
}

function request(message, expected, transfer = []) {
    return new Promise((resolve, reject) => {
        const timer = setTimeout(() => {
            onResponse = null;
            reject(new Error(`TinyASR timed out waiting for ${expected}`));
        }, 20000);
        onResponse = message => {
            if (message.type !== expected && message.type !== "error") return;
            clearTimeout(timer);
            onResponse = null;
            if (message.type === "error") reject(new Error(message.text));
            else resolve(message);
        };
        worker.postMessage(message, transfer);
    });
}

async function boot() {
    const upstream = await fetch("/TinyASR/web/index.html");
    const doc = new DOMParser().parseFromString(await upstream.text(), "text/html");
    const script = id => doc.getElementById(id).textContent;
    const workerUrl = URL.createObjectURL(new Blob(
        [script("threads-src"), script("worker-src")], { type: "text/javascript" }
    ));
    worker = new Worker(workerUrl);
    URL.revokeObjectURL(workerUrl);
    worker.onerror = event => {
        fault = event.message;
        onResponse?.({ type: "error", text: fault });
    };
    worker.onmessage = ({ data }) => {
        if (data.type === "error") fault = data.text;
        if (data.type === "events") applyEvents(data);
        onResponse?.(data);
    };
    const threads = crossOriginIsolated ? Math.min(4, navigator.hardwareConcurrency || 1) : 1;
    const [main, mt, vad, para, buf] = await Promise.all([
        wasm("tinyasr"),
        threads > 1 ? wasm("tinyasr-mt").catch(() => null) : null,
        bytes("/TinyASR/models/silero_vad.onnx.gz", true),
        bytes("/TinyASR/models/tinypar.tpar.gz", true),
        bytes(`/TinyASR/models/${model}.gz`, true)
    ]);
    await request({ type: "init", wasm: main, mt, vad, para, threads, helper: script("helper-src") }, "ready");
    await request({ type: "model", file: model, buf }, "loaded", [buf]);
    loaded.add(model);
}

function applyEvents({ reset, ev }) {
    if (reset) { committed = []; draft = []; }
    for (const event of ev) {
        if (event.type === "partial") {
            draft = [...event.open, ...event.tail];
        } else if (event.type === "commit") {
            committed.push(...event.words);
            draft = [];
        } else if (event.type === "replace") {
            committed = [...event.words];
            draft = [];
        }
    }
}

function transcript(words) {
    let text = "";
    for (const word of words) {
        if (text && !word.join && !text.endsWith("\n") && !word.text.startsWith("\n")) text += " ";
        text += word.text;
    }
    return text.trim();
}

function preview() {
    if (fault) throw new Error(fault);
    return transcript([...committed, ...draft]);
}

let level = 0;
function push(x) {
    let power = 0;
    for (const sample of x) power += sample * sample;
    level = Math.min(1, Math.sqrt(power / x.length) * 10);

    if (mixed && recent) {
        if (recent.length < 1500) recent.push(x.slice());
        else recent = null;
    }
    worker.postMessage({ type: "audio", x }, [x.buffer]);
}

let mixed = false;
let recent = [];
function startSession() {
    recent = [];
    committed = [];
    draft = [];
    fault = "";
    worker.postMessage({ type: "start", file: model, lang: model === "en-ru-uk.tzf" ? "en" : "fa" });
}

async function listen() {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 } });
    let context;
    try {
        context = new AudioContext();
        await context.audioWorklet.addModule("pcm.js");
        const source = context.createMediaStreamSource(stream);
        const pcm = new AudioWorkletNode(context, "pcm", { numberOfOutputs: 0 });
        const input = { stream, context, source, pcm, drained: null };
        pcm.port.onmessage = ({ data }) => {
            if (data === "drained") input.drained?.();
            else push(data);
        };
        await context.resume();
        startSession();
        capture = input;
        source.connect(pcm);
    } catch (error) {
        for (const track of stream.getTracks()) track.stop();
        await context?.close();
        throw error;
    }
}

async function finish() {
    if (capture) {
        const input = capture;
        capture = null;
        input.source.disconnect();
        for (const track of input.stream.getTracks()) track.stop();
        await new Promise(resolve => {
            const timer = setTimeout(resolve, 350);
            input.drained = () => { clearTimeout(timer); resolve(); };
            input.pcm.port.postMessage("flush");
        });
        input.pcm.port.close();
        await input.context.close();
    }
    await request({ type: "stop" }, "stopped");
    if (fault) throw new Error(fault);
    const first = transcript(committed);
    // Re-decode short English-only utterances in mixed mode with the English pack.
    if (mixed && recent?.length && /[a-z]/i.test(first) && !/[آ-ی]/.test(first)) {
        const chunks = recent;
        recent = [];
        committed = [];
        draft = [];
        worker.postMessage({type:"start",file:"en-ru-uk.tzf",lang:"en"});
        for (const x of chunks) worker.postMessage({type:"audio",x},[x.buffer]);
        await request({type:"stop"},"stopped");
        return transcript(committed) || first;
    }
    recent = [];
    return first;
}
