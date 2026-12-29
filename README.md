# CUHK Blackboard Sync

香港中文大学（香港本部）Blackboard 课程资料下载与分类工具，适用于 Windows。使用独立的 Microsoft Edge 窗口完成学校登录，在桌面界面选择课程、预览附件和保存位置。

## 快速开始

需要 Windows 10 或 11、Microsoft Edge 和 64 位 Python 3.13（含 Tkinter）。在项目目录打开 PowerShell，执行以下命令安装依赖。

```powershell
python -m pip install --target runtime -r requirements.txt
python -B app.py
```

以后双击 **启动.cmd** 即可打开。使用本机 Edge，无需另装 Chromium。

1. 在专用 Edge 窗口中完成 CUHK 登录和双重验证。会话有效时，下次启动会尝试自动读取课程。
2. 勾选课程，点 **扫描附件**。如果课程列表未出现，打开 Blackboard 的 Courses 页面，再点 **读取课程**。
3. 检查分类、选择保存位置，点 **下载所选文件**。可单独选择代码或数据，也可手动调整高亮行的分类。

## 文件分类

每门课有独立目录。代码和数据优先按扩展名归类，课程文件夹名称作为文档分类的参考。比如同一讲里的三份文件会分别保存到以下位置。

```text
DEMO1001 [123_1]/
├── lectures/Lecture 1.pdf
├── code/demo.ipynb
└── data/prices.csv
```

还支持作业编号目录、辅导与实验、图片、音视频、压缩包及其他文件。重复下载会核对历史记录，遇到同名不同内容的文件会另存。**整理已下载** 可以预览并移动已记录的旧课件，需要手动确认。详见[使用说明](使用说明.md)。

## 账号和资料

- 本项目是独立的非官方工具，目标站点为 `blackboard.cuhk.edu.hk`。仅保存获准下载的资料。学校会话到期后需重新验证。
- 专用浏览器资料保存在 `%LOCALAPPDATA%\CUHK-Sync\EdgeProfile`。请勿提交、共享或上传此目录、登录凭据、下载记录和课程内容。可在应用中点 **清除登录**。
- 仅处理可识别的 Blackboard 附件及部分内嵌文件。课程权限、站点变更和外部平台会影响可用性。

## 本地测试

以下测试使用模拟课程及本机回环服务器，无需学校账号。

```powershell
python -B -m unittest discover -s tests
python -B tests/check_network.py
```

课程分类目录参考了 [CUHK-Shenzhen Blackboard Sync](https://github.com/asdukw/cuhk-shenzhen-blackboard-sync)。本项目针对香港本部独立实现。
