"""视频转音频的核心逻辑：扫描视频文件并调用 FFmpeg 提取音轨。

不依赖界面库，可单独用于脚本或测试。整体流程：

    扫描路径 scan_video_paths() → TaskItem 列表
        ↓
    VideoConverterEngine.convert_batch() → 线程池并行 convert_one()
        ↓
    _ffmpeg_args() 按输出格式拼装参数 → _run_tool() → _publish() 原子写入

支持 MP3 / M4A / WAV / FLAC 四种输出格式；所有进度通过回调交给上层界面。
"""
from __future__ import annotations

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
from typing import Callable, Sequence

from .converter import (
    ConversionCancelled,
    ConversionError,
    ConvertResult,
    TaskItem,
    _path_key,
    _sanitize_base,
    _short_message,
    format_size,
    natural_key,
)

VIDEO_SUFFIXES: tuple[str, ...] = (
    ".mp4", ".m4v", ".mkv", ".mov", ".avi", ".wmv", ".flv", ".webm",
    ".ts", ".mts", ".m2ts", ".mpg", ".mpeg", ".3gp", ".rmvb", ".rm",
    ".vob", ".ogv", ".asf", ".f4v",
)

VIDEO_FORMAT_OPTIONS: tuple[str, ...] = (
    "MP3（兼容性最好）",
    "M4A（AAC）",
    "WAV（无损）",
    "FLAC（无损）",
)
DEFAULT_VIDEO_FORMAT = VIDEO_FORMAT_OPTIONS[0]

VIDEO_BITRATE_OPTIONS: tuple[str, ...] = (
    "320 kbps",
    "256 kbps",
    "192 kbps（推荐）",
    "128 kbps",
)
DEFAULT_VIDEO_BITRATE = VIDEO_BITRATE_OPTIONS[2]

_VIDEO_FORMAT_EXTS = {
    "MP3": ".mp3",
    "M4A": ".m4a",
    "WAV": ".wav",
    "FLAC": ".flac",
}


def video_format_code(label: str) -> str:
    """从界面格式标签提取 MP3 / M4A / WAV / FLAC 代码。"""
    code = (label or "").split("（")[0].strip().upper()
    return code if code in _VIDEO_FORMAT_EXTS else "MP3"


def video_output_ext(label: str) -> str:
    """根据格式标签返回输出文件扩展名（含点号）。"""
    return _VIDEO_FORMAT_EXTS[video_format_code(label)]


def match_video_suffix(filename: str) -> str | None:
    """匹配支持的视频后缀，返回小写后缀或 None。"""
    lower = filename.lower()
    for suffix in VIDEO_SUFFIXES:
        if lower.endswith(suffix) and len(lower) > len(suffix):
            return suffix
    return None


def scan_video_paths(
    paths: Sequence[str | os.PathLike[str]],
    exclude_dirs: Sequence[str | os.PathLike[str]] = (),
) -> tuple[list[TaskItem], dict[str, int]]:
    """扫描文件/文件夹中的视频，返回候选任务列表与统计信息。"""
    stats = {"dirs": 0, "files": 0, "unsupported": 0, "missing": 0, "errors": 0}
    exclude: list[Path] = []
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
            kept: list[str] = []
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
                suffix = match_video_suffix(fname)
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
            suffix = match_video_suffix(p.name)
            if suffix:
                raw.append((p, Path()))
            else:
                stats["unsupported"] += 1

    items: list[TaskItem] = []
    for full, rel in raw:
        suffix = match_video_suffix(full.name)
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
                base_name=full.name[: -len(suffix)],
                suffix=suffix,
                kind="video",
                format_label=suffix[1:].upper(),
                size=size,
            )
        )
    return items, stats


@dataclass
class VideoConvertOptions:
    """视频提取音轨选项：目标格式、码率、目录结构、覆盖策略与并发数。"""

    format_label: str = DEFAULT_VIDEO_FORMAT
    bitrate_label: str = DEFAULT_VIDEO_BITRATE
    preserve_structure: bool = True
    overwrite: bool = False
    max_workers: int | None = None


StageCallback = Callable[[TaskItem, str, str], None]
UpdateCallback = Callable[[int, str, str, Path | None, str], None]
ProgressCallback = Callable[[int, int, dict[str, int]], None]
LogCallback = Callable[[str], None]


def _bitrate_kbps(label: str) -> str:
    """从码率标签中提取数字 kbps，解析失败时回到 192。"""
    match = re.match(r"(\d+)", label or "")
    return match.group(1) if match else "192"


def _friendly_video_error(output: str, returncode: int) -> str:
    """识别常见 FFmpeg 报错并转换成简短中文提示。"""
    lines = [line.strip() for line in (output or "").splitlines() if line.strip()]
    msg = lines[-1] if lines else f"FFmpeg 异常退出（代码 {returncode}）"
    low = "\n".join(lines).lower()
    if (
        "does not contain any stream" in low
        or "matches no streams" in low
        or "stream map" in low
        or ("0:a:0" in low and "invalid argument" in low)
    ):
        return "该视频没有可用的音轨"
    if "permission denied" in low or "access is denied" in low:
        return "没有权限读取该文件"
    if "invalid data found" in low:
        return "无法识别该视频文件，可能已损坏"
    if "no space left" in low:
        return "磁盘空间不足"
    msg = re.sub(r"^\[[^\]]+\]\s*", "", msg)
    return "音频提取失败：" + _short_message(msg, 170)


class VideoConverterEngine:
    """视频提取音轨引擎，接口风格与 converter.ConverterEngine 保持一致。"""

    def __init__(self, ffmpeg_path: str | os.PathLike[str], max_workers: int | None = None):
        """保存 FFmpeg 路径并初始化取消/输出名预占状态。"""
        self.ffmpeg_path = Path(ffmpeg_path)
        cpu = os.cpu_count() or 2
        self.max_workers = max_workers or max(1, min(4, cpu))
        self._procs: set[subprocess.Popen] = set()
        self._procs_lock = threading.Lock()
        self._dest_lock = threading.Lock()
        self._reserved: set[str] = set()

    def _run_tool(self, cmd: list[str], cancel_event: threading.Event, cwd: str | None = None) -> tuple[int, str]:
        """运行 FFmpeg 并合并标准输出/错误输出；取消时抛出 ConversionCancelled。"""
        if cancel_event.is_set():
            raise ConversionCancelled()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        env = os.environ.copy()
        env["PATH"] = str(self.ffmpeg_path.parent) + os.pathsep + env.get("PATH", "")
        try:
            proc = subprocess.Popen(
                cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", cwd=cwd, env=env, creationflags=flags,
            )
        except OSError as exc:
            raise ConversionError(f"无法启动 FFmpeg：{exc}") from exc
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
        """终止当前引擎启动的全部 FFmpeg 子进程。"""
        with self._procs_lock:
            procs = list(self._procs)
        for proc in procs:
            try:
                proc.kill()
            except OSError:
                pass

    def _allocate_destination(self, item: TaskItem, out_root: Path, options: VideoConvertOptions) -> Path:
        """分配不冲突的输出文件路径，并在当前批次内预占文件名。"""
        ext = video_output_ext(options.format_label)
        rel = item.rel_dir if options.preserve_structure else Path()
        dest_dir = out_root / rel
        base = _sanitize_base(item.base_name)
        with self._dest_lock:
            candidate = dest_dir / f"{base}{ext}"
            key = _path_key(candidate)
            n = 0
            while True:
                collision_with_run = key in self._reserved
                if not collision_with_run and (options.overwrite or not candidate.exists()):
                    break
                n += 1
                candidate = dest_dir / f"{base} ({n}){ext}"
                key = _path_key(candidate)
            self._reserved.add(key)
            return candidate

    def _release_destination(self, dest: Path | None) -> None:
        """失败或取消时释放输出路径预占。"""
        if dest is None:
            return
        with self._dest_lock:
            self._reserved.discard(_path_key(dest))

    def _publish(self, src: Path, dest: Path, ext: str, cancel_event: threading.Event) -> None:
        """通过临时分片文件把输出安全写入最终位置。"""
        if cancel_event.is_set():
            raise ConversionCancelled()
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.parent / f"_v2a_{uuid.uuid4().hex[:10]}.part{ext}"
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

    def _ffmpeg_args(self, src: Path, dst: Path, options: VideoConvertOptions) -> list[str]:
        """按输出格式拼装 FFmpeg 参数：仅保留首条音轨与元数据，丢弃视频/字幕。"""
        code = video_format_code(options.format_label)
        cmd = [
            str(self.ffmpeg_path), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-i", str(src), "-vn", "-sn", "-dn", "-map", "0:a:0",
            "-map_metadata", "0", "-map_chapters", "-1",
        ]
        if code == "MP3":
            cmd += ["-c:a", "libmp3lame", "-b:a", f"{_bitrate_kbps(options.bitrate_label)}k",
                    "-id3v2_version", "3", "-write_id3v1", "1"]
        elif code == "M4A":
            cmd += ["-c:a", "aac", "-b:a", f"{_bitrate_kbps(options.bitrate_label)}k", "-movflags", "+faststart"]
        elif code == "WAV":
            cmd += ["-c:a", "pcm_s16le"]
        else:
            cmd += ["-c:a", "flac", "-compression_level", "5"]
        cmd.append(str(dst))
        return cmd

    def convert_one(
        self,
        item: TaskItem,
        out_root: Path,
        options: VideoConvertOptions,
        cancel_event: threading.Event | None = None,
        stage_cb: StageCallback | None = None,
    ) -> ConvertResult:
        """提取单个视频的音轨，并把所有异常归类为 ConvertResult。"""
        cancel_event = cancel_event or threading.Event()
        dest: Path | None = None
        tmp_dir: Path | None = None
        ext = video_output_ext(options.format_label)
        try:
            if cancel_event.is_set():
                raise ConversionCancelled()
            tmp_dir = Path(tempfile.mkdtemp(prefix="v2a_"))
            out_file = tmp_dir / f"out_{uuid.uuid4().hex[:8]}{ext}"
            if stage_cb:
                stage_cb(item, "处理中", "正在提取音轨…")
            rc, out = self._run_tool(self._ffmpeg_args(item.path, out_file, options), cancel_event, cwd=str(tmp_dir))
            if rc != 0 or not out_file.exists() or out_file.stat().st_size <= 0:
                raise ConversionError(_friendly_video_error(out, rc))
            dest = self._allocate_destination(item, out_root, options)
            if _path_key(dest) == _path_key(item.path):
                raise ConversionError("输出文件与源文件路径相同")
            if stage_cb:
                stage_cb(item, "处理中", f"正在写入 {ext[1:].upper()}…")
            self._publish(out_file, dest, ext, cancel_event)
            return ConvertResult("已完成", f"已转为 {ext[1:].upper()} · {dest.name}", dest)
        except ConversionCancelled:
            self._release_destination(dest)
            return ConvertResult("已取消", "用户已取消")
        except ConversionError as exc:
            self._release_destination(dest)
            msg = str(exc)
            return ConvertResult("失败", _short_message(msg), detail=msg)
        except Exception as exc:
            self._release_destination(dest)
            msg = str(exc) or exc.__class__.__name__
            return ConvertResult("失败", _short_message(msg), detail=msg)
        finally:
            if tmp_dir is not None:
                shutil.rmtree(tmp_dir, ignore_errors=True)

    def convert_batch(
        self,
        items: Sequence[TaskItem],
        out_root: str | os.PathLike[str],
        options: VideoConvertOptions,
        cancel_event: threading.Event,
        on_item_update: UpdateCallback | None = None,
        on_progress: ProgressCallback | None = None,
        on_log: LogCallback | None = None,
    ) -> dict[str, int]:
        """并行提取一批视频的音轨，返回与音乐引擎一致的统计字典。"""
        out_root = Path(out_root)
        pending = list(items)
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

        executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="v2a")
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
                            counts[res.status] = counts.get(res.status, 0) + 1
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