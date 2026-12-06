"""Free Hugging Face Gradio entry point for photo grading."""

import cv2
import gradio as gr
import numpy as np

from backend import grade, scenes, segment

try:
    import spaces

    gpu = spaces.GPU(duration=60)
except ImportError:
    # Keep local runs working without Hugging Face's Spaces runtime package.
    def gpu(fn):
        return fn

MAX_SIDE = 1280
STYLE_CHOICES = [(label, key) for key, label in scenes.STYLE_LABELS.items()]
REGION_LABELS = {
    "sky": "天空",
    "snow": "雪地",
    "person": "人像",
    "vegetation": "植被",
    "water": "水面",
    "structure": "结构/地面",
}


@gpu
def process_photo(image_rgb, style, strength, protect_skin):
    if image_rgb is None:
        raise gr.Error("请先上传一张照片。")

    image_bgr = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2BGR)
    h, w = image_bgr.shape[:2]
    scale = MAX_SIDE / max(h, w)
    if scale < 1:
        image_bgr = cv2.resize(
            image_bgr,
            (int(w * scale), int(h * scale)),
            interpolation=cv2.INTER_AREA,
        )

    try:
        seg = segment.segment(image_bgr)
    except OSError as exc:
        detail = str(exc).splitlines()[0][:240] if str(exc) else type(exc).__name__
        raise gr.Error(
            "分割模型加载失败。首次调色需要联网下载模型；请稍后重试。"
            f"详情：{detail}"
        ) from exc

    info = scenes.build(image_bgr, seg["ratios"], style, seg.get("snow_ratio", 0.0))
    result_bgr = grade.grade(
        image_bgr, seg, info["plan"], float(strength), bool(protect_skin)
    )
    overlay_bgr = segment.visualize(image_bgr, seg)
    ratios = sorted(seg["ratios"].items(), key=lambda item: item[1], reverse=True)
    content = "、".join(
        f"{REGION_LABELS.get(key, key)} {value:.0%}"
        for key, value in ratios
        if value > 0.02
    ) or "未识别到明显分区"
    summary = (
        f"识别场景：**{info['scene_label']}**　·　"
        f"风格：**{info['style_label']}**　·　主要区域：{content}"
    )

    return (
        summary,
        cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB),
        cv2.cvtColor(result_bgr, cv2.COLOR_BGR2RGB),
        cv2.cvtColor(overlay_bgr, cv2.COLOR_BGR2RGB),
    )


with gr.Blocks(title="智能色彩 · 自适应滤镜") as demo:
    gr.Markdown(
        "# 智能色彩 · 自适应滤镜\n"
        "上传照片后，云端会临时处理并返回分区调色结果。"
        "图片不会作为作品保存；首次使用需要下载分割模型。"
    )
    with gr.Row():
        with gr.Column(scale=1):
            photo = gr.Image(type="numpy", image_mode="RGB", label="上传照片")
            style = gr.Dropdown(
                choices=STYLE_CHOICES,
                value="natural",
                label="风格方向",
            )
            strength = gr.Slider(
                minimum=0,
                maximum=1,
                value=1,
                step=0.05,
                label="调色强度",
            )
            protect_skin = gr.Checkbox(value=True, label="保护肤色")
            run_button = gr.Button("开始调色", variant="primary")
        with gr.Column(scale=2):
            summary = gr.Markdown()
            with gr.Tab("前后对比"):
                with gr.Row():
                    original = gr.Image(label="原图")
                    result = gr.Image(label="调色后")
            with gr.Tab("分割示意"):
                segmentation = gr.Image(label="识别区域")

    run_button.click(
        fn=process_photo,
        inputs=[photo, style, strength, protect_skin],
        outputs=[summary, original, result, segmentation],
    )

demo.queue(max_size=8)

if __name__ == "__main__":
    demo.launch()
