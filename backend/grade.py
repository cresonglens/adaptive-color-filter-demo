"""调色算子与分区应用。

所有运算在 float32 的 BGR [0,255] 上做。一组"参数"描述的是**完整效果**，
强度滑杆通过 scale_params 把每个 delta 线性缩放（缩放参数，不是像素混合）。
"""

import cv2
import numpy as np

from . import segment

# 参数中性值（强度=0 时等同原图）
NEUTRAL = {
    "exposure": 0.0,      # 曝光，正=变亮（2**ev）
    "contrast": 0.0,      # 对比，-1..1
    "saturation": 0.0,    # 全局饱和，-1..1
    "warmth": 0.0,        # 色温，正=暖
    "tint": 0.0,          # 色调，正=偏绿
    "shadows": 0.0,       # 暗部提拉，正=提亮
    "highlights": 0.0,    # 高光压制，正=压暗
    "wb_gain": (1.0, 1.0, 1.0),  # BGR 通道增益（白平衡）
    "hue_targets": [],    # 选择性色相调整
}


def scale_params(p: dict, strength: float) -> dict:
    """把一组参数按强度缩放：标量 delta * strength，增益向 1 插值。"""
    out = dict(NEUTRAL)
    out.update({k: p.get(k, NEUTRAL[k]) for k in NEUTRAL})
    for k in ("exposure", "contrast", "saturation", "warmth", "tint",
              "shadows", "highlights"):
        out[k] = out[k] * strength
    b, g, r = out["wb_gain"]
    out["wb_gain"] = (1 + (b - 1) * strength,
                      1 + (g - 1) * strength,
                      1 + (r - 1) * strength)
    out["hue_targets"] = [
        {**t,
         "sat": t.get("sat", 0.0) * strength,
         "hue_shift": t.get("hue_shift", 0.0) * strength,
         "light": t.get("light", 0.0) * strength}
        for t in p.get("hue_targets", [])
    ]
    return out


def _apply_params(img: np.ndarray, p: dict) -> np.ndarray:
    """把一组（已缩放的）参数作用到整张图，返回新图 float32。"""
    out = img.copy()

    # 1) 白平衡：色温/色调 + 通道增益
    warmth, tint = p["warmth"], p["tint"]
    bg, gg, rg = p["wb_gain"]
    out[:, :, 2] *= rg * (1 + 0.30 * warmth)            # R
    out[:, :, 0] *= bg * (1 - 0.30 * warmth)            # B
    out[:, :, 1] *= gg * (1 + 0.20 * tint)              # G

    # 2) 曝光
    if p["exposure"]:
        out *= 2.0 ** p["exposure"]

    # 3) 暗部提拉 / 高光压制（按亮度加权）
    if p["shadows"] or p["highlights"]:
        lum = out.mean(axis=2, keepdims=True) / 255.0
        lum = np.clip(lum, 0, 1)
        shadow_w = (1 - lum) ** 2
        highlight_w = lum ** 2
        out += p["shadows"] * 80.0 * shadow_w
        out -= p["highlights"] * 80.0 * highlight_w

    # 4) 对比（绕中灰）
    if p["contrast"]:
        out = (out - 127.5) * (1 + p["contrast"]) + 127.5

    out = np.clip(out, 0, 255)

    # 5) 选择性色相调整 + 全局饱和（在 HSV 上）
    if p["saturation"] or p["hue_targets"]:
        hsv = cv2.cvtColor(out.astype(np.uint8), cv2.COLOR_BGR2HSV).astype(np.float32)
        h, s, v = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
        for t in p["hue_targets"]:
            center = t["center"] / 2.0          # 输入用 0..360，OpenCV 是 0..179
            width = t.get("width", 30) / 2.0
            d = np.abs((h - center + 90) % 180 - 90)
            w = np.clip(1 - d / max(width, 1e-3), 0, 1)
            s += s * t["sat"] * w
            h[:] = (h + t["hue_shift"] / 2.0 * w) % 180
            v += v * t["light"] * w
        if p["saturation"]:
            s *= (1 + p["saturation"])
        hsv[:, :, 0] = h
        hsv[:, :, 1] = np.clip(s, 0, 255)
        hsv[:, :, 2] = np.clip(v, 0, 255)
        out = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR).astype(np.float32)

    return np.clip(out, 0, 255)


# 默认自适应自动校正强度（强度=1 时；再被用户强度和场景权重缩放）
DEFAULT_AUTO = {"wb": 0.5, "levels": 0.55, "clarity": 0.3, "vibrance": 0.22}


def _auto_correct(img: np.ndarray, auto: dict, strength: float, state=None) -> np.ndarray:
    """自适应自动校正：根据本图统计做白平衡/色阶/去灰/vibrance。

    每一项都按 (场景权重 * 用户强度) 缩放，所以强度=0 时基本等同原图。
    state（视频用）：传入 dict 时，白平衡增益与色阶黑白场只在首帧计算并缓存，
    其余帧复用，保证整片颜色锁定不闪烁。
    """
    out = img.copy()

    # 1) 自动白平衡，去色偏。grayworld（低饱和像素估计）/ highlight（雪景高光中性）。
    w = auto.get("wb", 0.0) * strength
    if w > 0:
        if state is not None and "wb_gains" in state:
            gains = state["wb_gains"]
        else:
            if auto.get("wb_mode") == "highlight":
                lum = out[:, :, 0] * 0.114 + out[:, :, 1] * 0.587 + out[:, :, 2] * 0.299
                sel = out[lum >= np.percentile(lum, 85)]
            else:
                mx = out.max(axis=2)
                sat = (mx - out.min(axis=2)) / (mx + 1e-3)
                sel = out[sat <= np.percentile(sat, 50)]
            means = (sel.reshape(-1, 3).mean(axis=0) if sel.shape[0] > 100
                     else out.reshape(-1, 3).mean(axis=0))
            gains = means.mean() / np.maximum(means, 1e-3)
            lo, hi = auto.get("wb_clamp", (0.85, 1.18))
            gains = np.clip(gains, lo, hi)
            if state is not None:
                state["wb_gains"] = gains
        out = np.clip(out * (1 + (gains - 1) * w), 0, 255)

    # 2) 自动色阶：按亮度 0.5/99.5 分位拉黑白场（三通道同一映射保色相）。
    w = auto.get("levels", 0.0) * strength
    if w > 0:
        if state is not None and "levels" in state:
            lo, hi = state["levels"]
        else:
            lum = out[:, :, 0] * 0.114 + out[:, :, 1] * 0.587 + out[:, :, 2] * 0.299
            lo, hi = np.percentile(lum, 0.5), np.percentile(lum, 99.5)
            if state is not None:
                state["levels"] = (lo, hi)
        if hi - lo > 1:
            stretched = np.clip((out - lo) * (255.0 / (hi - lo)), 0, 255)
            out = out * (1 - w) + stretched * w

    # 3) 去灰 / 局部对比（CLAHE 作用在 Lab 的 L 通道）——“通透感”最强的一招。
    w = auto.get("clarity", 0.0) * strength
    if w > 0:
        lab = cv2.cvtColor(np.clip(out, 0, 255).astype(np.uint8), cv2.COLOR_BGR2LAB)
        L = lab[:, :, 0]
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        Lc = clahe.apply(L).astype(np.float32)
        lab[:, :, 0] = np.clip(L * (1 - w) + Lc * w, 0, 255).astype(np.uint8)
        out = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR).astype(np.float32)

    # 4) Vibrance：只提不够鲜艳的颜色，已饱和区基本不动，更跳但不廉价。
    w = auto.get("vibrance", 0.0) * strength
    if w > 0:
        hsv = cv2.cvtColor(np.clip(out, 0, 255).astype(np.uint8),
                           cv2.COLOR_BGR2HSV).astype(np.float32)
        sat = hsv[:, :, 1]
        boost = w * (1 - sat / 255.0)
        hsv[:, :, 1] = np.clip(sat * (1 + boost), 0, 255)
        out = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR).astype(np.float32)

    return np.clip(out, 0, 255)


def _whiten_snow(img: np.ndarray, mask: np.ndarray, strength: float, state=None) -> np.ndarray:
    """把雪区调成干净亮白：自适应中和色偏 + 自适应增白。

    state（视频用）：雪区增益首帧计算并缓存，其余帧复用，避免雪色逐帧跳。
    """
    if strength <= 0 or mask.max() <= 0:
        return img
    if state is not None and "snow_gains" in state:
        gains = state["snow_gains"]
    else:
        sel = img[mask > 0.5].reshape(-1, 3)
        if sel.shape[0] < 100:
            return img
        means = sel.mean(axis=0)
        neutral = np.clip(means.mean() / np.maximum(means, 1e-3), 0.82, 1.20)
        lum = sel[:, 0] * 0.114 + sel[:, 1] * 0.587 + sel[:, 2] * 0.299
        lift = np.clip(242.0 / max(np.percentile(lum, 90), 1.0), 1.0, 1.5)
        gains = neutral * lift            # 原始增益（未乘强度）
        if state is not None:
            state["snow_gains"] = gains
    graded = np.clip(img * (1 + (gains - 1) * strength), 0, 255)
    return _composite(img, graded, mask)


def _composite(base, graded, region_mask, protect_mask=None):
    """把 graded 按 region_mask 合成进 base，protect_mask 区域不被改动。"""
    eff = region_mask.copy()
    if protect_mask is not None:
        eff = eff * (1 - protect_mask)
    eff = eff[:, :, None]
    return base * (1 - eff) + graded * eff


def grade(image_bgr: np.ndarray, seg: dict, plan: dict,
          strength: float, protect_skin: bool, state=None) -> np.ndarray:
    """主入口：按场景策略对各区域调色。

    plan 形如 {"global": {...}, "regions": {"sky": {...}, ...}}。
    state（视频用）：传入 dict 则白平衡/色阶/雪增益首帧算、其余帧复用，颜色锁定不闪。
    """
    img = image_bgr.astype(np.float32)
    ones = np.ones(img.shape[:2], dtype=np.float32)

    # 肤色 mask：始终计算。两个用途分开——
    #   保护：把皮肤从全局/风景调色里排除（protect_skin 开关控制）；
    #   渲染：把肤色参数精准作用在皮肤像素上（而非整个人含衣服头发）。
    person_mask = seg["regions"].get("person")
    skin = (segment.skin_mask(image_bgr, person_mask)
            if person_mask is not None and person_mask.max() > 0 else None)
    protect = skin if (protect_skin and skin is not None) else None

    # 0) 自适应自动校正（白平衡/色阶/去灰/vibrance），肤色受保护时排除皮肤
    auto = plan.get("auto", DEFAULT_AUTO)
    graded = _auto_correct(img, auto, strength, state=state)
    img = _composite(img, graded, ones, protect_mask=protect)

    # 1) 全局调整（肤色受保护时排除皮肤）
    g = scale_params(plan.get("global", {}), strength)
    graded = _apply_params(img, g)
    img = _composite(img, graded, ones, protect_mask=protect)

    # 2) 分区调整。person 用自身温和参数作用在人身上；其余区域排除皮肤，
    #    避免风景调色溢到脸上。雪区先做自适应中和去色偏（蓝/紫都拉正）。
    region_params = plan.get("regions", {})
    for region in ("snow", "sky", "water", "vegetation", "structure", "person"):
        mask = seg["regions"].get(region)
        if mask is None or mask.max() <= 0:
            continue
        # 只要画面有雪就中和它的色偏（即使场景没判成雪），从根上消除发紫
        if region == "snow":
            img = _whiten_snow(img, mask, 0.9 * strength, state=state)
        params = region_params.get(region)
        if not params:
            continue
        scaled = scale_params(params, strength)
        graded = _apply_params(img, scaled)
        if region == "person":
            # 肤色渲染：作用在肤色 mask（而非整个人），且不被保护排除
            target = skin if skin is not None else mask
            img = _composite(img, graded, target)
        else:
            img = _composite(img, graded, mask, protect_mask=protect)

    # 3) 胶片颗粒（如风格指定）：单色细噪点，叠在最后
    grain = plan.get("grain", 0.0) * strength
    if grain > 0:
        h, w = img.shape[:2]
        noise = np.random.default_rng(0).standard_normal((h, w)).astype(np.float32)
        img = np.clip(img + noise[:, :, None] * grain * 6.0, 0, 255)

    return np.clip(img, 0, 255).astype(np.uint8)
