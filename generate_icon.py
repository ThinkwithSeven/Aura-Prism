import base64
import os
import struct
import subprocess
import sys
import zipfile

def generate_app_ico(out_ico_path: str = "app.ico"):
    """调用系统原生 GDI+ 绘制 256x256 高清流光圆角音符 PNG 并封装为标准 Windows ICO"""
    ps_script = r"""
    Add-Type -AssemblyName System.Drawing
    $bmp = New-Object System.Drawing.Bitmap(256, 256)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $g.Clear([System.Drawing.Color]::Transparent)

    # 绘制圆角矩形路径
    $rect = New-Object System.Drawing.Rectangle(12, 12, 232, 232)
    $radius = 54
    $path = New-Object System.Drawing.Drawing2D.GraphicsPath
    $path.AddArc($rect.X, $rect.Y, $radius, $radius, 180, 90)
    $path.AddArc($rect.Right - $radius, $rect.Y, $radius, $radius, 270, 90)
    $path.AddArc($rect.Right - $radius, $rect.Bottom - $radius, $radius, $radius, 0, 90)
    $path.AddArc($rect.X, $rect.Bottom - $radius, $radius, $radius, 90, 90)
    $path.CloseFigure()

    # 深色流体渐变背景
    $bgBrush = New-Object System.Drawing.Drawing2D.LinearGradientBrush(
        $rect,
        [System.Drawing.Color]::FromArgb(255, 24, 30, 48),
        [System.Drawing.Color]::FromArgb(255, 12, 14, 22),
        45.0
    )
    $g.FillPath($bgBrush, $path)

    # 顶部高光玻璃边框
    $borderPen = New-Object System.Drawing.Pen([System.Drawing.Color]::FromArgb(70, 96, 205, 255), 3.0)
    $g.DrawPath($borderPen, $path)

    # 中心柔和青色辉光
    $glowPath = New-Object System.Drawing.Drawing2D.GraphicsPath
    $glowPath.AddEllipse(36, 36, 184, 184)
    $glowBrush = New-Object System.Drawing.Drawing2D.PathGradientBrush($glowPath)
    $glowBrush.CenterColor = [System.Drawing.Color]::FromArgb(55, 96, 205, 255)
    $glowBrush.SurroundColors = @([System.Drawing.Color]::FromArgb(0, 96, 205, 255))
    $g.FillPath($glowBrush, $glowPath)

    # 绘制双八分音符主体
    $noteBrush = New-Object System.Drawing.Drawing2D.LinearGradientBrush(
        (New-Object System.Drawing.Point(70, 60)),
        (New-Object System.Drawing.Point(190, 200)),
        [System.Drawing.Color]::FromArgb(255, 130, 225, 255),
        [System.Drawing.Color]::FromArgb(255, 56, 152, 255)
    )
    $stemPen = New-Object System.Drawing.Pen($noteBrush, 14.0)
    $stemPen.StartCap = [System.Drawing.Drawing2D.LineCap]::Round
    $stemPen.EndCap = [System.Drawing.Drawing2D.LineCap]::Round

    # 音符横梁与竖杆
    $g.DrawLine($stemPen, 108, 86, 178, 70)
    $g.DrawLine($stemPen, 108, 86, 108, 168)
    $g.DrawLine($stemPen, 178, 70, 178, 152)

    # 两个饱满的音符椭圆头
    $g.FillEllipse($noteBrush, 68, 148, 48, 38)
    $g.FillEllipse($noteBrush, 138, 132, 48, 38)

    $ms = New-Object System.IO.MemoryStream
    $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
    $pngBytes = $ms.ToArray()
    $g.Dispose()
    $bmp.Dispose()
    [Convert]::ToBase64String($pngBytes)
    """
    encoded = base64.b64encode(ps_script.encode("utf-16-le")).decode("ascii")
    res = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
        capture_output=True, creationflags=0x08000000
    )
    b64_str = res.stdout.decode("utf-8", errors="ignore").strip()
    png_data = base64.b64decode(b64_str)

    # 封装标准 ICO 文件头 (1 张 256x256 32bit PNG 图像)
    ico_header = struct.pack("<HHH", 0, 1, 1)
    ico_entry = struct.pack(
        "<BBBBHHII",
        0, 0, 0, 0,
        1, 32,
        len(png_data),
        6 + 16
    )
    with open(out_ico_path, "wb") as f:
        f.write(ico_header + ico_entry + png_data)
    print(f"[Icon] 已生成应用图标: {out_ico_path} ({len(png_data)} bytes)")

def pack_dist_to_zip(src_dir: str = "dist/ThefenMediaPlayer", out_zip: str = "payload.zip"):
    """将编译好的三进程文件夹打包为安装器载荷 payload.zip"""
    if not os.path.isdir(src_dir):
        raise FileNotFoundError(f"找不到编译输出目录: {src_dir}")
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for root, _, files in os.walk(src_dir):
            for file in files:
                full_path = os.path.join(root, file)
                rel_path = os.path.relpath(full_path, src_dir)
                zf.write(full_path, rel_path)
    print(f"[Pack] 已生成安装包载荷: {out_zip} ({os.path.getsize(out_zip) // 1024} KB)")

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--pack":
        pack_dist_to_zip()
    else:
        generate_app_ico()