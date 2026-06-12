import os
import sys

import click

from .cleaner import Cleaner
from .config import find_default_config, load_config
from .reporter import (
    format_timestamp,
    generate_clean_report,
    generate_scan_report,
    human_size,
)
from .rules import RuleEngine
from .scanner import ScanFilter, Scanner


@click.group(help="开发者日志清理工具 - 扫描并清理构建缓存和旧日志")
@click.option(
    "--config",
    "-c",
    type=click.Path(exists=False, dir_okay=False),
    help="配置文件路径",
)
@click.option(
    "--json",
    "json_output",
    is_flag=True,
    default=False,
    help="输出机器可读的 JSON 格式",
)
@click.pass_context
def cli(ctx, config, json_output):
    ctx.ensure_object(dict)
    ctx.obj["config_path"] = config
    ctx.obj["json_output"] = json_output
    ctx.obj["rule_engine"] = RuleEngine(load_config(config))


@cli.command("scan", help="扫描目录，识别可清理的文件")
@click.argument("path", type=click.Path(exists=True))
@click.option("--max-age", type=float, help="只清理超过 N 天的文件")
@click.option("--min-size", type=int, help="只清理大于 N KB 的文件")
@click.option("--max-size", type=int, help="只清理小于 N KB 的文件")
@click.option("--category", multiple=True, help="只扫描指定类别 (build_caches/log_files)")
@click.option("--exclude-rule", multiple=True, help="排除指定规则")
@click.option("--verbose", "-v", is_flag=True, help="显示详细扫描进度")
@click.pass_context
def cmd_scan(ctx, path, max_age, min_size, max_size, category, exclude_rule, verbose):
    rule_engine = ctx.obj["rule_engine"]
    scanner = Scanner(rule_engine)

    scan_filter = ScanFilter(
        max_age_days=max_age,
        min_size_kb=min_size,
        max_size_kb=max_size,
        include_categories=list(category) if category else None,
        exclude_rules=list(exclude_rule) if exclude_rule else None,
    )

    progress_cb = None
    if verbose and not ctx.obj["json_output"]:
        count = [0]

        def progress(p):
            count[0] += 1
            if count[0] % 100 == 0:
                click.echo(f"  已扫描 {count[0]} 项...", err=True)

        progress_cb = progress
        click.echo(f"开始扫描: {path}", err=True)

    result = scanner.scan(path, scan_filter, progress_cb)

    report = generate_scan_report(
        result.matches,
        result.stats,
        path,
        machine_readable=ctx.obj["json_output"],
    )
    click.echo(report)


@cli.command("preview", help="预览可清理的文件（等同 scan，语义更清晰）")
@click.argument("path", type=click.Path(exists=True))
@click.option("--max-age", type=float, help="只清理超过 N 天的文件")
@click.option("--min-size", type=int, help="只清理大于 N KB 的文件")
@click.option("--max-size", type=int, help="只清理小于 N KB 的文件")
@click.option("--category", multiple=True, help="只扫描指定类别")
@click.option("--exclude-rule", multiple=True, help="排除指定规则")
@click.pass_context
def cmd_preview(ctx, path, max_age, min_size, max_size, category, exclude_rule):
    ctx.invoke(
        cmd_scan,
        path=path,
        max_age=max_age,
        min_size=min_size,
        max_size=max_size,
        category=category,
        exclude_rule=exclude_rule,
        verbose=False,
    )


@cli.command("clean", help="执行清理操作")
@click.argument("path", type=click.Path(exists=True))
@click.option("--max-age", type=float, help="只清理超过 N 天的文件")
@click.option("--min-size", type=int, help="只清理大于 N KB 的文件")
@click.option("--max-size", type=int, help="只清理小于 N KB 的文件")
@click.option("--category", multiple=True, help="只清理指定类别")
@click.option("--exclude-rule", multiple=True, help="排除指定规则")
@click.option("--batch-size", type=int, default=50, show_default=True, help="每批处理数量")
@click.option("--skip-in-use/--no-skip-in-use", default=True, show_default=True, help="跳过正在使用的文件")
@click.option("--yes", "-y", is_flag=True, help="跳过确认")
@click.option("--dry-run", is_flag=True, help="仅预览不实际删除")
@click.pass_context
def cmd_clean(ctx, path, max_age, min_size, max_size, category, exclude_rule,
              batch_size, skip_in_use, yes, dry_run):
    rule_engine = ctx.obj["rule_engine"]
    json_output = ctx.obj["json_output"]

    if rule_engine.is_dangerous_path(path):
        if not yes:
            click.echo(f"警告: {path} 位于危险路径区域！", err=True)
            click.echo("此操作可能导致系统不稳定或数据丢失。", err=True)
            if not click.confirm("确定要继续吗？请再次确认", default=False):
                click.echo("已取消。", err=True)
                sys.exit(1)
        elif not json_output:
            click.echo(f"警告: {path} 位于危险路径区域，已强制确认。", err=True)

    scanner = Scanner(rule_engine)
    scan_filter = ScanFilter(
        max_age_days=max_age,
        min_size_kb=min_size,
        max_size_kb=max_size,
        include_categories=list(category) if category else None,
        exclude_rules=list(exclude_rule) if exclude_rule else None,
    )

    if not json_output:
        click.echo(f"扫描目录: {path}", err=True)
    result = scanner.scan(path, scan_filter)

    if not result.matches:
        if json_output:
            click.echo('{"total": 0, "message": "没有可清理的项目"}')
        else:
            click.echo("没有可清理的项目。")
        return

    total_size = sum(m.size for m in result.matches)

    if dry_run:
        if not json_output:
            click.echo(f"[预览模式] 将清理 {len(result.matches)} 项，释放 {human_size(total_size)}", err=True)
            click.echo("（未实际执行删除）", err=True)
        report = generate_scan_report(result.matches, result.stats, path, json_output)
        click.echo(report)
        return

    if not yes and not json_output:
        click.echo(f"将清理 {len(result.matches)} 项，预计释放 {human_size(total_size)}")
        if not click.confirm("确定要继续吗？", default=False):
            click.echo("已取消。")
            return

    cleaner = Cleaner()

    def item_progress(item_result, current, total):
        if not json_output:
            status = "OK" if item_result.success else ("SKIP" if item_result.skipped else "ERR")
            click.echo(
                f"  [{current}/{total}] {status} {human_size(item_result.size):>12} {item_result.path}",
                err=True,
            )

    def batch_progress(batch_num, total_batches):
        if not json_output:
            click.echo(f"--- 批次 {batch_num}/{total_batches} ---", err=True)

    clean_results = cleaner.clean(
        result.matches,
        batch_size=batch_size,
        skip_in_use=skip_in_use,
        progress_cb=item_progress,
        batch_cb=batch_progress,
    )

    report = generate_clean_report(clean_results, machine_readable=json_output)
    click.echo(report)


@cli.command("rules", help="查看和管理清理规则")
@click.option("--list", "list_rules", is_flag=True, help="列出所有规则")
@click.option("--enable", "enable_rule", type=str, help="启用指定规则")
@click.option("--disable", "disable_rule", type=str, help="禁用指定规则")
@click.option("--show-config", is_flag=True, help="显示当前配置文件路径")
@click.pass_context
def cmd_rules(ctx, list_rules, enable_rule, disable_rule, show_config):
    rule_engine = ctx.obj["rule_engine"]
    json_output = ctx.obj["json_output"]

    if show_config:
        config_path = ctx.obj["config_path"] or find_default_config()
        if json_output:
            click.echo(f'{{"config_path": "{config_path or "未找到使用内置默认配置"}"}}')
        else:
            click.echo(f"配置文件: {config_path or '未找到，使用内置默认配置'}")
        return

    if enable_rule:
        if rule_engine.toggle_rule(enable_rule, True):
            click.echo(f"已启用规则: {enable_rule}")
        else:
            click.echo(f"未找到规则: {enable_rule}", err=True)
            sys.exit(1)
        return

    if disable_rule:
        if rule_engine.toggle_rule(disable_rule, False):
            click.echo(f"已禁用规则: {disable_rule}")
        else:
            click.echo(f"未找到规则: {disable_rule}", err=True)
            sys.exit(1)
        return

    list_rules = True
    if list_rules:
        if json_output:
            import json
            data = []
            for cat in rule_engine.categories:
                for r in cat.rules:
                    data.append({
                        "name": r.name,
                        "category": cat.name,
                        "description": r.description,
                        "enabled": r.enabled,
                        "patterns": r.patterns,
                    })
            click.echo(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            click.echo("=" * 60)
            click.echo("  清理规则列表")
            click.echo("=" * 60)
            for cat in rule_engine.categories:
                click.echo(f"\n[{cat.name}]")
                for r in cat.rules:
                    status = "✓" if r.enabled else "✗"
                    click.echo(f"  {status} {r.name} - {r.description}")
                    click.echo(f"    匹配模式: {', '.join(r.patterns)}")
                    if r.default_disabled:
                        click.echo("    (默认禁用)")


@cli.command("restore", help="撤回最近一次清理操作")
@click.option("--snapshot-id", type=str, help="指定快照 ID（默认使用最新快照）")
@click.option("--list", "list_snapshots", is_flag=True, help="列出所有可用快照")
@click.option("--yes", "-y", is_flag=True, help="跳过确认")
@click.pass_context
def cmd_restore(ctx, snapshot_id, list_snapshots, yes):
    cleaner = Cleaner()
    json_output = ctx.obj["json_output"]

    if list_snapshots:
        snapshots = cleaner.list_snapshots()
        if json_output:
            import json
            data = [
                {
                    "id": s.id,
                    "timestamp": s.timestamp,
                    "time_str": format_timestamp(s.timestamp),
                    "item_count": len(s.items),
                }
                for s in snapshots
            ]
            click.echo(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            if not snapshots:
                click.echo("没有可用的快照。")
                return
            click.echo("=" * 60)
            click.echo("  可用快照列表")
            click.echo("=" * 60)
            for s in snapshots:
                click.echo(
                    f"  ID: {s.id} | 时间: {format_timestamp(s.timestamp)} | 项目数: {len(s.items)}"
                )
        return

    if not snapshot_id:
        latest = cleaner.get_latest_snapshot()
        if latest:
            snapshot_id = latest.id
            if not json_output:
                click.echo(f"使用最新快照: {snapshot_id} ({format_timestamp(latest.timestamp)})")
        else:
            if json_output:
                click.echo('{"error": "没有可恢复的快照"}')
            else:
                click.echo("没有可恢复的快照。", err=True)
            sys.exit(1)

    if not yes and not json_output:
        if not click.confirm(f"确定要恢复快照 {snapshot_id} 吗？", default=True):
            click.echo("已取消。")
            return

    def progress(path, success, error):
        if not json_output:
            status = "OK" if success else "FAIL"
            msg = f" - {error}" if error else ""
            click.echo(f"  {status} {path}{msg}", err=True)

    result = cleaner.restore(snapshot_id, progress_cb=progress)

    if json_output:
        import json
        click.echo(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        click.echo("")
        click.echo("=" * 40)
        click.echo("  恢复完成")
        click.echo("=" * 40)
        click.echo(f"  快照 ID:  {result['snapshot_id']}")
        click.echo(f"  总项目数: {result['total']}")
        click.echo(f"  成功恢复: {result['restored']}")
        click.echo(f"  跳过:     {result['skipped']}")
        click.echo(f"  失败:     {result['failed']}")


def main():
    cli(obj={})


if __name__ == "__main__":
    main()
