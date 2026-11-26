"""多模型聊天程序入口：命令行交互 + 会话命令。运行方式：python -m app.main"""

from __future__ import annotations

import logging

from .config import AppConfig, ConfigError, load_config, setup_logging
from .llm_client import LLMClient, LLMError
from .session import SessionManager

logger = logging.getLogger("main")

HELP_TEXT = """可用命令：
  /help            显示帮助
  /models          查看已配置的模型
  /model <别名>     切换当前会话使用的模型
  /user <名字>      切换用户（各自独立的多轮上下文）
  /clear           清空当前会话历史
  /history         查看当前会话的消息条数
  /usage           查看各模型 token 用量
  /exit            退出
"""


def _print_models(manager: SessionManager, config: AppConfig) -> None:
    print("已配置的模型：")
    for alias, model in config.models.items():
        mark = "*" if alias == manager.current.model_alias else " "
        print(f" {mark} {alias:<12} {model.model:<24} temperature={model.temperature}")


def _print_usage(manager: SessionManager) -> None:
    print("token 用量：")
    for alias, data in manager.usage_report().items():
        label = "合计" if alias == "__total__" else alias
        print(
            f"  {label:<12} 请求 {data['requests']:>3} 次 | "
            f"prompt {data['prompt_tokens']} + completion {data['completion_tokens']} "
            f"= {data['total_tokens']} tokens"
        )
    print(f"当前会话累计：{manager.current.usage}")


def handle_command(line: str, manager: SessionManager, config: AppConfig) -> bool:
    """返回 False 表示退出程序。"""
    command, _, argument = line.partition(" ")
    command, argument = command.strip().lower(), argument.strip()
    session = manager.current

    if command in {"/exit", "/quit"}:
        return False
    if command == "/help":
        print(HELP_TEXT)
    elif command == "/models":
        _print_models(manager, config)
    elif command == "/model":
        if not argument:
            print("用法：/model <别名>，可用别名见 /models")
        else:
            try:
                alias = session.switch_model(argument)
            except ConfigError as exc:
                print(f"切换失败：{exc}")
            else:
                print(f"已切换到模型：{alias}")
    elif command == "/user":
        if not argument:
            print("用法：/user <名字>")
        else:
            print(f"已切换到用户：{manager.switch_user(argument).user}")
    elif command == "/clear":
        manager.clear()
        print("已清空当前会话历史。")
    elif command == "/history":
        rounds = (len(session.messages) - 1) // 2
        print(f"当前会话共 {rounds} 轮问答（不含 system 提示）。")
    elif command == "/usage":
        _print_usage(manager)
    else:
        print(f"未知命令：{command}，输入 /help 查看可用命令。")
    return True


def main() -> int:
    try:
        config = load_config()
    except ConfigError as exc:
        print(f"配置错误：{exc}")
        return 1
    setup_logging(config)
    logger.info("程序启动，默认模型=%s", config.default_model)

    client = LLMClient(config.api_key, config.base_url)
    manager = SessionManager(client, config)

    print("多模型聊天已启动，输入 /help 查看命令，/exit 退出。")
    while True:
        session = manager.current
        try:
            line = input(f"[{session.user} | {session.model_alias}] 你：").strip()
        except (EOFError, KeyboardInterrupt):
            # Ctrl+D / Ctrl+C 都当正常退出，不抛堆栈
            print("\n已退出。")
            break
        if not line:
            continue
        try:
            if line.startswith("/"):
                if not handle_command(line, manager, config):
                    print("已退出。")
                    break
                continue
            result = session.ask(line)
        except LLMError as exc:
            print(f"错误：{exc}")
            continue
        except ValueError as exc:
            print(f"提示：{exc}")
            continue
        except Exception as exc:  # 兜底，避免一次意外输入就崩掉整个会话
            logger.exception("未预期错误")
            print(f"未预期错误：{exc}")
            continue

        print(f"[{result.model_alias}] 助手：{result.reply}")
        print(
            f"  本轮 {result.usage.total_tokens} tokens，会话累计 {session.usage.total_tokens} tokens"
        )

    logger.info("程序结束，合计用量=%s", client.total_usage())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
