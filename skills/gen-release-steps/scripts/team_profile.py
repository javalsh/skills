#!/usr/bin/env python3
"""
team_profile.py — 团队与基础设施约定的单一配置入口。

为什么需要这个模块：本 skill 的默认值原绑定了猎头团队的具体基础设施（wiki 域名、
Apollo / XXL-JOB 预上线地址、grafana 看板 UID、log4j2.xml 与 META-INF/app.properties
的约定路径、docker-a / docker-b 双活环境名等），现归 AI 项目研发组使用，
团队专属值应按本项目补充。别的团队拿到代码后这些值全都不适用，
但也不该为此去改脚本源码——这类值全部集中在统一配置 ~/.zhaopin/team-config.yaml 的
gen_release_steps 节，改配置即可。

约定：

- 默认值来自统一配置 gen_release_steps 节（经 ~/.zhaopin/team_config.py 读取，
  缺失即报错退出，无硬编码回退；环境变量 ZHAOPIN_TEAM_CONFIG 可覆盖配置路径）。
- 覆盖顺序（前者胜）：``load(explicit)`` 显式传入 > 环境变量 ``GEN_RELEASE_STEPS_PROFILE``
  > ``~/.zhaopin/team-profile.json`` > 统一配置 ``gen_release_steps`` 节。
  用户覆盖文件 MUST NOT 放在 skill 安装目录内：install.sh 幂等清空安装目录，放在里面的
  用户覆盖会在下次安装时被抹掉。
- 本模块 MUST NOT 引入任何环境维度（禁止 ``db.env``、``profiles.qa`` / ``profiles.prod``、
  ``--env`` 之类结构）。数据库与平台三处核对一律锁死 PRE 是红线：给一个能切到生产的
  假出口，比不给出口更坏。
- 用户覆盖文件缺失、JSON 损坏、键名拼错、值类型不符：一律只告警并回落统一配置默认值，
  MUST NOT 中断流程（与全流程的降级三原则一致：仅告警、退出码 0、原因机器可读）。
- 键名以 ``_path`` 结尾的值视为文件系统路径，加载时统一 expanduser。

用法：
    python3 team_profile.py --print                    # 打印当前生效配置
    python3 team_profile.py --print --profile <路径>    # 打印与指定配置合并后的结果

自定义时先把默认配置落成文件再改，键名就不会拼错：
    python3 "$SKILL/scripts/team_profile.py" --print > ~/.zhaopin/team-profile.json
"""

import argparse
import copy
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path.home() / ".zhaopin"))
from team_config import cfg

#: 环境变量名：显式指定团队配置文件路径
ENV_VAR = "GEN_RELEASE_STEPS_PROFILE"

#: 未显式指定时自动发现的配置文件位置（与 credential / apollo_secret 同目录）
USER_PROFILE_PATH = Path.home() / ".zhaopin" / "team-profile.json"

#: 统一配置 gen_release_steps 节中作为本模块默认值的五个配置段
_PROFILE_SECTIONS = ("wiki", "apollo", "xxljob", "repo", "observability")

#: 默认值取自统一配置 gen_release_steps 节（当前为原团队参考值，按本项目补充）。改配置等于改动所有
#: 脚本的默认行为，需同步跑全量测试。
DEFAULTS: Dict[str, Any] = {
    section: cfg(f"gen_release_steps.{section}") for section in _PROFILE_SECTIONS
}


def resolve_profile_path(explicit: Optional[str] = None,
                         discover: bool = True) -> Optional[Path]:
    """按覆盖顺序定位配置文件；都没有则返回 None（用统一配置默认值）。

    discover=False 时跳过环境变量与用户目录的自动发现（测试隔离用），
    但显式传入的 explicit 仍然生效。
    """
    if explicit and str(explicit).strip():
        return Path(str(explicit).strip()).expanduser()
    if not discover:
        return None
    env = os.environ.get(ENV_VAR, "").strip()
    if env:
        return Path(env).expanduser()
    if USER_PROFILE_PATH.is_file():
        return USER_PROFILE_PATH
    return None


def _was_requested(explicit: Optional[str]) -> bool:
    """区分「用户显式要了某个配置文件」与「自动发现」：前者找不到要说清楚。"""
    return bool(explicit and str(explicit).strip()) or bool(
        os.environ.get(ENV_VAR, "").strip())


def _merge(base: Dict[str, Any], override: Dict[str, Any],
           prefix: str, warnings: List[str]) -> Dict[str, Any]:
    """深合并 override 到 base 之上。未知键与类型不符的键只告警并沿用默认值。"""
    out = copy.deepcopy(base)
    for key, value in override.items():
        dotted = f"{prefix}{key}"
        if key not in base:
            warnings.append(f"团队配置里的 {dotted} 不是已知配置项，已忽略"
                            f"（用 team_profile.py --print 可列出全部键名）")
            continue
        expected = base[key]
        if isinstance(expected, dict):
            if not isinstance(value, dict):
                warnings.append(f"团队配置里的 {dotted} 应为 JSON 对象，实际是 "
                                f"{type(value).__name__}，已沿用默认值")
                continue
            out[key] = _merge(expected, value, f"{dotted}.", warnings)
        elif isinstance(expected, list):
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                warnings.append(f"团队配置里的 {dotted} 应为字符串数组，已沿用默认值")
                continue
            cleaned = [v.strip() for v in value if v.strip()]
            if not cleaned:
                warnings.append(f"团队配置里的 {dotted} 不能为空数组，已沿用默认值")
                continue
            out[key] = cleaned
        else:
            if not isinstance(value, str) or not value.strip():
                warnings.append(f"团队配置里的 {dotted} 应为非空字符串，实际是 "
                                f"{type(value).__name__}，已沿用默认值")
                continue
            out[key] = value.strip()
    return out


def _expand_paths(config: Dict[str, Any]) -> Dict[str, Any]:
    """键名以 _path 结尾的值按文件系统路径展开 ~。"""
    for section in config.values():
        if not isinstance(section, dict):
            continue
        for key, value in section.items():
            if key.endswith("_path") and isinstance(value, str):
                section[key] = str(Path(value).expanduser())
    return config


def load(explicit: Optional[str] = None,
         ignore_files: bool = False) -> Tuple[Dict[str, Any], List[str]]:
    """返回 (生效配置, 告警)。任何读取/解析失败都回落默认值，不抛异常。

    ignore_files=True 时不自动发现配置文件，只用统一配置默认值（测试隔离用，
    避免用例结果取决于开发机上是否存在 ~/.zhaopin/team-profile.json）。
    """
    warnings: List[str] = []
    path = resolve_profile_path(explicit, discover=not ignore_files)
    if path is None:
        return _expand_paths(copy.deepcopy(DEFAULTS)), warnings
    if not path.is_file():
        if _was_requested(explicit):
            warnings.append(f"团队配置文件 {path} 不存在，本次全部使用统一配置默认值")
        return _expand_paths(copy.deepcopy(DEFAULTS)), warnings
    try:
        override = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        warnings.append(f"团队配置文件 {path} 解析失败（{exc}），本次全部使用统一配置默认值")
        return _expand_paths(copy.deepcopy(DEFAULTS)), warnings
    if not isinstance(override, dict):
        warnings.append(f"团队配置文件 {path} 顶层不是 JSON 对象，本次全部使用统一配置默认值")
        return _expand_paths(copy.deepcopy(DEFAULTS)), warnings
    merged = _merge(DEFAULTS, override, "", warnings)
    return _expand_paths(merged), warnings


def warn_to_stderr(warnings: List[str]) -> None:
    """把 load() 返回的告警打到 stderr。只告警不中断，退出码不受影响。"""
    for message in warnings:
        print(f"Warning: {message}", file=sys.stderr)


def get(config: Dict[str, Any], *keys: str, default: Any = None) -> Any:
    """按路径取值，缺任何一层都返回 default 而不抛 KeyError。"""
    node: Any = config
    for key in keys:
        if not isinstance(node, dict) or key not in node:
            return default
        node = node[key]
    return node


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="打印本 skill 当前生效的团队配置（统一配置默认值与用户覆盖合并后的结果）")
    parser.add_argument("--print", dest="print_config", action="store_true",
                        help="打印生效配置（当前实现总是打印，此参数用于表达意图）")
    parser.add_argument("--profile", default=None,
                        help=f"团队配置文件路径（缺省依次取 ${ENV_VAR}、{USER_PROFILE_PATH}）")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    config, warnings = load(args.profile)
    for message in warnings:
        print(f"Warning: {message}", file=sys.stderr)
    print(json.dumps(config, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
