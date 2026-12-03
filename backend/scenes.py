"""场景判定与调色策略预设。

根据分割区域比例 + 全局亮度/饱和/色偏判定场景，给出一组"完整效果"的调色
参数（强度=1 时的目标）。再叠加用户选的风格方向。
"""

import cv2
import numpy as np

# ---- 区域调色"积木"（完整效果，后续被强度缩放） ----

def _sky(strength=1.0):
    return {
        "contrast": 0.04 * strength,
        "hue_targets": [
            {"center": 215, "width": 70, "sat": 0.18 * strength,
             "hue_shift": 0.0, "light": -0.03 * strength},
        ],
    }


def _water(strength=1.0):
    # 去绿增清透：青蓝提饱和、轻微往蓝偏、压一点绿
    return {
        "tint": -0.03 * strength,
        "hue_targets": [
            {"center": 190, "width": 60, "sat": 0.12 * strength,
             "hue_shift": 4.0 * strength, "light": 0.02 * strength},
        ],
    }


def _vegetation(strength=1.0):
    # 去荧光绿：降一点绿饱和、往自然绿偏（远离黄绿）、压一点亮
    return {
        "hue_targets": [
            {"center": 110, "width": 55, "sat": -0.10 * strength,
             "hue_shift": 6.0 * strength, "light": -0.03 * strength},
        ],
    }


def _skin_gentle(strength=1.0):
    return {
        "warmth": 0.06 * strength,
        "saturation": 0.03 * strength,
        "shadows": 0.06 * strength,
    }


def _snow(strength=1.0):
    # 雪：目标是干净亮白、不带杂色。强力去饱和清掉残留色偏 + 轻提亮更白，
    # 压高光保纹理不过曝。色偏由 _neutralize_region 先拉正，这里不再加 tint。
    # 亮度与色偏由 grade._whiten_snow 自适应处理；这里只做去饱和清杂色 + 保纹理。
    return {
        "saturation": -0.60 * strength,   # 强去饱和，去掉蓝/紫等杂色
        "highlights": 0.05 * strength,    # 仅轻微软压最亮处，避免死白丢纹理
        "contrast": 0.02 * strength,
    }


# ---- 5 个场景策略 ----

def scene_plan(scene: str) -> dict:
    if scene == "portrait":
        # 人像：自动校正温和，避免脸部噪点/过曝（肤色另有保护）
        return {
            "auto": {"wb": 0.4, "levels": 0.4, "clarity": 0.2, "vibrance": 0.15},
            "global": {"exposure": 0.07, "contrast": 0.04, "saturation": 0.04},
            "regions": {"person": _skin_gentle(0.7), "sky": _sky(0.5),
                        "vegetation": _vegetation(0.6)},
        }
    if scene == "beach_sky":
        return {
            "auto": {"wb": 0.45, "levels": 0.6, "clarity": 0.4, "vibrance": 0.28},
            "global": {"contrast": 0.07, "saturation": 0.08},
            "regions": {"sky": _sky(1.0), "water": _water(1.0),
                        "person": _skin_gentle(0.6)},
        }
    if scene == "forest":
        return {
            "auto": {"wb": 0.45, "levels": 0.55, "clarity": 0.35, "vibrance": 0.20},
            "global": {"contrast": 0.06, "saturation": 0.04},
            "regions": {"vegetation": _vegetation(1.0), "sky": _sky(0.6)},
        }
    if scene == "night":
        # 夜景要"纯净"而不是"发灰"：压实黑场（黑就是黑，别提亮暗部，否则发灰发蒙），
        # 让灯光保持亮（不压高光），加点对比和色彩。白平衡弱一些，别把暖色灯光中和掉。
        return {
            "auto": {"wb": 0.25, "levels": 0.45, "clarity": 0.15, "vibrance": 0.22},
            "global": {"shadows": -0.12, "contrast": 0.10, "saturation": 0.05},
            "regions": {},
        }
    if scene == "snow":
        # 雪景：高光中性白平衡，但 wb_clamp 收紧到冷偏安全区，禁止把雪推暖发红
        # （R 增益≤1.08、B 增益≥0.93）；vibrance 很低，避免放大残留色偏；不加 warmth。
        return {
            "auto": {"wb": 0.45, "wb_mode": "highlight", "wb_clamp": [0.93, 1.08],
                     "levels": 0.4, "clarity": 0.22, "vibrance": 0.08},
            # 不做全局高光压制：雪本身就是高光区，压了会发暗，雪要亮白
            "global": {"contrast": 0.05},
            "regions": {"snow": _snow(1.0), "sky": _sky(0.6),
                        "person": _skin_gentle(0.6)},
        }
    # general / 自然增强兜底
    return {
        "auto": {"wb": 0.5, "levels": 0.55, "clarity": 0.3, "vibrance": 0.22},
        "global": {"contrast": 0.05, "saturation": 0.07},
        "regions": {"sky": _sky(0.8), "water": _water(0.7),
                    "vegetation": _vegetation(0.7), "person": _skin_gentle(0.6)},
    }


SCENE_LABELS = {
    "portrait": "人像 / Vlog",
    "beach_sky": "海边 / 天空",
    "forest": "森林 / 植被",
    "night": "夜景",
    "snow": "雪景",
    "general": "通用",
}


# ---- 6 个风格方向：叠在场景策略的 global 上 ----

# 风格：global 叠加到全局；regions 合并进各内容区域；auto_mult 缩放自动校正；
# grain 加胶片颗粒。简单风格只用 global。
STYLES = {
    "natural": {"label": "自然增强"},
    "travel": {"label": "旅行通透", "global": {"contrast": 0.06, "saturation": 0.10}},
    "sport": {"label": "运动高能", "global": {"contrast": 0.12, "saturation": 0.12}},
    "cinematic": {"label": "电影感",
                  "global": {"contrast": 0.10, "saturation": -0.06, "warmth": 0.05}},
    "night_clear": {"label": "夜景清透", "global": {"shadows": 0.15, "highlights": 0.10}},
    "portrait_friendly": {"label": "人像友好",
                          "global": {"contrast": -0.04, "saturation": -0.05, "warmth": 0.04}},
    "snow_clean": {"label": "雪景清透",
                   "global": {"warmth": -0.06, "saturation": -0.03, "highlights": 0.10}},
    # 胶片·柯达金200：暖金基调 + 褪色阴影 + 柔对比 + 颗粒，并分区微调
    "film_gold": {
        "label": "胶片·柯达金200",
        "global": {"warmth": 0.12, "tint": 0.02, "shadows": 0.12,
                   "contrast": -0.03, "saturation": 0.02, "highlights": 0.05},
        "auto_mult": {"levels": 0.6, "clarity": 0.5, "vibrance": 0.5},  # 弱化数码通透感
        "grain": 0.5,
        "regions": {
            # 暖金肤色
            "person": {"warmth": 0.06, "saturation": 0.03},
            # 天空：蓝降饱和、偏暖（金200 的天不那么艳蓝）
            "sky": {"hue_targets": [{"center": 215, "width": 70,
                                     "sat": -0.14, "hue_shift": 0.0, "light": 0.0}]},
            # 植被：往暖黄绿偏、轻降饱和
            "vegetation": {"hue_targets": [{"center": 110, "width": 55,
                                            "sat": -0.06, "hue_shift": -6.0, "light": 0.0}]},
        },
    },
    # 哈苏自然色（路线A 参数化近似）：准、克制、平滑。收敛数码增强 + 多锚点 HSL 塑形。
    "hasselblad": {
        "label": "哈苏自然色",
        "global": {
            "warmth": 0.04, "saturation": -0.07, "contrast": 0.02, "highlights": 0.08,
            "hue_targets": [
                {"center": 25,  "width": 45, "sat": -0.05, "hue_shift": 0.0, "light": 0.0},   # 橙/肤
                {"center": 110, "width": 55, "sat": -0.10, "hue_shift": 4.0, "light": -0.02}, # 绿，去荧光偏自然
                {"center": 215, "width": 70, "sat": -0.12, "hue_shift": 0.0, "light": 0.0},   # 蓝天去青降艳
                {"center": 0,   "width": 30, "sat": -0.05, "hue_shift": 0.0, "light": 0.0},   # 红克制
            ],
        },
        "auto_mult": {"levels": 0.6, "clarity": 0.35, "vibrance": 0.35},  # 去数码锐利/通透感
        "regions": {
            "person": {"warmth": 0.04, "saturation": -0.04},   # 肤色暖中性、降高饱和
            "sky": {"hue_targets": [{"center": 215, "width": 70,
                                     "sat": -0.12, "hue_shift": 0.0, "light": 0.0}]},
            "vegetation": {"hue_targets": [{"center": 110, "width": 55,
                                           "sat": -0.08, "hue_shift": 4.0, "light": 0.0}]},
        },
    },
}

STYLE_LABELS = {k: v["label"] for k, v in STYLES.items()}


def analyze(image_bgr: np.ndarray) -> dict:
    """全局统计：亮度、饱和、蓝偏。"""
    hsv = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2HSV)
    brightness = float(hsv[:, :, 2].mean() / 255.0)
    saturation = float(hsv[:, :, 1].mean() / 255.0)
    b = float(image_bgr[:, :, 0].mean())
    r = float(image_bgr[:, :, 2].mean())
    blue_cast = (b - r) / 255.0
    return {"brightness": brightness, "saturation": saturation,
            "blue_cast": blue_cast}


def estimate_quality(image_bgr: np.ndarray) -> float:
    """估计画面质量 0..1（低=分辨率低/噪点多）。用于自动收敛增强、避免放大缺陷。"""
    h, w = image_bgr.shape[:2]
    # 分辨率分：短边 <360 偏低，>720 视为足够
    res_q = float(np.clip((min(h, w) - 360) / (720 - 360), 0.0, 1.0))
    # 噪点分：Immerkaer 高通核估计噪声 sigma（0..255 尺度），越小越干净
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    k = np.array([[1, -2, 1], [-2, 4, -2], [1, -2, 1]], np.float32)
    conv = cv2.filter2D(gray, -1, k)
    sigma = float(np.abs(conv).sum() * np.sqrt(0.5 * np.pi) /
                  (6.0 * max((w - 2) * (h - 2), 1)))
    noise_q = float(np.clip(1 - (sigma - 3) / (12 - 3), 0.0, 1.0))
    return round(min(res_q, noise_q), 3)        # 取较差者，保守


def damp_enhancement(plan: dict, q: float) -> dict:
    """质量低时只调小增强类参数（去灰/鲜艳/色阶/对比），判断类（白平衡/曝光）不动。"""
    if q >= 0.99:
        return plan
    plan = {**plan, "auto": dict(plan.get("auto", {})),
            "global": dict(plan.get("global", {}))}
    a = plan["auto"]
    a["clarity"] = a.get("clarity", 0.0) * (0.30 + 0.70 * q)    # 去灰最易放大噪点
    a["vibrance"] = a.get("vibrance", 0.0) * (0.40 + 0.60 * q)
    a["levels"] = a.get("levels", 0.0) * (0.60 + 0.40 * q)
    g = plan["global"]
    g["contrast"] = g.get("contrast", 0.0) * (0.70 + 0.30 * q)
    return plan


def detect_scene(ratios: dict, stats: dict) -> str:
    """按优先级判定场景。"""
    person = ratios.get("person", 0)
    sky = ratios.get("sky", 0)
    water = ratios.get("water", 0)
    veg = ratios.get("vegetation", 0)
    snow = stats.get("snow_ratio", 0.0)

    if stats["brightness"] < 0.28:
        return "night"
    # 雪占比高就判雪景：用"雪像素比例"比全局饱和更可靠（蓝天会抬高全局饱和）
    if snow > 0.30:
        return "snow"
    if person > 0.15:
        return "portrait"
    if sky + water > 0.35:
        return "beach_sky"
    if veg > 0.30:
        return "forest"
    return "general"


def _merge_region(base: dict, delta: dict) -> dict:
    """把风格的区域调整合并进场景的区域配方：标量相加，hue_targets 追加。"""
    out = dict(base)
    for k, v in delta.items():
        if k == "hue_targets":
            out["hue_targets"] = list(base.get("hue_targets", [])) + list(v)
        elif isinstance(v, (int, float)):
            out[k] = out.get(k, 0.0) + v
        else:
            out[k] = v
    return out


def apply_style(plan: dict, style: str) -> dict:
    """把风格叠到 plan：global 相加、auto 缩放、regions 合并、可选颗粒。"""
    spec = STYLES.get(style, {})
    plan = {**plan,
            "global": dict(plan.get("global", {})),
            "auto": dict(plan.get("auto", {})),
            "regions": dict(plan.get("regions", {}))}
    # 全局也用 merge：支持标量相加 + hue_targets 追加（哈苏风格靠全局 HSL 塑形）
    plan["global"] = _merge_region(plan["global"], spec.get("global", {}))
    for k, m in spec.get("auto_mult", {}).items():
        if k in plan["auto"]:
            plan["auto"][k] = plan["auto"][k] * m
    for region, delta in spec.get("regions", {}).items():
        plan["regions"][region] = _merge_region(plan["regions"].get(region, {}), delta)
    if spec.get("grain"):
        plan["grain"] = spec["grain"]
    return plan


def build(image_bgr: np.ndarray, ratios: dict, style: str, snow_ratio: float = 0.0) -> dict:
    """组装：判定场景 -> 取策略 -> 叠风格。返回 {scene, scene_label, style_label, plan}。"""
    stats = analyze(image_bgr)
    stats["snow_ratio"] = round(float(snow_ratio), 3)
    stats["quality"] = estimate_quality(image_bgr)
    scene = detect_scene(ratios, stats)
    plan = apply_style(scene_plan(scene), style)
    plan = damp_enhancement(plan, stats["quality"])   # 低质量自动收敛增强
    return {
        "scene": scene,
        "scene_label": SCENE_LABELS.get(scene, scene),
        "style_label": STYLE_LABELS.get(style, style),
        "stats": stats,
        "plan": plan,
    }


# ---- 参数面板：override 合并 + 控件导出 ----

AUTO_KEYS = ["wb", "levels", "clarity", "vibrance"]
GLOBAL_KEYS = ["exposure", "contrast", "saturation", "warmth", "tint",
               "shadows", "highlights"]
REGION_ORDER = ["sky", "snow", "water", "vegetation", "person", "structure"]


def _default_region_block(region: str) -> dict:
    """某区域在当前场景策略里没被调时，用这个默认配方（满量），供用户在面板里加。"""
    return {
        "sky": _sky(1.0),
        "snow": _snow(1.0),
        "water": _water(1.0),
        "vegetation": _vegetation(1.0),
        "person": _skin_gentle(1.0),
        "structure": {"contrast": 0.06},
    }.get(region, {})


def _scale_region_block(p: dict, f: float) -> dict:
    """按系数 f 缩放一个区域配方里的所有数值（含 hue_targets）。"""
    out = {}
    for k, v in p.items():
        if k == "hue_targets":
            out[k] = [{**t,
                       "sat": t.get("sat", 0.0) * f,
                       "hue_shift": t.get("hue_shift", 0.0) * f,
                       "light": t.get("light", 0.0) * f} for t in v]
        elif isinstance(v, (int, float)):
            out[k] = v * f
        else:
            out[k] = v
    return out


def apply_overrides(plan: dict, ov: dict) -> dict:
    """把前端参数面板的 override 合并进 plan。

    ov = {auto:{...}, global:{...}, region_scale:{region: factor}}。
    auto 只改数值键（保留 wb_mode）；global 整体替换；region_scale 缩放区域配方。
    """
    if not ov:
        return plan
    plan = {**plan, "auto": dict(plan.get("auto", {})),
            "global": dict(plan.get("global", {})),
            "regions": dict(plan.get("regions", {}))}
    for k, v in (ov.get("auto") or {}).items():
        if k in AUTO_KEYS:
            plan["auto"][k] = float(v)
    if "global" in ov and ov["global"] is not None:
        plan["global"] = {k: float(v) for k, v in ov["global"].items()
                          if k in GLOBAL_KEYS}
    for region, factor in (ov.get("region_scale") or {}).items():
        # 场景已调的区域：缩放其配方；场景没调的区域：用默认配方按系数注入
        base = plan["regions"].get(region) or _default_region_block(region)
        if base:
            plan["regions"][region] = _scale_region_block(base, float(factor))
    return plan


def controls_from_plan(plan: dict, ratios=None) -> dict:
    """导出参数面板初始值：auto/global 数值 + 区域列表。

    区域列表 = 场景已调的区域(默认系数1.0) ∪ 画面里识别到的区域(默认系数0.0，
    即不动、可由用户拖上去添加)。这样无论什么场景，只要画面有内容就能分区调。
    """
    auto = plan.get("auto", {})
    g = plan.get("global", {})
    in_plan = plan.get("regions", {})
    ratios = ratios or {}
    regions = []
    for r in REGION_ORDER:
        used = r in in_plan
        detected = ratios.get(r, 0.0) > 0.05
        if used or detected:
            regions.append({"key": r, "value": 1.0 if used else 0.0})
    return {
        "auto": {k: round(float(auto.get(k, 0.0)), 3) for k in AUTO_KEYS},
        "global": {k: round(float(g.get(k, 0.0)), 3) for k in GLOBAL_KEYS},
        "regions": regions,
    }
