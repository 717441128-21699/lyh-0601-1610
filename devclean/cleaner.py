import json
import os
import shutil
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .rules import MatchResult


@dataclass
class CleanItemResult:
    path: str
    is_dir: bool
    size: int
    success: bool
    skipped: bool = False
    skip_reason: str = ""
    error: str = ""


@dataclass
class CleanStats:
    total_items: int = 0
    deleted_files: int = 0
    deleted_dirs: int = 0
    skipped_files: int = 0
    skipped_dirs: int = 0
    errors: int = 0
    freed_bytes: int = 0


@dataclass
class Snapshot:
    id: str
    timestamp: float
    items: List[Dict] = field(default_factory=list)
    restore_base: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "timestamp": self.timestamp,
            "items": self.items,
            "restore_base": self.restore_base,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Snapshot":
        return cls(
            id=data["id"],
            timestamp=data["timestamp"],
            items=data.get("items", []),
            restore_base=data.get("restore_base", ""),
        )


class Cleaner:
    SNAPSHOT_DIR_NAME = ".devclean_snapshots"

    def __init__(self, snapshot_dir: Optional[str] = None):
        if snapshot_dir:
            self.snapshot_dir = snapshot_dir
        else:
            home = Path.home()
            self.snapshot_dir = str(home / self.SNAPSHOT_DIR_NAME)
        os.makedirs(self.snapshot_dir, exist_ok=True)

    def is_file_in_use(self, path: str) -> bool:
        if not os.path.exists(path):
            return False
        try:
            if os.name == "nt":
                return self._is_file_in_use_windows(path)
            else:
                return self._is_file_in_use_unix(path)
        except Exception:
            return False

    @staticmethod
    def _is_file_in_use_windows(path: str) -> bool:
        try:
            with open(path, "r+b"):
                pass
            return False
        except PermissionError:
            return True
        except OSError as e:
            return e.winerror in (32, 33)
        except Exception:
            return False

    @staticmethod
    def _is_file_in_use_unix(path: str) -> bool:
        try:
            import subprocess
            result = subprocess.run(
                ["fuser", path],
                capture_output=True,
                timeout=2,
            )
            return result.returncode == 0 and bool(result.stdout.strip())
        except Exception:
            try:
                os.rename(path, path)
                return False
            except OSError:
                return True

    def clean(
        self,
        matches: List[MatchResult],
        batch_size: int = 50,
        skip_in_use: bool = True,
        progress_cb: Optional[Callable[[CleanItemResult, int, int], None]] = None,
        batch_cb: Optional[Callable[[int, int], None]] = None,
    ) -> List[CleanItemResult]:
        snapshot = self._create_snapshot(matches)
        results: List[CleanItemResult] = []
        stats = CleanStats(total_items=len(matches))

        total = len(matches)
        for i in range(0, total, batch_size):
            batch = matches[i : i + batch_size]
            if batch_cb:
                batch_cb(i // batch_size + 1, (total + batch_size - 1) // batch_size)

            for j, match in enumerate(batch):
                result = self._clean_single(match, skip_in_use, snapshot)
                results.append(result)

                if result.success:
                    stats.freed_bytes += result.size
                    if result.is_dir:
                        stats.deleted_dirs += 1
                    else:
                        stats.deleted_files += 1
                elif result.skipped:
                    if result.is_dir:
                        stats.skipped_dirs += 1
                    else:
                        stats.skipped_files += 1
                else:
                    stats.errors += 1

                if progress_cb:
                    progress_cb(result, i + j + 1, total)

        self._save_snapshot(snapshot)
        return results

    def _clean_single(
        self,
        match: MatchResult,
        skip_in_use: bool,
        snapshot: Snapshot,
    ) -> CleanItemResult:
        result = CleanItemResult(
            path=match.path,
            is_dir=match.is_dir,
            size=match.size,
            success=False,
        )

        if not os.path.exists(match.path):
            result.skipped = True
            result.skip_reason = "文件不存在"
            return result

        if skip_in_use and not match.is_dir and self.is_file_in_use(match.path):
            result.skipped = True
            result.skip_reason = "文件正在使用"
            return result

        restored_path = self._move_to_snapshot(match.path, snapshot)
        if restored_path is None:
            try:
                if match.is_dir:
                    shutil.rmtree(match.path)
                else:
                    os.remove(match.path)
                result.success = True
                snapshot.items.append({
                    "original_path": match.path,
                    "restored_path": "",
                    "is_dir": match.is_dir,
                    "size": match.size,
                    "permanent": True,
                })
            except Exception as e:
                result.error = str(e)
        else:
            result.success = True
            snapshot.items.append({
                "original_path": match.path,
                "restored_path": restored_path,
                "is_dir": match.is_dir,
                "size": match.size,
                "permanent": False,
            })

        return result

    def _move_to_snapshot(self, path: str, snapshot: Snapshot) -> Optional[str]:
        try:
            rel_path = os.path.basename(path)
            safe_name = f"{uuid.uuid4().hex}_{rel_path}"
            dest = os.path.join(snapshot.restore_base, safe_name)
            if os.path.isdir(path):
                shutil.move(path, dest)
            else:
                shutil.move(path, dest)
            return dest
        except Exception:
            return None

    def _create_snapshot(self, matches: List[MatchResult]) -> Snapshot:
        snap_id = time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:8]
        restore_base = os.path.join(self.snapshot_dir, snap_id)
        os.makedirs(restore_base, exist_ok=True)
        return Snapshot(
            id=snap_id,
            timestamp=time.time(),
            restore_base=restore_base,
        )

    def _save_snapshot(self, snapshot: Snapshot):
        meta_path = os.path.join(self.snapshot_dir, f"{snapshot.id}.json")
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(snapshot.to_dict(), f, ensure_ascii=False, indent=2)

    def list_snapshots(self) -> List[Snapshot]:
        snapshots = []
        for fname in os.listdir(self.snapshot_dir):
            if fname.endswith(".json"):
                try:
                    with open(os.path.join(self.snapshot_dir, fname), "r", encoding="utf-8") as f:
                        data = json.load(f)
                        snapshots.append(Snapshot.from_dict(data))
                except Exception:
                    continue
        snapshots.sort(key=lambda s: s.timestamp, reverse=True)
        return snapshots

    def get_latest_snapshot(self) -> Optional[Snapshot]:
        snaps = self.list_snapshots()
        return snaps[0] if snaps else None

    def restore(
        self,
        snapshot_id: Optional[str] = None,
        progress_cb: Optional[Callable[[str, bool, str], None]] = None,
    ) -> dict:
        if snapshot_id:
            snap = None
            for s in self.list_snapshots():
                if s.id == snapshot_id:
                    snap = s
                    break
            if not snap:
                raise ValueError(f"找不到快照: {snapshot_id}")
        else:
            snap = self.get_latest_snapshot()
            if not snap:
                raise ValueError("没有可恢复的快照")

        restored = 0
        failed = 0
        skipped = 0

        for item in snap.items:
            original = item["original_path"]
            restored_path = item["restored_path"]
            is_permanent = item.get("permanent", False)

            if is_permanent or not restored_path or not os.path.exists(restored_path):
                skipped += 1
                if progress_cb:
                    progress_cb(original, False, "已永久删除，无法恢复")
                continue

            try:
                parent = os.path.dirname(original)
                os.makedirs(parent, exist_ok=True)
                if os.path.exists(original):
                    skipped += 1
                    if progress_cb:
                        progress_cb(original, False, "目标路径已存在")
                    continue
                shutil.move(restored_path, original)
                restored += 1
                if progress_cb:
                    progress_cb(original, True, "")
            except Exception as e:
                failed += 1
                if progress_cb:
                    progress_cb(original, False, str(e))

        if restored > 0 and all(not item.get("permanent", False) for item in snap.items if item.get("restored_path")):
            try:
                shutil.rmtree(snap.restore_base, ignore_errors=True)
                os.remove(os.path.join(self.snapshot_dir, f"{snap.id}.json"))
            except Exception:
                pass

        return {
            "snapshot_id": snap.id,
            "restored": restored,
            "failed": failed,
            "skipped": skipped,
            "total": len(snap.items),
        }
