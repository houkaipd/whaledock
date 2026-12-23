# WhaleDock app

这是鲸坞的主程序源码目录。完整介绍、安装、数据位置与 DSH 插件说明见仓库根目录的 [README](../README.md)。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe -m pytest -q tests
```
