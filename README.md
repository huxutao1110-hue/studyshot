# StudyShot

## 许可与禁止商用

本项目采用自定义非商业源码许可：代码公开仅用于学习、研究、个人使用和非商业交流。

未经作者明确书面授权，禁止任何商业用途，包括但不限于售卖软件、售卖打包版、提供收费服务、SaaS 托管、集成到商业产品、企业生产使用、付费课程或广告/引流变现。

完整条款见 [LICENSE](LICENSE)，中文说明见 [NOTICE.md](NOTICE.md)。

注意：带“禁止商用”限制的许可证通常不属于 OSI 定义下的标准开源许可证，更准确地说是“源码可见 / 非商业许可”。

StudyShot 是一个 Windows 本地学习辅导截图工具：

- `backend/`：FastAPI 后端，负责账号、任务、图片上传、模型调用、网页接口。
- `desktop/`：Tkinter 桌面端，负责截图、快捷键、托盘、统一模型同步。
- `web/static/`：网页端，负责任务对话、图片预览、模型选择、API 配置和使用方法页面。
- `scripts/`：内部启动、调试和打包脚本。
- `StudyShotOneClick.py` / `StudyShotOneClick.spec`：一体化 EXE 启动器和 PyInstaller 配置。

## 常用入口

- 启动隐藏后端 + 桌面端：双击 `START.vbs`
- 停止隐藏后端：双击 `STOP_BACKEND.vbs`
- 重新打包 EXE：双击 `BUILD_EXE.bat`

首次源码运行或打包时，脚本会自动在 `%LOCALAPPDATA%\StudyShot\venvs\` 创建 Python 3.12 虚拟环境。虚拟环境不放在项目目录内，避免项目出现成千上万个依赖小文件。

## 调试入口

- 后端局域网启动：双击 `scripts/start_backend_lan.bat`
- 桌面端源码启动：双击 `scripts/start_desktop.bat`
- 后端 + 桌面端源码启动：双击 `scripts/start_all_lan.bat`
- 停止后端：双击 `scripts/stop_backend.bat`

历史补丁、旧备份、旧编号脚本已经移出项目根目录，放在同级目录 `D:\studyshot_app_archive`。

## 运行数据

不要提交或公开这些文件：

- `backend/.env`
- `backend/studyshot.sqlite3`
- `backend/uploads/`
- `backend/shared_settings.json`
- `desktop/desktop_config.json`
- `desktop/shot_*.png`
- `build/`
- `build_exe/`
- `dist/`
- `logs/`
