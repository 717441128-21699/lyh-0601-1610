import json
import sys
import time
from collections import defaultdict
from typing import List

from .cleaner import CleanItemResult
from .rules import MatchResult
from .scanner import ScanStats


def human_size(num_bytes: int) -> str:
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if abs(num_bytes) < 1024.0:
            return f"{num_bytes:.2f} {unit}"
        num_bytes /= 1024.0
    return f"{num_bytes:.2f} PB"


def format_timestamp(ts: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


def group_matches_by_rule(matches: List[MatchResult]) -> dict:
    groups = defaultdict(list)
    for m in matches:
        groups[m.rule_name].append(m)
    return dict(groups)


def group_matches_by_category(matches: List[MatchResult]) -> dict:
    groups = defaultdict(list)
    for m in matches:
        groups[m.category].append(m)
    return dict(groups)


def generate_scan_report(
    matches: List[MatchResult],
    stats: ScanStats,
    root_path: str,
    machine_readable: bool = False,
) -> str:
    if machine_readable:
        return json.dumps(
            {
                "root_path": root_path,
                "total_matches": len(matches),
                "total_size": sum(m.size for m in matches),
                "stats": {
                    "total_files": stats.total_files,
                    "total_dirs": stats.total_dirs,
                    "matched_files": stats.matched_files,
                    "matched_dirs": stats.matched_dirs,
                    "filtered_by_age": stats.filtered_by_age,
                    "filtered_by_size": stats.filtered_by_size,
                    "skipped_errors": stats.skipped_errors,
                },
                "matches": [
                    {
                        "path": m.path,
                        "is_dir": m.is_dir,
                        "size": m.size,
                        "mtime": m.mtime,
                        "rule_name": m.rule_name,
                        "category": m.category,
                    }
                    for m in matches
                ],
            },
            ensure_ascii=False,
            indent=2,
        )

    lines = []
    lines.append("=" * 60)
    lines.append("  扫描报告")
    lines.append("=" * 60)
    lines.append(f"扫描目录: {root_path}")
    lines.append(f"扫描时间: {format_timestamp(time.time())}")
    lines.append("")
    lines.append("--- 扫描统计 ---")
    lines.append(f"  遍历文件数:     {stats.total_files}")
    lines.append(f"  遍历目录数:     {stats.total_dirs}")
    lines.append(f"  匹配文件数:     {stats.matched_files}")
    lines.append(f"  匹配目录数:     {stats.matched_dirs}")
    lines.append(f"  按时间过滤:     {stats.filtered_by_age}")
    lines.append(f"  按大小过滤:     {stats.filtered_by_size}")
    lines.append(f"  权限错误跳过:   {stats.skipped_errors}")
    lines.append("")

    total_size = sum(m.size for m in matches)
    lines.append(f"--- 可清理概览 ---")
    lines.append(f"  可清理项目数:   {len(matches)}")
    lines.append(f"  可释放空间:     {human_size(total_size)}")
    lines.append("")

    by_category = group_matches_by_category(matches)
    lines.append("--- 按类型分类 ---")
    for cat, items in sorted(by_category.items()):
        cat_size = sum(i.size for i in items)
        lines.append(f"  {cat}:")
        lines.append(f"    数量: {len(items)}, 大小: {human_size(cat_size)}")
        by_rule = group_matches_by_rule(items)
        for rule_name, rule_items in sorted(by_rule.items()):
            rule_size = sum(i.size for i in rule_items)
            desc = rule_items[0].description
            lines.append(f"      - {rule_name} ({desc}): {len(rule_items)} 项, {human_size(rule_size)}")
    lines.append("")

    lines.append("--- 可清理项目 (前50项) ---")
    sorted_matches = sorted(matches, key=lambda m: m.size, reverse=True)
    for m in sorted_matches[:50]:
        type_tag = "[DIR]" if m.is_dir else "[FILE]"
        lines.append(
            f"  {type_tag} {human_size(m.size):>12}  {format_timestamp(m.mtime)}  {m.path}"
        )
    if len(sorted_matches) > 50:
        lines.append(f"  ... 还有 {len(sorted_matches) - 50} 项未显示")

    return "\n".join(lines)


def generate_clean_report(
    results: List[CleanItemResult],
    machine_readable: bool = False,
) -> str:
    deleted = [r for r in results if r.success]
    skipped = [r for r in results if r.skipped]
    errors = [r for r in results if not r.success and not r.skipped]

    freed_bytes = sum(r.size for r in deleted)

    if machine_readable:
        return json.dumps(
            {
                "total": len(results),
                "deleted": len(deleted),
                "skipped": len(skipped),
                "errors": len(errors),
                "freed_bytes": freed_bytes,
                "freed_human": human_size(freed_bytes),
                "items": [
                    {
                        "path": r.path,
                        "is_dir": r.is_dir,
                        "size": r.size,
                        "success": r.success,
                        "skipped": r.skipped,
                        "skip_reason": r.skip_reason,
                        "error": r.error,
                    }
                    for r in results
                ],
            },
            ensure_ascii=False,
            indent=2,
        )

    lines = []
    lines.append("=" * 60)
    lines.append("  清理报告")
    lines.append("=" * 60)
    lines.append(f"执行时间: {format_timestamp(time.time())}")
    lines.append("")
    lines.append(f"--- 执行结果 ---")
    lines.append(f"  处理项目总数:   {len(results)}")
    lines.append(f"  成功删除:       {len(deleted)}")
    lines.append(f"  跳过:           {len(skipped)}")
    lines.append(f"  错误:           {len(errors)}")
    lines.append(f"  释放空间:       {human_size(freed_bytes)}")
    lines.append("")

    if skipped:
        lines.append("--- 跳过的项目 ---")
        skip_reasons = defaultdict(list)
        for r in skipped:
            skip_reasons[r.skip_reason or "未知"].append(r)
        for reason, items in skip_reasons.items():
            lines.append(f"  原因: {reason} ({len(items)} 项)")
            for r in items[:5]:
                lines.append(f"    - {r.path}")
            if len(items) > 5:
                lines.append(f"    ... 还有 {len(items) - 5} 项")
        lines.append("")

    if errors:
        lines.append("--- 错误项目 ---")
        for r in errors[:20]:
            lines.append(f"  {r.path}: {r.error}")
        if len(errors) > 20:
            lines.append(f"  ... 还有 {len(errors) - 20} 项错误未显示")

    return "\n".join(lines)
