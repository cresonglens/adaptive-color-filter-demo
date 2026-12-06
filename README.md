---
title: 智能色彩 · 自适应滤镜 Demo
emoji: 🎨
colorFrom: indigo
colorTo: purple
sdk: docker
app_port: 7860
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

## 发布在线体验

GitHub 用于托管代码；GitHub Pages 不能运行本项目的 FastAPI/PyTorch 后端。要让访客直接上传照片体验，可把项目 Docker 容器发布到 Hugging Face Spaces：

1. 将本项目推送到 GitHub 的公开仓库。
2. 在 Hugging Face 创建一个新的 **Docker Space**，使用本 README 中的 Docker Space 配置（端口 `7860`）。
3. 将 GitHub 仓库同步到该 Space 的代码仓库。可用 Space 提供的 Git 仓库作为部署目标；更新时把新的 `main` 分支代码同步过去，Space 会自动构建。
4. 等 Space 状态变为运行中后，把它的网址分享给访客。

本仓库的 GitHub Actions 只检查 Docker 镜像能否构建，不会自动同步或发布到 Hugging Face。首次在线调色需要服务器下载分割模型；请选择有足够内存的硬件。访客上传的照片会发送到 Space 所在服务器临时处理。当前图片处理在内存中完成，视频临时文件在处理结束后删除；部署前应确认平台的数据处理和存储政策适合你的用途。

## 处理流程

```text
上传素材 → 分割画面区域 → 判断场景并选择调色策略
        → 按区域应用可解释的色彩参数 → 对比、微调并查看结果
```

项目通过语义分割和图像统计来估计场景、生成调色参数。它是算法链路验证 Demo，不代表生产级色彩管线；360 素材适配、实时预览、视频防闪烁和完整的 Log/HDR 工作流仍需后续实现。

更多设计说明见 [项目简介](项目简介.md)、[调色策略参考表](调色策略参考表.md) 和 [使用说明](使用说明.md)。
