import fnmatch
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional


@dataclass
class Rule:
    name: str
    patterns: List[str]
    description: str = ""
    default_disabled: bool = False
    enabled: bool = True


@dataclass
class RuleCategory:
    name: str
    rules: List[Rule] = field(default_factory=list)


@dataclass
class MatchResult:
    path: str
    is_dir: bool
    size: int
    mtime: float
    rule_name: str
    category: str
    description: str


class RuleEngine:
    def __init__(self, config: dict):
        self.config = config
        self.global_keep = config.get("global_keep", {})
        self.dangerous_paths = config.get("dangerous_paths", [])
        self.categories: List[RuleCategory] = []
        self._load_rules()

    def _load_rules(self):
        build_caches = self.config.get("build_caches", [])
        log_files = self.config.get("log_files", [])

        self.categories.append(
            RuleCategory(
                name="build_caches",
                rules=[
                    Rule(
                        name=r["name"],
                        patterns=r["patterns"],
                        description=r.get("description", ""),
                        default_disabled=r.get("default_disabled", False),
                        enabled=not r.get("default_disabled", False),
                    )
                    for r in build_caches
                ],
            )
        )
        self.categories.append(
            RuleCategory(
                name="log_files",
                rules=[
                    Rule(
                        name=r["name"],
                        patterns=r["patterns"],
                        description=r.get("description", ""),
                        default_disabled=r.get("default_disabled", False),
                        enabled=not r.get("default_disabled", False),
                    )
                    for r in log_files
                ],
            )
        )

    def get_all_rules(self) -> List[Rule]:
        rules = []
        for cat in self.categories:
            rules.extend(cat.rules)
        return rules

    def get_enabled_rules(self) -> List[Rule]:
        return [r for r in self.get_all_rules() if r.enabled]

    def toggle_rule(self, rule_name: str, enabled: bool):
        for rule in self.get_all_rules():
            if rule.name == rule_name:
                rule.enabled = enabled
                return True
        return False

    def match_path(self, path: str, is_dir: bool) -> Optional[MatchResult]:
        abs_path = os.path.abspath(path)
        norm_path = abs_path.replace(os.sep, "/")

        for category in self.categories:
            for rule in category.rules:
                if not rule.enabled:
                    continue
                for pattern in rule.patterns:
                    if self._match_pattern(norm_path, pattern, is_dir):
                        try:
                            stat = os.stat(path)
                            size = stat.st_size if not is_dir else self._dir_size(path)
                            return MatchResult(
                                path=abs_path,
                                is_dir=is_dir,
                                size=size,
                                mtime=stat.st_mtime,
                                rule_name=rule.name,
                                category=category.name,
                                description=rule.description,
                            )
                        except (OSError, PermissionError):
                            continue
        return None

    def _match_pattern(self, norm_path: str, pattern: str, is_dir: bool) -> bool:
        pattern = pattern.replace("\\", "/")

        if pattern.startswith("**/"):
            sub_pattern = pattern[3:]
            if norm_path.endswith("/" + sub_pattern) or norm_path.endswith(sub_pattern):
                return True

            basename = os.path.basename(norm_path)
            if fnmatch.fnmatch(basename, sub_pattern):
                return True

            parts = norm_path.split("/")
            for i in range(len(parts)):
                partial = "/".join(parts[i:])
                if fnmatch.fnmatch(partial, sub_pattern) or fnmatch.fnmatch(partial, sub_pattern + "/*"):
                    return True

        if fnmatch.fnmatch(norm_path, pattern):
            return True

        basename = os.path.basename(norm_path)
        if fnmatch.fnmatch(basename, pattern):
            return True

        return False

    @staticmethod
    def _dir_size(path: str) -> int:
        total = 0
        try:
            for entry in os.scandir(path):
                try:
                    if entry.is_file(follow_symlinks=False):
                        total += entry.stat(follow_symlinks=False).st_size
                    elif entry.is_dir(follow_symlinks=False):
                        total += RuleEngine._dir_size(entry.path)
                except (OSError, PermissionError):
                    continue
        except (OSError, PermissionError):
            pass
        return total

    def is_dangerous_path(self, path: str) -> bool:
        abs_path = os.path.abspath(path).lower().replace("\\", "/")
        for dangerous in self.dangerous_paths:
            d = dangerous.lower().replace("\\", "/")
            if abs_path == d or abs_path.startswith(d + "/"):
                return True
        return False

    def should_keep_by_age(self, mtime: float, max_age_days: Optional[float] = None) -> bool:
        import time
        age_days = (time.time() - mtime) / 86400
        min_age = max_age_days if max_age_days is not None else self.global_keep.get("min_age_days", 7)
        return age_days < min_age

    def should_keep_by_size(self, size: int, min_size_kb: Optional[int] = None) -> bool:
        min_size = min_size_kb if min_size_kb is not None else self.global_keep.get("min_size_kb", 0)
        return size < (min_size * 1024)
