"""语义分割：把画面按内容分成调色区域（天空/人/植被/水/结构地面）。

用 SegFormer (ADE20K, 150 类) 推理，再把 150 个细类按关键词归并成几个
"调色区域"。归并用类名匹配而不是硬编码类 id，避免版本差异导致错位。
"""

from functools import lru_cache

import cv2
import numpy as np
import torch
from PIL import Image

MODEL_NAME = "nvidia/segformer-b2-finetuned-ade-512-512"
INFER_SIZE = 640  # 推理分辨率（模型原生 512，适度提高以保边界细节）

# 调色区域 -> 该区域包含的 ADE20K 类名关键词（小写子串匹配）
REGION_KEYWORDS = {
    "sky": ["sky"],
    "person": ["person"],
    "vegetation": ["tree", "grass", "plant", "palm", "flower", "field"],
    "water": ["water", "sea", "river", "lake", "waterfall", "pool", "fountain"],
    "structure": [
        "building", "house", "wall", "road", "sidewalk", "earth", "floor",
        "path", "runway", "mountain", "rock", "sand", "hill", "skyscraper",
        "bridge", "fence",
    ],
}

# 区域可视化颜色 (BGR)，用于分割叠加图。
# 天空=深蓝、水面=青绿，刻意拉开区分度（两者都偏蓝时极易混淆）。
REGION_COLORS = {
    "sky": (255, 107, 47),       # 深蓝 #2f6bff
    "snow": (77, 169, 255),      # 橙 #ffa94d（白雪上醒目，与各色区分）
    "person": (90, 90, 240),     # 红 #f05a5a
    "vegetation": (90, 220, 90), # 绿 #5adc5a
    "water": (198, 198, 31),     # 青绿 #1fc6c6
    "structure": (140, 140, 140),
}


@lru_cache(maxsize=1)
def _load_model():
    from transformers import SegformerForSemanticSegmentation, SegformerImageProcessor

    processor = SegformerImageProcessor.from_pretrained(MODEL_NAME)
    processor.size = {"height": INFER_SIZE, "width": INFER_SIZE}  # 提高推理分辨率
    model = SegformerForSemanticSegmentation.from_pretrained(MODEL_NAME)
    if torch.backends.mps.is_available():
        device = "mps"
    elif torch.cuda.is_available():
        device = "cuda"
    else:
        device = "cpu"
    model.to(device).eval()
    return processor, model, device


@lru_cache(maxsize=1)
def _region_to_class_ids():
    """把 REGION_KEYWORDS 解析成 {region: set(class_id)}，依赖模型的 id2label。"""
    _, model, _ = _load_model()
    id2label = model.config.id2label
    mapping = {region: set() for region in REGION_KEYWORDS}
    for class_id, label in id2label.items():
        label_l = str(label).lower()
        for region, keywords in REGION_KEYWORDS.items():
            if any(kw in label_l for kw in keywords):
                mapping[region].add(int(class_id))
    return mapping


def segment(image_bgr: np.ndarray) -> dict:
    """对一张 BGR 图做分割。

    返回 dict：
      label_map: HxW int 数组，每像素的 ADE20K 类 id
      regions:   {region: HxW float mask in [0,1]}（已羽化）
      ratios:    {region: 占画面比例}
    """
    processor, model, device = _load_model()
    h, w = image_bgr.shape[:2]
    image_rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
    pil = Image.fromarray(image_rgb)

    inputs = processor(images=pil, return_tensors="pt").to(device)
    with torch.no_grad():
        logits = model(**inputs).logits  # 1 x C x h' x w'

    # 上采样到原图尺寸再取 argmax
    upsampled = torch.nn.functional.interpolate(
        logits, size=(h, w), mode="bilinear", align_corners=False
    )
    label_map = upsampled.argmax(dim=1)[0].cpu().numpy().astype(np.int32)

    # 灰度引导图，用于边缘对齐的 mask 精修（让 mask 吸附到画面真实轮廓）
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0

    region_ids = _region_to_class_ids()

    # 雪的识别（ADE20K 无 snow 类）：
    hsv = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2HSV)
    V = hsv[:, :, 2].astype(np.float32) / 255.0
    S = hsv[:, :, 1].astype(np.float32) / 255.0
    not_sky = ~np.isin(label_map, list(region_ids["sky"]))      # 排除天空，免把灰白天当雪
    # ① 基础：较亮且不太饱和的像素（含轻微阴影雪），排除天空
    snow = ((V > 0.62) & (S < 0.22) & not_sky).astype(np.float32)
    # ② 关键修正：模型标成"水"的像素，若看着像雪（亮、不够饱和）就整片划归雪。
    #    真水通常更暗、更饱和，不会被误伤。
    water_raw0 = np.isin(label_map, list(region_ids["water"])).astype(np.float32)
    wm = water_raw0 > 0
    if wm.sum() > 200 and V[wm].mean() > 0.50 and S[wm].mean() < 0.42:
        snow = np.maximum(snow, water_raw0)
    snow_ratio = float(snow.mean())

    regions = {}
    ratios = {}
    total = float(h * w)
    for region, ids in region_ids.items():
        raw = np.isin(label_map, list(ids)).astype(np.float32)
        if region in ("water", "structure"):
            raw = raw * (1.0 - snow)        # 雪不算水/不算山体，归到雪区，避免重叠误判
        ratios[region] = float(raw.sum() / total)               # 占比用原始硬 mask
        regions[region] = _refine_mask(raw, gray)               # 混合用精修软 mask

    # 雪作为独立区域
    ratios["snow"] = snow_ratio
    regions["snow"] = _refine_mask(snow, gray)

    return {"label_map": label_map, "regions": regions, "ratios": ratios,
            "snow_ratio": snow_ratio}


def _guided_filter(guide: np.ndarray, src: np.ndarray, radius: int, eps: float):
    """导向滤波：以 guide(画面灰度) 为引导，把 src(mask) 的边缘对齐到画面边缘。"""
    box = lambda x: cv2.boxFilter(x, -1, (radius, radius))
    mean_g, mean_s = box(guide), box(src)
    cov_gs = box(guide * src) - mean_g * mean_s
    var_g = box(guide * guide) - mean_g * mean_g
    a = cov_gs / (var_g + eps)
    b = mean_s - a * mean_g
    return box(a) * guide + box(b)


def _refine_mask(mask: np.ndarray, gray: np.ndarray) -> np.ndarray:
    """边缘对齐精修：导向滤波贴合轮廓 + 轻羽化，取代单纯高斯糊边。"""
    if mask.max() <= 0:
        return mask
    h, w = mask.shape
    r = max(4, int(min(h, w) * 0.02))
    refined = _guided_filter(gray, mask, radius=r, eps=1e-4)
    refined = cv2.GaussianBlur(refined, (0, 0), sigmaX=max(1.0, min(h, w) * 0.003))
    return np.clip(refined, 0.0, 1.0)


def _feather(mask: np.ndarray, ksize: int = 0) -> np.ndarray:
    """对硬 mask 做高斯羽化，边缘平滑过渡，避免分区调色硬切。"""
    if mask.max() <= 0:
        return mask
    h, w = mask.shape
    if ksize <= 0:
        ksize = max(3, (int(min(h, w) * 0.01) | 1))  # 约 1% 短边，奇数
    blurred = cv2.GaussianBlur(mask, (ksize, ksize), 0)
    return np.clip(blurred, 0.0, 1.0)


def skin_mask(image_bgr: np.ndarray, person_mask: np.ndarray) -> np.ndarray:
    """在 person 区域内进一步用肤色色度收紧，得到肤色 mask（羽化）。

    person 分割含头发/衣服，肤色保护只需作用在皮肤上，所以用 YCrCb 肤色范围
    与 person mask 取交集。
    """
    if person_mask.max() <= 0:
        return np.zeros(image_bgr.shape[:2], dtype=np.float32)
    # YCrCb 的 Cr/Cb 偏移随 dtype 不同（uint8=128, float=0.5），阈值按 uint8 定，
    # 统一转 uint8 再算，避免传入 float 图时肤色 mask 全空。
    image_bgr = np.clip(image_bgr, 0, 255).astype(np.uint8)
    ycrcb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2YCrCb)
    cr = ycrcb[:, :, 1]
    cb = ycrcb[:, :, 2]
    skin = ((cr >= 135) & (cr <= 180) & (cb >= 85) & (cb <= 135)).astype(np.float32)
    skin = skin * (person_mask > 0.3)
    return _feather(skin)


def visualize(image_bgr: np.ndarray, seg: dict, alpha: float = 0.45) -> np.ndarray:
    """生成分割叠加可视化图（原图上半透明铺各区域颜色）。"""
    overlay = image_bgr.copy().astype(np.float32)
    color_layer = image_bgr.copy().astype(np.float32)
    for region, color in REGION_COLORS.items():
        m = seg["regions"].get(region)
        if m is None or m.max() <= 0:
            continue
        m3 = m[:, :, None]
        solid = np.empty_like(color_layer)
        solid[:] = color
        color_layer = color_layer * (1 - m3) + solid * m3
    overlay = image_bgr.astype(np.float32) * (1 - alpha) + color_layer * alpha
    return np.clip(overlay, 0, 255).astype(np.uint8)
