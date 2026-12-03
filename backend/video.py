"""视频自适应调色（v1）。

策略（防闪烁是关键）：
1. 颜色锁定全片：在参考帧上确定场景/风格/调色参数，并把白平衡/色阶/雪增益等
   "数据相关量"冻结(state)，套用到每一帧 —— 颜色不会逐帧跳。
2. mask 周期更新 + 时间平滑：每 N 帧跑一次分割，帧间对 mask 做 EMA 平滑并保持，
   减少区域边界抖动。

用法：
    python -m backend.video 输入.mp4 输出.mp4 [--style hasselblad] [--strength 1.0]
        [--seg-every 3] [--max-side 960] [--side-by-side] [--max-frames N]
"""

import argparse

import cv2
import numpy as np

from . import grade, scenes, segment


def _resize(frame, max_side):
    h, w = frame.shape[:2]
    s = max_side / max(h, w)
    if s < 1.0:
        frame = cv2.resize(frame, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    return frame


def _smooth_masks(prev, new, alpha):
    """对每个区域 mask 做 EMA 平滑：smoothed = alpha*new + (1-alpha)*prev。"""
    if prev is None:
        return {k: v.copy() for k, v in new.items()}
    out = {}
    for k, v in new.items():
        out[k] = alpha * v + (1 - alpha) * prev[k] if k in prev else v.copy()
    return out


def process_video(in_path, out_path, style="natural", strength=1.0, protect_skin=True,
                  seg_every=3, max_side=960, ema=0.6, side_by_side=False, max_frames=0):
    cap = cv2.VideoCapture(in_path)
    if not cap.isOpened():
        raise SystemExit(f"无法打开视频: {in_path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    if max_frames:
        total = min(total, max_frames) if total else max_frames

    # 参考帧（取中间一帧）确定方案 + 冻结颜色 state
    ref_idx = (total // 2) if total else 0
    cap.set(cv2.CAP_PROP_POS_FRAMES, ref_idx)
    ok, ref = cap.read()
    if not ok:
        raise SystemExit("读取参考帧失败")
    ref = _resize(ref, max_side)
    seg_ref = segment.segment(ref)
    info = scenes.build(ref, seg_ref["ratios"], style, seg_ref.get("snow_ratio", 0.0))
    plan = info["plan"]
    state = {}
    grade.grade(ref, seg_ref, plan, strength, protect_skin, state=state)  # 填充 state
    print(f"场景={info['scene_label']} 风格={info['style_label']} "
          f"fps={fps:.0f} 帧≈{total or '?'} 已锁定颜色")

    # 输出尺寸 + 编码器（优先 H.264/avc1，浏览器可直接播；不行退回 mp4v）
    h, w = ref.shape[:2]
    out_w = w * 2 if side_by_side else w
    writer = None
    for cc in ("avc1", "mp4v"):
        cand = cv2.VideoWriter(out_path, cv2.VideoWriter_fourcc(*cc), fps, (out_w, h))
        if cand.isOpened():
            writer = cand
            break
        cand.release()
    if writer is None:
        raise SystemExit("无法创建视频写出器")

    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
    prev_masks = None
    i = 0
    while True:
        ok, frame = cap.read()
        if not ok or (max_frames and i >= max_frames):
            break
        frame = _resize(frame, max_side)

        if i % seg_every == 0:                       # 周期跑分割
            seg = segment.segment(frame)
            prev_masks = _smooth_masks(prev_masks, seg["regions"], ema)
        # 用平滑后的 mask（非分割帧则沿用上一次，content 移动靠 EMA 跟随）
        seg_use = {"regions": prev_masks}
        out = grade.grade(frame, seg_use, plan, strength, protect_skin, state=state)

        writer.write(np.hstack([frame, out]) if side_by_side else out)
        i += 1
        if i % 30 == 0:
            print(f"  已处理 {i} 帧")

    cap.release()
    writer.release()
    print(f"完成：{out_path}（{i} 帧）")
    return i


def main():
    ap = argparse.ArgumentParser(description="视频自适应调色 v1")
    ap.add_argument("input")
    ap.add_argument("output")
    ap.add_argument("--style", default="natural")
    ap.add_argument("--strength", type=float, default=1.0)
    ap.add_argument("--no-protect-skin", action="store_true")
    ap.add_argument("--seg-every", type=int, default=3, help="每 N 帧跑一次分割")
    ap.add_argument("--max-side", type=int, default=960, help="处理分辨率上限（长边）")
    ap.add_argument("--ema", type=float, default=0.6, help="mask 时间平滑系数")
    ap.add_argument("--side-by-side", action="store_true", help="输出原图|调色后对比")
    ap.add_argument("--max-frames", type=int, default=0, help="最多处理帧数(0=全部)")
    a = ap.parse_args()
    process_video(a.input, a.output, a.style, a.strength, not a.no_protect_skin,
                  a.seg_every, a.max_side, a.ema, a.side_by_side, a.max_frames)


if __name__ == "__main__":
    main()
