def estimate_tokens(text) -> int:
    """粗略估算文本长度，不代表真实模型 Token 数量。"""
    return len(text)


if __name__ == "__main__":
    text = input("请输入文本：")
    print("字符数：", estimate_tokens(text))