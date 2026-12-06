"""FastAPI 后端：静态页 + /api/process 调色接口。"""

import base64
import hashlib
import json
import os
import shutil
import tempfile
from collections import OrderedDict
from pathlib import Path

import cv2
import numpy as np
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from . import grade, scenes, segment
from . import video as videomod

app = FastAPI(title="自适应滤镜 Demo")

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
MAX_SIDE = 1280  # 处理前限制最长边，控制耗时
MAX_IMAGE_BYTES = 25 * 1024 * 1024
MAX_VIDEO_BYTES = 100 * 1024 * 1024

# 分割结果缓存：参数面板反复调色时，同一张图不必重跑分割模型（最慢的一步）。
_SEG_CACHE = OrderedDict()
_SEG_CACHE_MAX = 8


def _read_image(data: bytes) -> np.ndarray:
    arr = np.frombuffer(data, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("无法解码图片")
    h, w = img.shape[:2]
    scale = MAX_SIDE / max(h, w)
    if scale < 1.0:
        img = cv2.resize(img, (int(w * scale), int(h * scale)),
                         interpolation=cv2.INTER_AREA)
    return img


def _segment_cached(data: bytes, img: np.ndarray) -> dict:
    key = hashlib.md5(data).hexdigest()
    seg = _SEG_CACHE.get(key)
    if seg is None:
        seg = segment.segment(img)
        _SEG_CACHE[key] = seg
        if len(_SEG_CACHE) > _SEG_CACHE_MAX:
            _SEG_CACHE.popitem(last=False)
    _SEG_CACHE.move_to_end(key)
    return seg


def _to_b64(img_bgr: np.ndarray) -> str:
    ok, buf = cv2.imencode(".jpg", img_bgr, [cv2.IMWRITE_JPEG_QUALITY, 90])
    return "data:image/jpeg;base64," + base64.b64encode(buf).decode()


@app.post("/api/process")
async def process(
    image: UploadFile = File(...),
    style: str = Form("natural"),
    strength: float = Form(1.0),
    protect_skin: bool = Form(True),
    overrides: str = Form(""),
):
    try:
        data = await image.read(MAX_IMAGE_BYTES + 1)
        if len(data) > MAX_IMAGE_BYTES:
            return JSONResponse({"error": "图片不能超过 25 MB"}, status_code=413)
        img = _read_image(data)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)

    ov = None
    if overrides:
        try:
            ov = json.loads(overrides)
        except json.JSONDecodeError:
            return JSONResponse({"error": "overrides 不是合法 JSON"}, status_code=400)

    try:
        seg = _segment_cached(data, img)
    except OSError as e:
        # The model is fetched lazily on first use. Keep network/cache failures
        # actionable for local users instead of returning an opaque HTML 500.
        detail = str(e).splitlines()[0][:240] if str(e) else type(e).__name__
        return JSONResponse(
            {"error": (
                "本地分割模型加载失败。首次调色需要从 Hugging Face 下载模型；"
                "请检查网络或代理设置后重试。模型下载地址："
                f"{segment.MODEL_NAME}。详情：{detail}"
            )},
            status_code=503,
        )
    info = scenes.build(img, seg["ratios"], style, seg.get("snow_ratio", 0.0))
    plan = scenes.apply_overrides(info["plan"], ov)
    out = grade.grade(img, seg, plan, float(strength), bool(protect_skin))
    overlay = segment.visualize(img, seg)

    return {
        "scene": info["scene"],
        "scene_label": info["scene_label"],
        "style_label": info["style_label"],
        "ratios": {k: round(v, 3) for k, v in seg["ratios"].items()},
        "stats": {k: round(v, 3) for k, v in info["stats"].items()},
        "controls": scenes.controls_from_plan(plan, seg["ratios"]),
        "original": _to_b64(img),
        "result": _to_b64(out),
        "segmentation": _to_b64(overlay),
    }


@app.post("/api/process_video")
async def process_video_ep(
    video: UploadFile = File(...),
    style: str = Form("natural"),
    strength: float = Form(1.0),
    protect_skin: bool = Form(True),
    side_by_side: bool = Form(True),
):
    tmpdir = tempfile.mkdtemp()
    ext = os.path.splitext(video.filename or "")[1] or ".mp4"
    in_path = os.path.join(tmpdir, "in" + ext)
    out_path = os.path.join(tmpdir, "out.mp4")
    data = await video.read(MAX_VIDEO_BYTES + 1)
    if len(data) > MAX_VIDEO_BYTES:
        shutil.rmtree(tmpdir, ignore_errors=True)
        return JSONResponse({"error": "视频不能超过 100 MB"}, status_code=413)
    with open(in_path, "wb") as fh:
        fh.write(data)

    try:
        # 离线处理放线程池，避免阻塞事件循环；限分辨率/分割频率控制耗时
        await run_in_threadpool(
            videomod.process_video, in_path, out_path,
            style, float(strength), bool(protect_skin),
            4, 720, 0.6, bool(side_by_side), 0)
    except SystemExit as e:
        shutil.rmtree(tmpdir, ignore_errors=True)
        return JSONResponse({"error": str(e)}, status_code=400)

    return FileResponse(out_path, media_type="video/mp4", filename="graded.mp4",
                        background=BackgroundTask(shutil.rmtree, tmpdir, ignore_errors=True))


app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="static")
