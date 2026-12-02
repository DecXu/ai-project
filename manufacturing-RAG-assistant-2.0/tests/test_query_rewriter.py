"""Query Rewrite 服务测试（使用假 chat_fn，不访问网络）。"""

from app.services.query_rewriter import QueryRewriter

QUESTION = "机器老报警咋整"


def make_rewriter(chat_fn=None, fail_open=True):
    return QueryRewriter(
        api_key="test",
        base_url="http://localhost",
        model="qwen3.8-flash",
        fail_open=fail_open,
        chat_fn=chat_fn,
    )


def test_rewrite_parses_json_and_keywords():
    def fake_chat(prompt, model_id):
        assert "机器老报警咋整" in prompt
        return (
            '{"original_query": "机器老报警咋整", '
            '"rewritten_query": "数控加工中心主轴报警处理步骤", '
            '"keywords": ["主轴报警", "VMC-01", "故障代码"]}'
        )

    result = make_rewriter(fake_chat).rewrite(QUESTION)

    assert result.applied is True
    assert result.original_query == QUESTION
    assert result.rewritten_query == "数控加工中心主轴报警处理步骤"
    assert result.keywords == ["主轴报警", "VMC-01", "故障代码"]
    assert result.used_model == "qwen3.8-flash"


def test_rewrite_extracts_json_from_extra_text():
    def fake_chat(prompt, model_id):
        return '好的，结果如下：\n```json\n{"rewritten_query": "压缩机排气温度高","keywords":["排气温度"]}\n```'

    result = make_rewriter(fake_chat).rewrite(QUESTION)

    assert result.rewritten_query == "压缩机排气温度高"
    assert result.keywords == ["排气温度"]


def test_rewrite_fail_open_returns_original_on_error():
    def broken_chat(prompt, model_id):
        raise RuntimeError("network down")

    result = make_rewriter(broken_chat, fail_open=True).rewrite(QUESTION)

    assert result.applied is False
    assert result.rewritten_query == QUESTION
    assert result.keywords == []
    assert "network down" in result.error


def test_rewrite_empty_question_not_applied():
    result = make_rewriter().rewrite("   ")

    assert result.applied is False
    assert result.rewritten_query == ""
