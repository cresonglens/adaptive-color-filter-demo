---
title: 智能色彩 · 自适应滤镜 Demo
emoji: 🎨
colorFrom: indigo
colorTo: purple
sdk: gradio
app_file: hf_app.py
---

# 智能色彩 · 自适应滤镜 Demo

这是一个用于验证“按画面内容自适应调色”的交互 Demo。用户上传照片或短视频后，系统识别画面场景与天空、人像、植被、水面等区域，再按区域生成调色结果。用户可选择风格、调整强度、保护肤色，并查看前后对比和分割示意。

## 当前能力

- 图片：场景识别、语义分割、分区调色、前后对比、肤色保护与参数微调。
- 视频：支持离线逐帧处理，速度较慢；尚未实现完整的跨帧稳定、实时预览和全片色彩统一。
- 结果：可下载处理后的图片或视频。素材会发送到运行服务的设备临时处理，不会作为作品保存。本地运行时在本机处理；部署后由云端处理。
- 场景：人像/Vlog、海边/天空、森林/植被、夜景、雪景等。
- 风格：自然增强、旅行通透、运动高能、电影感、夜景清透、人像友好等。

## 本地运行

需要 Python 3.11 或更高版本，并在首次安装依赖时联网。Windows 的 `run.bat` 会优先使用 Python 3.15；macOS/Linux 可在项目目录运行：

```bash
bash run.sh
```

也可不激活虚拟环境，直接用虚拟环境里的 Python 启动。

Windows PowerShell：

```bash
py -3 -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

macOS/Linux：

```bash
python3 -m venv venv
./venv/bin/python -m pip install -r requirements.txt
./venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

然后打开 http://127.0.0.1:8000 。首次运行需下载 Python 依赖；首次调色时，Transformers 会从 Hugging Face 下载图像分割模型并缓存到本机。Hugging Face 在这里仅提供模型文件，不托管或运行本 Demo。模型下载需要网络；图片处理本身在运行服务的本机完成。模型加载及视频处理耗时取决于设备性能。

## 免费在线体验

GitHub 用于托管代码；GitHub Pages 不能运行本项目的 FastAPI/PyTorch 后端。免费体验版使用 Hugging Face Spaces 的 Gradio SDK，入口为 [hf_app.py](hf_app.py)，可上传照片、选择风格、调整强度、保护肤色并查看调色和分割结果。Docker 版本仍保留在 [Dockerfile](Dockerfile)，但 Hugging Face 当前将 Docker Space 标为付费方案。

创建 Hugging Face Space 时选择 **Gradio** 和 **CPU Basic（Free）**。创建后把 Space 仓库添加为 Git 远程并推送代码：

```bash
git remote add hf https://huggingface.co/spaces/<你的用户名>/<Space名称>
git push hf main
```

之后更新代码时分别推送到 GitHub 和 Space。首次调色需要服务器联网下载分割模型；免费实例可能休眠，唤醒和首次处理需要等待。访客照片会上传到 Space 所在服务器临时处理，请仅上传适合发送到云端的照片。Hugging Face 要求用有写入权限的访问凭据推送 Space 仓库；不要把访问令牌写进远程地址或提交到 GitHub。

## 处理流程

```text
上传素材 → 分割画面区域 → 判断场景并选择调色策略
        → 按区域应用可解释的色彩参数 → 对比、微调并查看结果
```

项目通过语义分割和图像统计来估计场景、生成调色参数。它是算法链路验证 Demo，不代表生产级色彩管线；360 素材适配、实时预览、视频防闪烁和完整的 Log/HDR 工作流仍需后续实现。

更多设计说明见 [项目简介](项目简介.md)、[调色策略参考表](调色策略参考表.md) 和 [使用说明](使用说明.md)。
