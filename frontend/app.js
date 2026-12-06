const $ = (id) => document.getElementById(id);
let selectedFile = null;
let isVideo = false;
let panelState = null;   // {auto:{}, global:{}, region_scale:{}}，null=未建/需重建

const drop = $("drop"), fileInput = $("file");

// drop 本身是 <label>，点击会由浏览器自动打开文件框，不要再手动 .click()，否则弹两次。
drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("drag"); });
drop.addEventListener("dragleave", () => drop.classList.remove("drag"));
drop.addEventListener("drop", (e) => {
  e.preventDefault(); drop.classList.remove("drag");
  if (e.dataTransfer.files.length) setFile(e.dataTransfer.files[0]);
});
fileInput.addEventListener("change", () => {
  if (fileInput.files.length) setFile(fileInput.files[0]);
});

function setFile(f) {
  selectedFile = f;
  isVideo = (f.type || "").startsWith("video");
  $("dropText").textContent = f.name + (isVideo ? "（视频）" : "");
  $("run").textContent = isVideo ? "开始调色（视频较慢）" : "开始调色";
  $("run").disabled = false;
}

// 控件：图片支持实时；视频较慢，只在点按钮时处理
$("strength").addEventListener("input", (e) => {
  $("strengthVal").textContent = Math.round(e.target.value * 100) + "%";
  if (!isVideo && hasResult()) liveProcess();
});
$("style").addEventListener("change", () => { if (!isVideo && hasResult()) process(null, true); });
$("protect").addEventListener("change", () => { if (!isVideo && hasResult()) liveProcess(); });
$("run").addEventListener("click", () => (isVideo ? processVideo() : process(null, true)));
$("reset").addEventListener("click", () => process(null, true));

// 前后对比滑块
const slider = $("slider");
slider.addEventListener("input", () => {
  $("beforeImg").style.clipPath = `inset(0 ${100 - slider.value}% 0 0)`;
});

function hasResult() { return !$("compare").hidden; }

// ---- 请求：latest-wins，避免拖动时请求堆积 ----
let inflight = false, queued = null;
function liveProcess() { process(panelState, false); }

async function process(overrides, rebuildPanel) {
  if (!selectedFile) return;
  if (inflight) { queued = { overrides, rebuildPanel }; return; }
  inflight = true;
  setStatus(rebuildPanel ? "分析画面中…（首次需下载分割模型）" : "调色中…");

  const fd = new FormData();
  fd.append("image", selectedFile);
  fd.append("style", $("style").value);
  fd.append("strength", $("strength").value);
  fd.append("protect_skin", $("protect").checked);
  if (overrides) fd.append("overrides", JSON.stringify(overrides));

  try {
    const res = await fetch("/api/process", { method: "POST", body: fd });
    const data = await readApiResponse(res);
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    render(data, rebuildPanel);
    setStatus("完成");
  } catch (err) {
    setStatus("错误：" + requestError(err));
  } finally {
    inflight = false;
    if (queued) { const q = queued; queued = null; process(q.overrides, q.rebuildPanel); }
  }
}

async function processVideo() {
  if (!selectedFile) return;
  setStatus("视频处理中…（离线处理，较慢，请耐心等待）");
  $("run").disabled = true;

  // 立刻清掉上一次的照片/视频结果，避免处理期间旧画面还留在页面上
  $("empty").hidden = true;
  $("compare").hidden = true;
  $("seg").hidden = true;
  $("panel").hidden = true;
  $("meta").innerHTML = "";
  document.querySelector("main").classList.remove("has-panel");
  $("videoview").hidden = true;
  $("resultVideo").removeAttribute("src");
  $("resultVideo").load();

  const fd = new FormData();
  fd.append("video", selectedFile);
  fd.append("style", $("style").value);
  fd.append("strength", $("strength").value);
  fd.append("protect_skin", $("protect").checked);
  fd.append("side_by_side", true);
  try {
    const res = await fetch("/api/process_video", { method: "POST", body: fd });
    if (!res.ok) {
      const e = await readApiResponse(res);
      throw new Error(e.error || `HTTP ${res.status}`);
    }
    const blob = await res.blob();
    const resultUrl = URL.createObjectURL(blob);
    $("resultVideo").src = resultUrl;
    $("downloadVideo").href = resultUrl;
    $("videoview").hidden = false;
    setStatus("完成");
  } catch (err) {
    setStatus("错误：" + requestError(err));
  } finally {
    $("run").disabled = false;
  }
}

function render(d, rebuildPanel) {
  $("afterImg").src = d.result;
  $("downloadImage").href = d.result;
  $("downloadImage").download = "自适应滤镜-调色结果.jpg";
  $("downloadImage").textContent = "下载调色后图片";
  $("beforeImg").src = d.original;
  $("segImg").src = d.segmentation;
  $("beforeImg").style.clipPath = "inset(0 50% 0 0)";
  slider.value = 50;
  $("empty").hidden = true;
  $("videoview").hidden = true;
  $("compare").hidden = false;
  $("seg").hidden = false;

  const ratios = Object.entries(d.ratios)
    .filter(([, v]) => v > 0.02)
    .sort((a, b) => b[1] - a[1])
    .map(([k, v]) => `${labelRegion(k)} ${(v * 100).toFixed(0)}%`)
    .join("、") || "—";

  const lowq = d.stats.quality !== undefined && d.stats.quality < 0.7
    ? `<div class="chip warn">低质量图：已自动降低增强强度</div>` : "";
  $("meta").innerHTML = `
    <div class="chip">识别场景：<b>${d.scene_label}</b></div>
    <div class="chip">风格：<b>${d.style_label}</b></div>
    <div class="chip">主要内容：${ratios}</div>
    <div class="chip">亮度 ${d.stats.brightness} · 饱和 ${d.stats.saturation}</div>
    ${lowq}`;

  if (rebuildPanel && d.controls) buildPanel(d.controls);
}

function labelRegion(k) {
  return { sky: "天空", snow: "雪地", person: "人", vegetation: "植被",
           water: "水面", structure: "结构/地面" }[k] || k;
}
function setStatus(t) { $("status").textContent = t; }

function requestError(err) {
  if (/^HTTP 5\d\d/.test(err?.message || "")) {
    return `${err.message}：后端处理失败。请查看运行 run.bat 的终端窗口中的 Python 错误详情。`;
  }
  if (err instanceof TypeError && /fetch/i.test(err.message)) {
    return "无法连接调色后端。请确认服务正在运行；本地运行请用 run.bat 启动，并访问 http://127.0.0.1:8000。直接打开 HTML 或使用 GitHub Pages 无法处理图片。";
  }
  return err?.message || "请求失败";
}

async function readApiResponse(res) {
  const body = await res.text();
  if (!body) return {};
  try {
    return JSON.parse(body);
  } catch {
    const detail = body.replace(/\s+/g, " ").trim().slice(0, 180);
    throw new Error(`HTTP ${res.status}${detail ? `：${detail}` : ""}`);
  }
}

// ---- 参数面板 ----
const AUTO_DEFS = [
  { key: "wb", label: "白平衡", min: 0, max: 1, step: 0.05 },
  { key: "levels", label: "自动色阶", min: 0, max: 1, step: 0.05 },
  { key: "clarity", label: "去灰", min: 0, max: 1, step: 0.05 },
  { key: "vibrance", label: "鲜艳度", min: 0, max: 1, step: 0.05 },
];
const GLOBAL_DEFS = [
  { key: "exposure", label: "曝光", min: -0.5, max: 0.5, step: 0.02 },
  { key: "contrast", label: "对比", min: -0.5, max: 0.5, step: 0.02 },
  { key: "saturation", label: "饱和", min: -0.5, max: 0.5, step: 0.02 },
  { key: "warmth", label: "暖色", min: -0.5, max: 0.5, step: 0.02 },
  { key: "tint", label: "色调(绿/品红)", min: -0.5, max: 0.5, step: 0.02 },
  { key: "shadows", label: "暗部", min: -0.5, max: 0.5, step: 0.02 },
  { key: "highlights", label: "高光", min: -0.5, max: 0.5, step: 0.02 },
];
const REGION_LABELS = { sky: "天空", snow: "雪地", water: "水面",
                        vegetation: "植被", person: "人/肤色", structure: "结构" };

function buildPanel(controls) {
  panelState = {
    auto: { ...controls.auto },
    global: { ...controls.global },
    region_scale: Object.fromEntries(controls.regions.map((r) => [r.key, r.value])),
  };

  const body = $("panelBody");
  body.innerHTML = "";

  body.appendChild(makeGroup("自动校正", AUTO_DEFS.map((d) =>
    makeSlider(d, panelState.auto[d.key],
      (v) => { panelState.auto[d.key] = v; liveProcess(); }, fmt2))));

  body.appendChild(makeGroup("全局", GLOBAL_DEFS.map((d) =>
    makeSlider(d, panelState.global[d.key],
      (v) => { panelState.global[d.key] = v; liveProcess(); }, fmtSigned))));

  if (controls.regions.length) {
    body.appendChild(makeGroup("分区强度（× 倍数）", controls.regions.map((r) => {
      const def = { key: r.key, label: REGION_LABELS[r.key] || r.key,
                    min: 0, max: 2, step: 0.05 };
      return makeSlider(def, r.value,
        (v) => { panelState.region_scale[r.key] = v; liveProcess(); }, fmt2);
    })));
  }

  $("panel").hidden = false;
  document.querySelector("main").classList.add("has-panel");
}

function makeGroup(title, sliders) {
  const g = document.createElement("div");
  g.className = "pgroup";
  const h = document.createElement("h4");
  h.textContent = title;
  g.appendChild(h);
  sliders.forEach((s) => g.appendChild(s));
  return g;
}

function makeSlider(def, value, onChange, fmt) {
  const wrap = document.createElement("div");
  wrap.className = "pslider";
  const lab = document.createElement("div");
  lab.className = "lab";
  const valEl = document.createElement("b");
  valEl.textContent = fmt(value);
  lab.innerHTML = `<span>${def.label}</span>`;
  lab.appendChild(valEl);
  const input = document.createElement("input");
  input.type = "range";
  input.min = def.min; input.max = def.max; input.step = def.step; input.value = value;
  input.addEventListener("input", () => {
    const v = parseFloat(input.value);
    valEl.textContent = fmt(v);
    onChange(v);
  });
  wrap.appendChild(lab);
  wrap.appendChild(input);
  return wrap;
}

const fmt2 = (v) => v.toFixed(2);
const fmtSigned = (v) => (v > 0 ? "+" : "") + v.toFixed(2);
