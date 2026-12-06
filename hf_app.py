"""Hugging Face Gradio entry point for the adaptive color grading demo."""

import tempfile

import cv2
import gradio as gr
import numpy as np

from backend import grade, scenes, segment, video as video_backend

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
    "person": "人像/肤色",
    "vegetation": "植被",
    "water": "水面",
    "structure": "结构/地面",
}
AUTO_LABELS = {"wb": "白平衡", "levels": "自动色阶", "clarity": "去灰", "vibrance": "鲜艳度"}
GLOBAL_LABELS = {
    "exposure": "曝光", "contrast": "对比", "saturation": "饱和",
    "warmth": "暖色", "tint": "色调（绿/品红）",
    "shadows": "暗部", "highlights": "高光",
}


def _to_rgb(image_bgr):
    return cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)


def _summary(info, ratios):
    content = "、".join(
        f"{REGION_LABELS.get(key, key)} {value:.0%}"
        for key, value in sorted(ratios.items(), key=lambda item: item[1], reverse=True)
        if value > 0.02
    ) or "未识别到明显分区"
    stats = info.get("stats", {})
    extras = "　·　".join(
        f"{label} {stats[key]:.2f}"
        for key, label in (("brightness", "亮度"), ("saturation", "饱和度"))
        if key in stats
    )
    return (
        f"识别场景：**{info['scene_label']}**　·　风格：**{info['style_label']}**\n\n"
        f"主要区域：{content}" + (f"　·　{extras}" if extras else "")
    )


def _render(state, plan, strength, protect_skin):
    source = state["image_bgr"]
    seg = state["seg"]
    result = grade.grade(source, seg, plan, float(strength), bool(protect_skin))
    result_rgb = _to_rgb(result)
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as file:
        cv2.imwrite(file.name, result, [cv2.IMWRITE_JPEG_QUALITY, 94])
        download_path = file.name
    return (
        state["summary"],
        [_to_rgb(source), result_rgb],
        _to_rgb(segment.visualize(source, seg)),
        download_path,
    )


def _slider_updates(controls):
    auto = controls["auto"]
    global_values = controls["global"]
    region_values = {item["key"]: item["value"] for item in controls["regions"]}
    values = [auto.get(key, 0.0) for key in scenes.AUTO_KEYS]
    values += [global_values.get(key, 0.0) for key in scenes.GLOBAL_KEYS]
    values += [region_values.get(key, 0.0) for key in scenes.REGION_ORDER]
    return [gr.update(value=value) for value in values]


def _overrides(auto_values, global_values, region_values):
    return {
        "auto": dict(zip(scenes.AUTO_KEYS, auto_values)),
        "global": dict(zip(scenes.GLOBAL_KEYS, global_values)),
        "region_scale": {
            key: float(value)
            for key, value in zip(scenes.REGION_ORDER, region_values)
        },
    }


@gpu
def analyze_photo(image_rgb, style, strength, protect_skin):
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
    except (OSError, ImportError) as exc:
        detail = str(exc).splitlines()[0][:240] if str(exc) else type(exc).__name__
        raise gr.Error(f"分割模型加载失败：{detail}") from exc

    info = scenes.build(image_bgr, seg["ratios"], style, seg.get("snow_ratio", 0.0))
    controls = scenes.controls_from_plan(info["plan"], seg["ratios"])
    state = {
        "image_bgr": image_bgr,
        "seg": seg,
        "plan": info["plan"],
        "controls": controls,
        "info": info,
        "summary": _summary(info, seg["ratios"]),
    }
    rendered = _render(state, info["plan"], strength, protect_skin)
    return (*rendered, state, *_slider_updates(controls))


@gpu
def apply_photo_parameters(state, strength, protect_skin, *values):
    if not state:
        raise gr.Error("请先上传照片并点击“分析并调色”。")
    auto_end = len(scenes.AUTO_KEYS)
    global_end = auto_end + len(scenes.GLOBAL_KEYS)
    overrides = _overrides(
        values[:auto_end], values[auto_end:global_end], values[global_end:]
    )
    plan = scenes.apply_overrides(state["plan"], overrides)
    rendered = _render(state, plan, strength, protect_skin)
    return (*rendered, state, *[gr.update() for _ in values])


@gpu
def reset_photo_parameters(state, strength, protect_skin):
    if not state:
        raise gr.Error("请先上传照片并点击“分析并调色”。")
    rendered = _render(state, state["plan"], strength, protect_skin)
    return (*rendered, state, *_slider_updates(state["controls"]))


@gpu
def process_video(path, style, strength, protect_skin):
    if not path:
        raise gr.Error("请先上传视频。")
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as file:
        output_path = file.name
    try:
        video_backend.process_video(
            path,
            output_path,
            style=style,
            strength=float(strength),
            protect_skin=bool(protect_skin),
            seg_every=6,
            max_side=720,
            ema=0.6,
            side_by_side=True,
        )
    except SystemExit as exc:
        raise gr.Error(str(exc)) from exc
    return output_path, "处理完成。视频越长、分辨率越高，等待时间越久；免费 ZeroGPU 对单次任务有时长限制。"


with gr.Blocks(title="智能色彩 · 自适应滤镜") as demo:
    gr.Markdown(
        "# 智能色彩 · 自适应滤镜\n"
        "上传图片或短视频，按画面内容分区调色。素材会发送到 Hugging Face 云端临时处理；"
        "不会作为作品保存。首次使用需要下载分割模型。"
    )

    with gr.Tabs():
        with gr.Tab("图片调色"):
            photo_state = gr.State(None)
            with gr.Row():
                with gr.Column(scale=1):
                    photo = gr.Image(type="numpy", image_mode="RGB", label="上传照片")
                    style = gr.Dropdown(choices=STYLE_CHOICES, value="natural", label="风格方向")
                    strength = gr.Slider(0, 1, value=1, step=0.05, label="调色强度")
                    protect_skin = gr.Checkbox(value=True, label="保护肤色")
                    run_button = gr.Button("分析并调色", variant="primary")
                    summary = gr.Markdown()
                with gr.Column(scale=2):
                    comparison = gr.ImageSlider(label="前后对比（拖动分隔线）", type="numpy")
                    download_image = gr.File(label="下载调色后图片")
                    with gr.Tab("分割示意"):
                        segmentation = gr.Image(label="识别区域")
                        gr.Markdown("蓝色：天空　橙色：雪地　红色：人像　绿色：植被　青色：水面　灰色：结构/地面")

            with gr.Accordion("高级参数（可微调后点击应用）", open=False):
                gr.Markdown("参数面板：调整自动校正、全局色彩和各分区强度。")
                auto_sliders = []
                global_sliders = []
                region_sliders = []
                with gr.Row():
                    with gr.Column():
                        gr.Markdown("#### 自动校正")
                        for key in scenes.AUTO_KEYS:
                            auto_sliders.append(gr.Slider(0, 1, value=0, step=0.05, label=AUTO_LABELS[key]))
                    with gr.Column():
                        gr.Markdown("#### 全局")
                        for key in scenes.GLOBAL_KEYS:
                            global_sliders.append(gr.Slider(-0.5, 0.5, value=0, step=0.02, label=GLOBAL_LABELS[key]))
                gr.Markdown("#### 分区强度（× 倍数）")
                with gr.Row():
                    for key in scenes.REGION_ORDER:
                        region_sliders.append(gr.Slider(0, 2, value=0, step=0.05, label=REGION_LABELS[key]))
                with gr.Row():
                    apply_button = gr.Button("应用参数", variant="primary")
                    reset_button = gr.Button("重置为场景推荐")

            common_outputs = [summary, comparison, segmentation, download_image, photo_state]
            slider_outputs = auto_sliders + global_sliders + region_sliders
            run_button.click(
                analyze_photo,
                inputs=[photo, style, strength, protect_skin],
                outputs=common_outputs + slider_outputs,
            )
            apply_button.click(
                apply_photo_parameters,
                inputs=[photo_state, strength, protect_skin] + slider_outputs,
                outputs=common_outputs + slider_outputs,
            )
            reset_button.click(
                reset_photo_parameters,
                inputs=[photo_state, strength, protect_skin],
                outputs=common_outputs + slider_outputs,
            )

        with gr.Tab("视频调色"):
            gr.Markdown("视频按固定场景方案逐帧处理，并排输出原片与调色结果。免费 ZeroGPU 更适合较短、较低分辨率的视频。")
            video_input = gr.Video(sources=["upload"], label="上传视频")
            video_style = gr.Dropdown(choices=STYLE_CHOICES, value="natural", label="风格方向")
            with gr.Row():
                video_strength = gr.Slider(0, 1, value=1, step=0.05, label="调色强度")
                video_protect = gr.Checkbox(value=True, label="保护肤色")
            video_button = gr.Button("开始处理视频", variant="primary")
            video_status = gr.Markdown()
            video_output = gr.Video(label="原片 / 调色后（左右并排）")
            video_button.click(
                process_video,
                inputs=[video_input, video_style, video_strength, video_protect],
                outputs=[video_output, video_status],
            )

demo.queue(max_size=8)

if __name__ == "__main__":
    demo.launch()
