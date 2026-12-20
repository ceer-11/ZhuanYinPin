"""音乐转 MP3 的核心逻辑：扫描文件、解密加密音乐、调用 FFmpeg 转码。

本模块不依赖任何界面库，可单独用于脚本或测试。整体流程：

    扫描路径 scan_paths()
        ↓ 产出 TaskItem 列表
    ConverterEngine.convert_batch()
        ↓ 线程池并行调用 convert_one()
    单文件处理 _do_process()
        ├─ kind == "mp3"       直接发布到输出目录
        ├─ kind == "encrypted" 先用 um.exe 解密，再按需用 FFmpeg 转为 MP3
        └─ kind == "audio"     用 FFmpeg 转为 MP3

所有回调只负责向上层（界面）汇报状态，不直接操作 Tk 控件。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import uuid
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

APP_NAME = "转音频"
APP_VERSION = "1.0.3"

# 顺序很重要：更长的后缀（如 .kgm.flac）必须先匹配。
ENCRYPTED_SUFFIXES: tuple[str, ...] = (
    ".ncm",
    ".kgm.flac", ".vpr.flac",
    ".kgm", ".kgma", ".kgg", ".vpr",
    ".kwm",
    ".xm", ".x2m", ".x3m",
    ".qmc0", ".qmc2", ".qmc3", ".qmc4", ".qmc6", ".qmc8",
    ".qmcflac", ".qmcogg",
    ".tkm", ".tm0", ".tm2", ".tm3", ".tm6", ".mmp4",
    ".mflac", ".mflac0", ".mflac1", ".mflac2", ".mflaca", ".mflach", ".mflacl", ".mflacm",
    ".mgg", ".mgg0", ".mgg1", ".mgg2", ".mgga", ".mggh", ".mggl", ".mggm",
    ".bkcmp3", ".bkcm4a", ".bkcflac", ".bkcwav", ".bkcape", ".bkcogg", ".bkcwma",
)

PLAIN_SUFFIXES: tuple[str, ...] = (
    ".mp3", ".flac", ".wav", ".m4a", ".aac", ".ogg", ".opus",
    ".wma", ".ape", ".aiff", ".aif", ".alac", ".wv", ".mka",
)

ALL_SUFFIXES: tuple[str, ...] = tuple(
    sorted(set(ENCRYPTED_SUFFIXES) | set(PLAIN_SUFFIXES), key=len, reverse=True)
)

BITRATE_OPTIONS: tuple[str, ...] = (
    "320 kbps（推荐）",
    "256 kbps",
    "192 kbps",
    "128 kbps",
    "V0 高音质（可变码率）",
)
DEFAULT_BITRATE = BITRATE_OPTIONS[0]

PLAIN_FORMAT_LABELS = {
    ".mp3": "MP3",
    ".flac": "FLAC",
    ".wav": "WAV",
    ".m4a": "M4A",
    ".aac": "AAC",
    ".ogg": "OGG",
    ".opus": "OPUS",
    ".wma": "WMA",
    ".ape": "APE",
    ".aiff": "AIFF",
    ".aif": "AIFF",
    ".alac": "ALAC",
    ".wv": "WV",
    ".mka": "MKA",
}

_SPECIAL_FORMAT_LABELS = {
    ".ncm": "网易云 NCM",
    ".kgm": "酷狗 KGM",
    ".kgma": "酷狗 KGMA",
    ".kgm.flac": "酷狗 KGM",
    ".kgg": "酷狗 KGG",
    ".vpr": "酷狗 VPR",
    ".vpr.flac": "酷狗 VPR",
    ".kwm": "酷我 KWM",
    ".xm": "虾米 XM",
    ".x2m": "虾米 X2M",
    ".x3m": "虾米 X3M",
    ".tkm": "QQ音乐 TKM",
    ".tm0": "QQ音乐 TM0",
    ".tm2": "QQ音乐 TM2",
    ".tm3": "QQ音乐 TM3",
    ".tm6": "QQ音乐 TM6",
    ".mmp4": "QQ音乐 MMP4",
}


def format_label(suffix: str) -> str:
    """返回表格中显示的格式名称。"""
    suffix = suffix.lower()
    if suffix in _SPECIAL_FORMAT_LABELS:
        return _SPECIAL_FORMAT_LABELS[suffix]
    if suffix.startswith(".qmc"):
        return "QQ音乐 " + suffix[1:].upper()
    if suffix.startswith(".mflac"):
        return "QQ音乐 " + suffix[1:].upper()
    if suffix.startswith(".mgg"):
        return "QQ音乐 " + suffix[1:].upper()
    if suffix.startswith(".bkc"):
        return "Moo音乐 " + suffix[1:].upper()
    return PLAIN_FORMAT_LABELS.get(suffix, suffix[1:].upper())


def match_audio_suffix(filename: str) -> str | None:
    """根据文件名（含双重后缀）匹配支持的后缀，返回小写后缀。"""
    lower = filename.lower()
    for suffix in ALL_SUFFIXES:
        if lower.endswith(suffix) and len(lower) > len(suffix):
            return suffix
    return None


def audio_kind(suffix: str) -> str:
    """encrypted / mp3 / audio。"""
    if suffix in ENCRYPTED_SUFFIXES:
        return "encrypted"
    if suffix == ".mp3":
        return "mp3"
    return "audio"


def base_name_for(filename: str, suffix: str) -> str:
    """去掉完整后缀（支持 .kgm.flac 这类双重后缀）得到输出文件名主干。"""
    return filename[: -len(suffix)]


def natural_key(text: str) -> tuple:
    """让“第2首”排在“第10首”前面的自然排序键。"""
    parts = re.split(r"(\d+)", text)
    return tuple((0, int(p)) if p.isdigit() else (1, p.lower()) for p in parts if p)


def format_size(size: int) -> str:
    """把字节数格式化为列表里显示的 B / KB / MB / GB 文本。"""
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def _path_key(path: Path | str) -> str:
    """生成用于比较路径是否相同的规范化键（Windows 下忽略大小写）。"""
    return os.path.normcase(os.path.abspath(os.fspath(path)))


def _sanitize_base(name: str) -> str:
    """清理输出文件名主干中的非法字符，保留中文、空格与常见符号。"""
    name = name.strip().rstrip(". ")
    # 只替换 Windows 文件名中不允许的字符，保留中文与常见符号。
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    return name or "未命名"


@dataclass
class TaskItem:
    """一个待处理音频文件的全部展示与转换信息。

    index 由上层界面重新编号；rel_dir 用于“保留子文件夹结构”选项。
    """

    index: int
    path: Path
    rel_dir: Path
    base_name: str
    suffix: str
    kind: str
    format_label: str
    size: int
    status: str = "等待"
    message: str = ""
    detail: str = ""
    output_path: Path | None = None

    @property
    def display_name(self) -> str:
        """返回列表展示名称：勾选保留子目录时带上相对目录前缀。"""
        if self.rel_dir and self.rel_dir != Path("."):
            return str(self.rel_dir / self.path.name)
        return self.path.name


@dataclass
class ConvertOptions:
    """音乐转换选项：码率、是否保留目录结构、是否允许覆盖以及并发线程数。"""

    bitrate_label: str = DEFAULT_BITRATE
    preserve_structure: bool = True
    overwrite: bool = False
    max_workers: int | None = None


@dataclass
class ConvertResult:
    """单个文件的转换结果，status 直接对应列表中的中文状态列。"""

    status: str
    message: str
    output_path: Path | None = None
    detail: str = ""


class ConversionCancelled(Exception):
    """用户取消转换时由底层流程抛出，用于快速中止当前文件。"""


class SkipTask(Exception):
    """当前文件无需转换或不应覆盖源文件时抛出，最终记录为“已跳过”。"""


class ConversionError(Exception):
    """可预期的处理失败，消息会直接展示给用户。"""


# ---------------------------------------------------------------------------
# 扫描输入
# ---------------------------------------------------------------------------

def scan_paths(
    paths: Iterable[str | os.PathLike[str]],
    exclude_dirs: Sequence[str | os.PathLike[str]] = (),
) -> tuple[list[TaskItem], dict[str, int]]:
    """扫描文件/文件夹，返回候选任务（index 为 0，由界面重新编号）与统计。"""
    stats = {"dirs": 0, "files": 0, "unsupported": 0, "missing": 0, "errors": 0}
    exclude = []
    for item in exclude_dirs:
        if item:
            try:
                exclude.append(Path(item).resolve(strict=False))
            except OSError:
                pass

    raw: list[tuple[Path, Path]] = []

    def collect_dir(root: Path) -> None:
        stats["dirs"] += 1
        root = root.resolve(strict=False)

        def on_error(_err: OSError) -> None:
            stats["errors"] += 1

        for dirpath, dirnames, filenames in os.walk(root, topdown=True, onerror=on_error, followlinks=False):
            current = Path(dirpath)
            kept = []
            for d in sorted(dirnames, key=natural_key):
                if d.startswith(".") or d in ("$RECYCLE.BIN", "System Volume Information", "__pycache__", "node_modules"):
                    continue
                candidate = current / d
                skip = False
                for ex in exclude:
                    try:
                        if candidate.resolve(strict=False) == ex:
                            skip = True
                            break
                    except OSError:
                        pass
                if not skip:
                    kept.append(d)
            dirnames[:] = kept

            for fname in sorted(filenames, key=natural_key):
                if fname.startswith(".") or fname.startswith("~$") or fname.lower() == "thumbs.db":
                    continue
                suffix = match_audio_suffix(fname)
                if not suffix:
                    continue
                full = current / fname
                try:
                    rel = current.relative_to(root)
                except ValueError:
                    rel = Path()
                raw.append((full, rel))

    for raw_path in paths:
        text = os.fspath(raw_path).strip().strip('"')
        if not text:
            continue
        p = Path(os.path.expandvars(os.path.expanduser(text)))
        if not p.exists():
            stats["missing"] += 1
            continue
        if p.is_dir():
            collect_dir(p)
        elif p.is_file():
            stats["files"] += 1
            suffix = match_audio_suffix(p.name)
            if suffix:
                raw.append((p, Path()))
            else:
                stats["unsupported"] += 1

    items: list[TaskItem] = []
    for full, rel in raw:
        suffix = match_audio_suffix(full.name)
        if not suffix:
            continue
        try:
            size = full.stat().st_size
        except OSError:
            size = 0
        items.append(
            TaskItem(
                index=len(items),
                path=full,
                rel_dir=rel,
                base_name=base_name_for(full.name, suffix),
                suffix=suffix,
                kind=audio_kind(suffix),
                format_label=format_label(suffix),
                size=size,
            )
        )
    return items, stats


# ---------------------------------------------------------------------------
# 转换引擎
# ---------------------------------------------------------------------------

StageCallback = Callable[[TaskItem, str, str], None]
UpdateCallback = Callable[[int, str, str, Path | None, str], None]
ProgressCallback = Callable[[int, int, dict[str, int]], None]
LogCallback = Callable[[str], None]


def _bitrate_args(label: str) -> list[str]:
    """把界面码率标签转换为 FFmpeg 参数（V0 为可变码率，其余为固定 kbps）。"""
    if label.startswith("V0"):
        return ["-q:a", "0"]
    match = re.match(r"(\d+)", label)
    kbps = match.group(1) if match else "320"
    return ["-b:a", f"{kbps}k"]


def _extract_error_json(text: str) -> str | None:
    """从解密组件日志中提取最后一个 JSON error 字段。"""
    last = None
    for match in re.finditer(r'"error"\s*:\s*"((?:[^"\\]|\\.)*)"', text or ""):
        last = match.group(1)
    if last is None:
        return None
    try:
        return json.loads(f'"{last}"')
    except Exception:
        return last


def _short_message(message: str, limit: int = 150) -> str:
    """压缩空白并截断过长的错误信息，避免撑坏列表行。"""
    message = re.sub(r"\s+", " ", (message or "").strip())
    if len(message) <= limit:
        return message
    return message[: limit - 1] + "…"


def _friendly_um_error(output: str, returncode: int) -> str:
    """把 Unlock Music 的原始错误转换成简短中文提示。"""
    msg = _extract_error_json(output)
    if not msg:
        lines = [line.strip() for line in (output or "").splitlines() if line.strip()]
        msg = lines[-1] if lines else f"解密组件异常退出（代码 {returncode}）"
        msg = re.sub(
            r"^\d{4}-\d{2}-\d{2}T\S+\s+(?:DEBUG|INFO|WARN|WARN|ERROR|FATAL)\s+\S+\s*",
            "",
            msg,
        )
    low = msg.lower()
    if "no any decoder can resolve" in low or "no suitable decoder" in low:
        return "无法识别该文件，可能已损坏或不是受支持的加密格式"
    if "permission denied" in low or "access is denied" in low:
        return "没有权限读取该文件"
    if "no such file" in low:
        return "找不到待处理的文件"
    if "mkv" in low:
        return "该文件的加密方式暂不支持"
    return _short_message(msg)


def _friendly_ffmpeg_error(output: str, returncode: int) -> str:
    """提取 FFmpeg 最后一行错误并转换为界面提示。"""
    lines = [line.strip() for line in (output or "").splitlines() if line.strip()]
    msg = lines[-1] if lines else f"FFmpeg 异常退出（代码 {returncode}）"
    msg = re.sub(r"^\[[^\]]+\]\s*", "", msg)
    return "转码失败：" + _short_message(msg, 170)


class ConverterEngine:
    """音乐批量转换引擎，负责子进程调用、输出命名去重与并发调度。"""

    def __init__(self, um_path: str | os.PathLike[str], ffmpeg_path: str | os.PathLike[str], max_workers: int | None = None):
        """保存两个外部组件路径，并初始化取消/路径去重所需状态。"""
        self.um_path = Path(um_path)
        self.ffmpeg_path = Path(ffmpeg_path)
        cpu = os.cpu_count() or 2
        self.max_workers = max_workers or max(1, min(4, cpu))
        self._procs: set[subprocess.Popen] = set()
        self._procs_lock = threading.Lock()
        self._dest_lock = threading.Lock()
        self._reserved: set[str] = set()

    # -- 子进程管理 ---------------------------------------------------------

    def _tool_env(self) -> dict[str, str]:
        """构造子进程环境变量，把 FFmpeg 所在目录放到 PATH 最前面。"""
        env = os.environ.copy()
        ff_dir = str(self.ffmpeg_path.parent)
        env["PATH"] = ff_dir + os.pathsep + env.get("PATH", "")
        return env

    def _run_tool(self, cmd: list[str], cancel_event: threading.Event, cwd: str | None = None) -> tuple[int, str]:
        """运行外部命令行工具并收集合并后的输出；取消时抛出 ConversionCancelled。"""
        if cancel_event.is_set():
            raise ConversionCancelled()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=cwd,
                env=self._tool_env(),
                creationflags=flags,
            )
        except OSError as exc:
            raise ConversionError(f"无法启动组件：{exc}") from exc

        with self._procs_lock:
            self._procs.add(proc)
        try:
            output, _ = proc.communicate()
        finally:
            with self._procs_lock:
                self._procs.discard(proc)
        if cancel_event.is_set():
            raise ConversionCancelled()
        return proc.returncode, output or ""

    def cancel_running(self) -> None:
        """终止正在运行的解密/转码子进程，用于“取消”按钮。"""
        with self._procs_lock:
            procs = list(self._procs)
        for proc in procs:
            try:
                proc.kill()
            except OSError:
                pass

    # -- 输出路径 -----------------------------------------------------------

    def _allocate_destination(self, item: TaskItem, out_root: Path, options: ConvertOptions) -> Path:
        """为输出文件分配不冲突的路径，并在本次批量任务内预占该名称。"""
        rel = item.rel_dir if options.preserve_structure else Path()
        dest_dir = out_root / rel
        base = _sanitize_base(item.base_name)
        with self._dest_lock:
            candidate = dest_dir / f"{base}.mp3"
            key = _path_key(candidate)
            n = 0
            while True:
                collision_with_run = key in self._reserved
                if not collision_with_run and (options.overwrite or not candidate.exists()):
                    break
                n += 1
                candidate = dest_dir / f"{base} ({n}).mp3"
                key = _path_key(candidate)
            self._reserved.add(key)
            return candidate

    def _release_destination(self, dest: Path | None) -> None:
        """转换失败或取消时释放预占的输出路径。"""
        if dest is None:
            return
        with self._dest_lock:
            self._reserved.discard(_path_key(dest))

    def _publish(self, src: Path, dest: Path, cancel_event: threading.Event) -> None:
        """先写入临时 .part 文件，完整复制成功后再原子替换目标文件。"""
        if cancel_event.is_set():
            raise ConversionCancelled()
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.parent / f"_m2mp3_{uuid.uuid4().hex[:10]}.part.mp3"
        try:
            shutil.copyfile(src, part)
            if cancel_event.is_set():
                raise ConversionCancelled()
            os.replace(part, dest)
        except Exception:
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    # -- 单文件处理 ---------------------------------------------------------

    def _decrypt(
        self,
        item: TaskItem,
        tmp_dir: Path,
        cancel_event: threading.Event,
        stage_cb: StageCallback | None,
    ) -> Path:
        """调用 um.exe 解密单个文件，返回临时目录中最大的解密产物。

        NCM 文件会先尝试写入元数据；少数元数据损坏的文件回退为只解密音频。
        """
        dec_dir = tmp_dir / "dec"
        dec_dir.mkdir(parents=True, exist_ok=True)
        update_meta = item.suffix == ".ncm"

        def run(meta: bool) -> tuple[int, str]:
            cmd = [str(self.um_path), "-o", str(dec_dir), "--overwrite"]
            if meta:
                cmd.append("--update-metadata")
            cmd.append(str(item.path))
            return self._run_tool(cmd, cancel_event, cwd=str(tmp_dir))

        rc, out = run(update_meta)
        if rc != 0 and update_meta and not cancel_event.is_set():
            # 极少数 NCM 的内嵌信息损坏时，退回只解密音频，避免整首失败。
            shutil.rmtree(dec_dir, ignore_errors=True)
            dec_dir.mkdir(parents=True, exist_ok=True)
            rc, out = run(False)

        files = [p for p in dec_dir.rglob("*") if p.is_file() and p.stat().st_size > 0]
        if rc != 0 or not files:
            raise ConversionError(_friendly_um_error(out, rc))
        return max(files, key=lambda p: p.stat().st_size)

    def _transcode(
        self,
        src: Path,
        tmp_dir: Path,
        options: ConvertOptions,
        cancel_event: threading.Event,
    ) -> Path:
        """把任意受支持音频转成 MP3；优先保留封面，失败时退回纯音频转码。"""
        rate_args = _bitrate_args(options.bitrate_label)
        out_with_cover = tmp_dir / f"out_{uuid.uuid4().hex[:8]}_cover.mp3"
        base = [
            str(self.ffmpeg_path), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-i", str(src),
        ]
        common = [
            "-map_metadata", "0", "-map_chapters", "-1",
            "-c:a", "libmp3lame", *rate_args,
            "-id3v2_version", "3", "-write_id3v1", "1",
        ]
        cmd_cover = base + [
            "-map", "0:a:0", "-map", "0:v:0?", "-c:v", "copy",
        ] + common + [str(out_with_cover)]
        rc, out = self._run_tool(cmd_cover, cancel_event, cwd=str(tmp_dir))
        if rc == 0 and out_with_cover.exists() and out_with_cover.stat().st_size > 0:
            return out_with_cover

        if cancel_event.is_set():
            raise ConversionCancelled()
        # 封面编码不兼容或原文件视频流异常时，仅转换音频。
        out_audio_only = tmp_dir / f"out_{uuid.uuid4().hex[:8]}_audio.mp3"
        cmd_audio = base + ["-vn", "-map", "0:a:0"] + common + [str(out_audio_only)]
        rc2, out2 = self._run_tool(cmd_audio, cancel_event, cwd=str(tmp_dir))
        if rc2 == 0 and out_audio_only.exists() and out_audio_only.stat().st_size > 0:
            return out_audio_only
        combined = (out + "\n" + out2).strip()
        raise ConversionError(_friendly_ffmpeg_error(combined, rc2))

    def _do_process(
        self,
        item: TaskItem,
        out_root: Path,
        options: ConvertOptions,
        cancel_event: threading.Event,
        stage_cb: StageCallback | None,
    ) -> ConvertResult:
        """按文件类型分派实际处理流程（复制 / 解密 / 转码），异常交由 convert_one 统一归类。"""
        if cancel_event.is_set():
            raise ConversionCancelled()

        if item.kind == "mp3":
            target_dir = out_root / (item.rel_dir if options.preserve_structure else Path())
            if _path_key(target_dir) == _path_key(item.path.parent):
                raise SkipTask("源文件已在输出目录中，已跳过")
            dest = self._allocate_destination(item, out_root, options)
            try:
                if stage_cb:
                    stage_cb(item, "处理中", "正在复制 MP3…")
                self._publish(item.path, dest, cancel_event)
            except Exception:
                self._release_destination(dest)
                raise
            return ConvertResult("已完成", f"已复制 · {dest.name}", dest)

        tmp_dir = Path(tempfile.mkdtemp(prefix="m2mp3_"))
        dest: Path | None = None
        try:
            if item.kind == "encrypted":
                if stage_cb:
                    stage_cb(item, "处理中", "正在解密…")
                audio = self._decrypt(item, tmp_dir, cancel_event, stage_cb)
                if audio.suffix.lower() == ".mp3":
                    dest = self._allocate_destination(item, out_root, options)
                    if _path_key(dest) == _path_key(item.path):
                        raise SkipTask("源文件已在输出目录且名称相同，未覆盖")
                    if stage_cb:
                        stage_cb(item, "处理中", "正在写入 MP3…")
                    self._publish(audio, dest, cancel_event)
                    return ConvertResult("已完成", f"已解密 · {dest.name}", dest)
                src = audio
            else:
                src = item.path

            if stage_cb:
                stage_cb(item, "处理中", "正在转为 MP3…")
            mp3_file = self._transcode(src, tmp_dir, options, cancel_event)
            dest = self._allocate_destination(item, out_root, options)
            if _path_key(dest) == _path_key(item.path):
                raise SkipTask("源文件已在输出目录且名称相同，未覆盖")
            if stage_cb:
                stage_cb(item, "处理中", "正在写入 MP3…")
            self._publish(mp3_file, dest, cancel_event)
            return ConvertResult("已完成", f"已转为 MP3 · {dest.name}", dest)
        except Exception:
            self._release_destination(dest)
            raise
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def convert_one(
        self,
        item: TaskItem,
        out_root: Path,
        options: ConvertOptions,
        cancel_event: threading.Event | None = None,
        stage_cb: StageCallback | None = None,
    ) -> ConvertResult:
        """转换单个文件，并保证所有可预期异常都转换成 ConvertResult 返回。"""
        cancel_event = cancel_event or threading.Event()
        try:
            return self._do_process(item, Path(out_root), options, cancel_event, stage_cb)
        except ConversionCancelled:
            return ConvertResult("已取消", "用户已取消")
        except SkipTask as exc:
            return ConvertResult("已跳过", str(exc))
        except ConversionError as exc:
            msg = str(exc)
            return ConvertResult("失败", _short_message(msg), detail=msg)
        except Exception as exc:  # 包括权限、路径过长、磁盘空间等
            msg = str(exc) or exc.__class__.__name__
            return ConvertResult("失败", _short_message(msg), detail=msg)

    def convert_batch(
        self,
        items: Sequence[TaskItem],
        out_root: str | os.PathLike[str],
        options: ConvertOptions,
        cancel_event: threading.Event,
        on_item_update: UpdateCallback | None = None,
        on_progress: ProgressCallback | None = None,
        on_log: LogCallback | None = None,
    ) -> dict[str, int]:
        """并行转换一批任务，返回本次运行的统计结果。"""
        out_root = Path(out_root)
        pending = list(items)
        # 每次批量任务开始时清空输出名占用表；同一批次内的重名仍会自动编号。
        with self._dest_lock:
            self._reserved.clear()
        counts = {"已完成": 0, "失败": 0, "已跳过": 0, "已取消": 0}
        total = len(pending)
        if not pending:
            return counts

        def log(text: str) -> None:
            if on_log:
                on_log(text)

        def report(item: TaskItem, result: ConvertResult) -> None:
            if on_item_update:
                on_item_update(item.index, result.status, result.message, result.output_path, result.detail)
            suffix = f" | {result.detail}" if result.detail and result.detail != result.message else ""
            log(f"[{result.status}] {item.path} -> {result.message}{suffix}")

        def stage_cb(it: TaskItem, status: str, msg: str) -> None:
            if on_item_update:
                on_item_update(it.index, status, msg, None, "")
            log(f"[{status}] {it.path.name} - {msg}")

        workers = options.max_workers or self.max_workers
        workers = max(1, min(workers, total))
        done = 0
        if on_progress:
            on_progress(0, total, dict(counts))

        executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="m2mp3")
        futures = {
            executor.submit(self.convert_one, item, out_root, options, cancel_event, stage_cb): item
            for item in pending
        }
        cancel_handled = False
        try:
            while futures:
                if cancel_event.is_set() and not cancel_handled:
                    cancel_handled = True
                    self.cancel_running()
                    for fut in list(futures):
                        if fut.cancel():
                            it = futures.pop(fut)
                            res = ConvertResult("已取消", "用户已取消")
                            counts[res.status] += 1
                            done += 1
                            report(it, res)
                    if on_progress:
                        on_progress(done, total, dict(counts))
                    if not futures:
                        break

                done_futures, _ = wait(list(futures), timeout=0.1, return_when=FIRST_COMPLETED)
                for fut in done_futures:
                    it = futures.pop(fut)
                    try:
                        res = fut.result()
                    except Exception as exc:
                        msg = str(exc) or exc.__class__.__name__
                        res = ConvertResult("失败", _short_message(msg), detail=msg)
                    counts[res.status] = counts.get(res.status, 0) + 1
                    done += 1
                    report(it, res)
                    if on_progress:
                        on_progress(done, total, dict(counts))
        finally:
            for fut in futures:
                fut.cancel()
            executor.shutdown(wait=True, cancel_futures=True)

        return counts