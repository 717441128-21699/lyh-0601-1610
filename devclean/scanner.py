import os
import time
from dataclasses import dataclass, field
from typing import Callable, List, Optional

from .rules import MatchResult, RuleEngine


@dataclass
class ScanFilter:
    max_age_days: Optional[float] = None
    min_size_kb: Optional[int] = None
    max_size_kb: Optional[int] = None
    include_categories: Optional[List[str]] = None
    exclude_rules: Optional[List[str]] = None


@dataclass
class ScanStats:
    total_files: int = 0
    total_dirs: int = 0
    matched_files: int = 0
    matched_dirs: int = 0
    filtered_by_age: int = 0
    filtered_by_size: int = 0
    skipped_errors: int = 0
    total_size: int = 0


@dataclass
class ScanResult:
    matches: List[MatchResult] = field(default_factory=list)
    stats: ScanStats = field(default_factory=ScanStats)


class Scanner:
    def __init__(self, rule_engine: RuleEngine):
        self.rule_engine = rule_engine

    def scan(
        self,
        root_path: str,
        scan_filter: Optional[ScanFilter] = None,
        progress_cb: Optional[Callable[[str], None]] = None,
    ) -> ScanResult:
        scan_filter = scan_filter or ScanFilter()
        result = ScanResult()
        root_path = os.path.abspath(root_path)

        if not os.path.exists(root_path):
            raise FileNotFoundError(f"路径不存在: {root_path}")

        if os.path.isfile(root_path):
            self._scan_file(root_path, scan_filter, result, progress_cb)
            return result

        for dirpath, dirnames, filenames in os.walk(root_path, topdown=True):
            self._scan_directory(
                dirpath,
                dirnames,
                filenames,
                scan_filter,
                result,
                progress_cb,
            )

        result.stats.total_size = sum(m.size for m in result.matches)
        return result

    def _scan_directory(
        self,
        dirpath: str,
        dirnames: List[str],
        filenames: List[str],
        scan_filter: ScanFilter,
        result: ScanResult,
        progress_cb: Optional[Callable[[str], None]],
    ):
        for d in list(dirnames):
            full_dir = os.path.join(dirpath, d)
            result.stats.total_dirs += 1

            if progress_cb:
                progress_cb(full_dir)

            match = self.rule_engine.match_path(full_dir, is_dir=True)
            if match and self._passes_filters(match, scan_filter, result):
                result.matches.append(match)
                result.stats.matched_dirs += 1
                dirnames.remove(d)
                continue

        for f in filenames:
            full_file = os.path.join(dirpath, f)
            self._scan_file(full_file, scan_filter, result, progress_cb)

    def _scan_file(
        self,
        filepath: str,
        scan_filter: ScanFilter,
        result: ScanResult,
        progress_cb: Optional[Callable[[str], None]],
    ):
        result.stats.total_files += 1

        if progress_cb:
            progress_cb(filepath)

        try:
            match = self.rule_engine.match_path(filepath, is_dir=False)
            if match and self._passes_filters(match, scan_filter, result):
                result.matches.append(match)
                result.stats.matched_files += 1
        except (OSError, PermissionError):
            result.stats.skipped_errors += 1

    def _passes_filters(
        self,
        match: MatchResult,
        scan_filter: ScanFilter,
        result: ScanResult,
    ) -> bool:
        if scan_filter.include_categories:
            if match.category not in scan_filter.include_categories:
                return False

        if scan_filter.exclude_rules:
            if match.rule_name in scan_filter.exclude_rules:
                return False

        if scan_filter.max_age_days is not None or self.rule_engine.global_keep.get("min_age_days"):
            age = (time.time() - match.mtime) / 86400
            min_age = scan_filter.max_age_days if scan_filter.max_age_days is not None else self.rule_engine.global_keep.get("min_age_days", 7)
            if age < min_age:
                result.stats.filtered_by_age += 1
                return False

        if scan_filter.min_size_kb is not None or self.rule_engine.global_keep.get("min_size_kb", 0):
            min_size = scan_filter.min_size_kb if scan_filter.min_size_kb is not None else self.rule_engine.global_keep.get("min_size_kb", 0)
            if match.size < (min_size * 1024):
                result.stats.filtered_by_size += 1
                return False

        if scan_filter.max_size_kb is not None:
            if match.size > (scan_filter.max_size_kb * 1024):
                result.stats.filtered_by_size += 1
                return False

        return True
