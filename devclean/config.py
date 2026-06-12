import os
from pathlib import Path
from typing import Optional

import yaml


DEFAULT_CONFIG_FILENAME = "config.yaml"


def find_default_config() -> Optional[str]:
    candidates = [
        Path.cwd() / DEFAULT_CONFIG_FILENAME,
        Path.home() / ".devclean" / DEFAULT_CONFIG_FILENAME,
        Path(__file__).parent.parent / DEFAULT_CONFIG_FILENAME,
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    return None


def load_config(config_path: Optional[str] = None) -> dict:
    if config_path:
        path = config_path
    else:
        path = find_default_config()

    if not path or not os.path.exists(path):
        return get_default_config()

    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def get_default_config() -> dict:
    return {
        "global_keep": {
            "min_age_days": 7,
            "min_size_kb": 0,
        },
        "dangerous_paths": [
            "C:\\Windows",
            "C:\\Program Files",
            "C:\\Program Files (x86)",
            "/etc",
            "/usr",
            "/var",
            "/bin",
            "/sbin",
            "/System",
            "/Library",
        ],
        "build_caches": [
            {
                "name": "node_modules",
                "patterns": ["**/node_modules"],
                "description": "Node.js 依赖包",
            },
            {
                "name": "python_cache",
                "patterns": [
                    "**/__pycache__",
                    "**/*.pyc",
                    "**/*.pyo",
                    "**/.pytest_cache",
                    "**/.mypy_cache",
                    "**/.ruff_cache",
                ],
                "description": "Python 字节码缓存",
            },
            {
                "name": "java_build",
                "patterns": ["**/target", "**/build", "**/.gradle"],
                "description": "Java/Kotlin 构建输出",
            },
            {
                "name": "frontend_build",
                "patterns": [
                    "**/dist",
                    "**/.next",
                    "**/.nuxt",
                    "**/.cache",
                    "**/.parcel-cache",
                ],
                "description": "前端构建输出",
            },
        ],
        "log_files": [
            {
                "name": "app_logs",
                "patterns": ["**/*.log", "**/logs/**", "**/log/**"],
                "description": "应用日志文件",
            },
            {
                "name": "npm_logs",
                "patterns": [
                    "**/npm-debug.log*",
                    "**/yarn-debug.log*",
                    "**/yarn-error.log*",
                ],
                "description": "包管理器日志",
            },
            {
                "name": "system_temp",
                "patterns": ["**/*.tmp", "**/*.temp"],
                "description": "临时文件",
            },
            {
                "name": "editor_backup",
                "patterns": [
                    "**/*~",
                    "**/*.swp",
                    "**/*.swo",
                    "**/.DS_Store",
                    "**/Thumbs.db",
                ],
                "description": "编辑器/系统临时文件",
            },
        ],
    }
