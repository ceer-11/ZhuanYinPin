"""导出「转音频」应用图标（需要 Pillow，仅构建时使用）。

应用图标已恢复为最初第一版：蓝紫渐变圆角方形 + 白色双音符 + 双环绕箭头。
母版为 assets/icon_1024.png（1254×1254 RGBA），本脚本只从母版导出界面 Logo 和 Windows 多尺寸图标，
不再重绘母版，避免重新生成时覆盖初版设计。
"""
from pathlib import Path
from PIL import Image

ASSETS = Path(__file__).resolve().parent.parent / "assets"
SOURCE = ASSETS / "icon_1024.png"


def main():
    icon = Image.open(SOURCE).convert("RGBA")
    # 界面 Logo 保留初版的 72px 小图，标题栏/侧边栏/关于页均从该图整数抽样
    icon.resize((72, 72), Image.LANCZOS).save(ASSETS / "logo.png", "PNG")
    icon.save(
        ASSETS / "icon.ico", format="ICO",
        sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print("icon exported:", ASSETS)


if __name__ == "__main__":
    main()