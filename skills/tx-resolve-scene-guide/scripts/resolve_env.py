"""DaVinci Resolve 环境连接与上下文工具库。
支持外部独立 Python 进程或 Resolve 内置脚本环境。
"""

import os
import sys


def get_resolve_context():
    """获取当前 DaVinci Resolve 上下文: resolve, pm, project, timeline."""
    resolve = globals().get("resolve")
    if resolve is None:
        try:
            import DaVinciResolveScript as dvr
            resolve = dvr.scriptapp("Resolve")
        except ImportError:
            paths = [
                r"C:\Program Files\Blackmagic Design\DaVinci Resolve\Developer\Scripting\Modules",
                r"C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting\Modules",
            ]
            for p in paths:
                if os.path.exists(p) and p not in sys.path:
                    sys.path.append(p)
            try:
                import DaVinciResolveScript as dvr
                resolve = dvr.scriptapp("Resolve")
            except Exception as e:
                raise RuntimeError(f"无法连接 DaVinci Resolve Scripting API: {e}")

    if not resolve:
        raise RuntimeError("DaVinci Resolve 未运行或无法获取 ScriptApp 实例。")

    pm = resolve.GetProjectManager()
    if not pm:
        raise RuntimeError("无法获取 ProjectManager。")

    proj = pm.GetCurrentProject()
    if not proj:
        raise RuntimeError("当前未打开任何 Resolve 工程。")

    timeline = proj.GetCurrentTimeline()
    if not timeline:
        raise RuntimeError("当前工程未激活任何时间线。")

    return {
        "resolve": resolve,
        "pm": pm,
        "project": proj,
        "timeline": timeline,
    }


if __name__ == "__main__":
    ctx = get_resolve_context()
    print(f"已连接 Resolve | 工程: {ctx['project'].GetName()} | 时间线: {ctx['timeline'].GetName()}")
