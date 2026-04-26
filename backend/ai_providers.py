from __future__ import annotations
import base64
import os
from pathlib import Path
from typing import Optional
from openai import OpenAI

FORMAT_INSTRUCTIONS = """
请使用清晰、适合网页展示的 Markdown 格式回答。
数学公式：行内公式用 $...$，独立公式用 $$...$$，最终答案尽量用 $$\\boxed{...}$$。
""".strip()

MULTI_QUESTION_INSTRUCTIONS = """
多题处理规则：
1. 如果截图中包含多道题，请先按题号识别并分题解答，保持原题号顺序，不要漏题。
2. 每道题都要给出明确结论。选择题必须写出选项字母；填空题、判断题、计算题要写出最终结果。
3. 全部题目讲解完成后，必须追加一段“## 答案汇总”。
4. “答案汇总”只放最终答案，方便复制；例如：1. C、2. D、3. A。多道选择题只汇总选项字母即可。
5. 如果只有一道题，也在本题末尾给出“答案：...”。
""".strip()

DEFAULT_USER_PROMPT = "请识别图片中的题目，并给出详细讲解和答案。如果截图里有多道题，请逐题解答，并在最后用“答案汇总”单独列出所有最终答案。"

DEFAULT_SYSTEM_PROMPT = "你是一个学习辅导助手。请基于图片内容识别、整理和讲解。\\n\\n" + FORMAT_INSTRUCTIONS + "\\n\\n" + MULTI_QUESTION_INSTRUCTIONS
DEFAULT_PROVIDER = "deepseek_text"

MODEL_API_CONFIGS = {
    "qwen_vl": {
        "label": "通义千问 Qwen-VL",
        "description": "直接识图",
        "fields": [
            {"name": "DASHSCOPE_API_KEY", "label": "DashScope API Key", "secret": True},
            {"name": "DASHSCOPE_BASE_URL", "label": "DashScope Base URL"},
            {"name": "QWEN_VL_MODEL", "label": "Qwen-VL 模型"},
            {"name": "QWEN_OCR_MODEL", "label": "Qwen OCR 模型"},
        ],
    },
    "deepseek_text": {
        "label": "DeepSeek 默认",
        "description": "OCR 后解题",
        "fields": [
            {"name": "DEEPSEEK_API_KEY", "label": "DeepSeek API Key", "secret": True},
            {"name": "DEEPSEEK_BASE_URL", "label": "DeepSeek Base URL"},
            {"name": "DEEPSEEK_MODEL", "label": "DeepSeek 模型"},
            {"name": "DASHSCOPE_API_KEY", "label": "OCR DashScope API Key", "secret": True},
            {"name": "DASHSCOPE_BASE_URL", "label": "OCR DashScope Base URL"},
            {"name": "QWEN_OCR_MODEL", "label": "OCR 模型"},
        ],
    },
    "deepseek_v4_pro": {
        "label": "DeepSeek V4 Pro",
        "description": "OCR 后高质量推理",
        "fields": [
            {"name": "DEEPSEEK_API_KEY", "label": "DeepSeek API Key", "secret": True},
            {"name": "DEEPSEEK_BASE_URL", "label": "DeepSeek Base URL"},
            {"name": "DEEPSEEK_V4_PRO_MODEL", "label": "DeepSeek V4 Pro 模型"},
            {"name": "DASHSCOPE_API_KEY", "label": "OCR DashScope API Key", "secret": True},
            {"name": "DASHSCOPE_BASE_URL", "label": "OCR DashScope Base URL"},
            {"name": "QWEN_OCR_MODEL", "label": "OCR 模型"},
        ],
    },
    "deepseek_v4_flash": {
        "label": "DeepSeek V4 Flash",
        "description": "OCR 后快速推理",
        "fields": [
            {"name": "DEEPSEEK_API_KEY", "label": "DeepSeek API Key", "secret": True},
            {"name": "DEEPSEEK_BASE_URL", "label": "DeepSeek Base URL"},
            {"name": "DEEPSEEK_V4_FLASH_MODEL", "label": "DeepSeek V4 Flash 模型"},
            {"name": "DASHSCOPE_API_KEY", "label": "OCR DashScope API Key", "secret": True},
            {"name": "DASHSCOPE_BASE_URL", "label": "OCR DashScope Base URL"},
            {"name": "QWEN_OCR_MODEL", "label": "OCR 模型"},
        ],
    },
    "deepseek_reasoner": {
        "label": "DeepSeek Reasoner",
        "description": "OCR 后推理模型",
        "fields": [
            {"name": "DEEPSEEK_API_KEY", "label": "DeepSeek API Key", "secret": True},
            {"name": "DEEPSEEK_BASE_URL", "label": "DeepSeek Base URL"},
            {"name": "DEEPSEEK_REASONER_MODEL", "label": "DeepSeek Reasoner 模型"},
            {"name": "DASHSCOPE_API_KEY", "label": "OCR DashScope API Key", "secret": True},
            {"name": "DASHSCOPE_BASE_URL", "label": "OCR DashScope Base URL"},
            {"name": "QWEN_OCR_MODEL", "label": "OCR 模型"},
        ],
    },
    "deepseek_chat": {
        "label": "DeepSeek Chat",
        "description": "OCR 后普通对话",
        "fields": [
            {"name": "DEEPSEEK_API_KEY", "label": "DeepSeek API Key", "secret": True},
            {"name": "DEEPSEEK_BASE_URL", "label": "DeepSeek Base URL"},
            {"name": "DEEPSEEK_CHAT_MODEL", "label": "DeepSeek Chat 模型"},
            {"name": "DASHSCOPE_API_KEY", "label": "OCR DashScope API Key", "secret": True},
            {"name": "DASHSCOPE_BASE_URL", "label": "OCR DashScope Base URL"},
            {"name": "QWEN_OCR_MODEL", "label": "OCR 模型"},
        ],
    },
    "doubao_vision": {
        "label": "豆包视觉",
        "description": "直接识图",
        "fields": [
            {"name": "ARK_API_KEY", "label": "火山方舟 API Key", "secret": True},
            {"name": "ARK_BASE_URL", "label": "火山方舟 Base URL"},
            {"name": "DOUBAO_VISION_MODEL", "label": "豆包视觉模型 / Endpoint ID"},
        ],
    },
    "doubao_text": {
        "label": "豆包文本",
        "description": "OCR 后解题",
        "fields": [
            {"name": "ARK_API_KEY", "label": "火山方舟 API Key", "secret": True},
            {"name": "ARK_BASE_URL", "label": "火山方舟 Base URL"},
            {"name": "DOUBAO_TEXT_MODEL", "label": "豆包文本模型 / Endpoint ID"},
            {"name": "DASHSCOPE_API_KEY", "label": "OCR DashScope API Key", "secret": True},
            {"name": "DASHSCOPE_BASE_URL", "label": "OCR DashScope Base URL"},
            {"name": "QWEN_OCR_MODEL", "label": "OCR 模型"},
        ],
    },
    "doubao_seed_2_code": {
        "label": "豆包 Code",
        "description": "OCR 后代码/理工题",
        "fields": [
            {"name": "ARK_API_KEY", "label": "火山方舟 API Key", "secret": True},
            {"name": "ARK_BASE_URL", "label": "火山方舟 Base URL"},
            {"name": "DOUBAO_CODE_MODEL", "label": "豆包 Code 模型 / Endpoint ID"},
            {"name": "DASHSCOPE_API_KEY", "label": "OCR DashScope API Key", "secret": True},
            {"name": "DASHSCOPE_BASE_URL", "label": "OCR DashScope Base URL"},
            {"name": "QWEN_OCR_MODEL", "label": "OCR 模型"},
        ],
    },
    "custom_vision": {
        "label": "自定义视觉模型",
        "description": "OpenAI 兼容视觉接口",
        "fields": [
            {"name": "CUSTOM_API_KEY", "label": "Custom API Key", "secret": True},
            {"name": "CUSTOM_BASE_URL", "label": "Custom Base URL"},
            {"name": "CUSTOM_VISION_MODEL", "label": "Custom 视觉模型"},
        ],
    },
}

PROVIDER_ORDER = list(MODEL_API_CONFIGS.keys())
ALLOWED_PROVIDERS = set(PROVIDER_ORDER)
PROVIDER_OPTIONS = [
    {
        "id": provider,
        "label": config["label"],
        "description": config.get("description", ""),
    }
    for provider, config in MODEL_API_CONFIGS.items()
]

def _env(name: str, default: Optional[str] = None) -> str:
    value = os.getenv(name, default)
    if value is None or value == "":
        raise RuntimeError(f"缺少环境变量: {name}")
    return value

def with_format_instructions(prompt: str) -> str:
    prompt = (prompt or "").strip() or DEFAULT_USER_PROMPT
    return f"{prompt}\\n\\n{FORMAT_INSTRUCTIONS}\\n\\n{MULTI_QUESTION_INSTRUCTIONS}"

def image_to_data_url(image_path: str | Path) -> str:
    path = Path(image_path)
    data = base64.b64encode(path.read_bytes()).decode("utf-8")
    suffix = path.suffix.lower()
    mime = "image/jpeg" if suffix in {".jpg", ".jpeg"} else ("image/webp" if suffix == ".webp" else "image/png")
    return f"data:{mime};base64,{data}"

def _chat_text(client: OpenAI, model: str, prompt: str, system: str = DEFAULT_SYSTEM_PROMPT) -> str:
    kwargs = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
    if model not in {"deepseek-reasoner", "deepseek-v4-pro"}:
        kwargs["temperature"] = 0.2
    resp = client.chat.completions.create(**kwargs)
    return (resp.choices[0].message.content or "").strip() or "模型未返回内容。"

def _chat_vision(client: OpenAI, model: str, image_path: str | Path, prompt: str, system: str = DEFAULT_SYSTEM_PROMPT) -> str:
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": image_to_data_url(image_path)}}]},
        ],
        temperature=0.2,
    )
    return resp.choices[0].message.content or "模型未返回内容。"

def solve_image(image_path: str | Path, prompt: str, provider: str) -> str:
    provider = (provider or "qwen_vl").strip().lower()
    prompt = with_format_instructions(prompt)
    if provider == "qwen_vl":
        return qwen_vl_answer(image_path, prompt)
    if provider == "deepseek_text":
        return deepseek_answer_from_text(qwen_ocr_extract(image_path), prompt, os.getenv("DEEPSEEK_MODEL", "deepseek-chat"))
    if provider == "deepseek_v4_pro":
        return deepseek_answer_from_text(qwen_ocr_extract(image_path), prompt, os.getenv("DEEPSEEK_V4_PRO_MODEL", "deepseek-v4-pro"))
    if provider == "deepseek_v4_flash":
        return deepseek_answer_from_text(qwen_ocr_extract(image_path), prompt, os.getenv("DEEPSEEK_V4_FLASH_MODEL", "deepseek-v4-flash"))
    if provider == "deepseek_reasoner":
        return deepseek_answer_from_text(qwen_ocr_extract(image_path), prompt, os.getenv("DEEPSEEK_REASONER_MODEL", "deepseek-reasoner"))
    if provider == "deepseek_chat":
        return deepseek_answer_from_text(qwen_ocr_extract(image_path), prompt, os.getenv("DEEPSEEK_CHAT_MODEL", "deepseek-chat"))
    if provider == "doubao_vision":
        return doubao_vision_answer(image_path, prompt)
    if provider == "doubao_text":
        return doubao_answer_from_text(qwen_ocr_extract(image_path), prompt, _env("DOUBAO_TEXT_MODEL", os.getenv("ARK_TEXT_MODEL", "")))
    if provider == "doubao_seed_2_code":
        return doubao_answer_from_text(qwen_ocr_extract(image_path), prompt, _env("DOUBAO_CODE_MODEL", os.getenv("ARK_CODE_MODEL", "")))
    if provider == "custom_vision":
        return custom_vision_answer(image_path, prompt)
    raise RuntimeError(f"不支持的 provider: {provider}")

def qwen_vl_answer(image_path: str | Path, prompt: str) -> str:
    client = OpenAI(api_key=_env("DASHSCOPE_API_KEY"), base_url=os.getenv("DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"))
    return _chat_vision(client, os.getenv("QWEN_VL_MODEL", "qwen3-vl-plus"), image_path, prompt)

def qwen_ocr_extract(image_path: str | Path) -> str:
    client = OpenAI(api_key=_env("DASHSCOPE_API_KEY"), base_url=os.getenv("DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"))
    resp = client.chat.completions.create(
        model=os.getenv("QWEN_OCR_MODEL", "qwen-vl-ocr"),
        messages=[{"role": "user", "content": [{"type": "text", "text": "请准确提取图片中的全部文字、公式、题干和选项。若图片里有多道题，请保留题号、题干、选项和题目之间的分隔。公式尽量转成 LaTeX。只输出提取结果，不要解题。"}, {"type": "image_url", "image_url": {"url": image_to_data_url(image_path)}}]}],
        temperature=0.0,
    )
    text = resp.choices[0].message.content or ""
    if not text.strip():
        raise RuntimeError("OCR 未提取到内容。请换直接识图模型或重新截图。")
    return text

def deepseek_client() -> OpenAI:
    return OpenAI(api_key=_env("DEEPSEEK_API_KEY"), base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"))

def deepseek_answer_from_text(extracted_text: str, prompt: str, model: str) -> str:
    return _chat_text(deepseek_client(), model, f"用户要求：{prompt}\\n\\n截图 OCR 内容：\\n{extracted_text}\\n\\n请根据这些内容解题。\\n\\n{FORMAT_INSTRUCTIONS}")

def ark_client() -> OpenAI:
    return OpenAI(api_key=_env("ARK_API_KEY"), base_url=os.getenv("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3"))

def doubao_vision_answer(image_path: str | Path, prompt: str) -> str:
    return _chat_vision(ark_client(), _env("DOUBAO_VISION_MODEL", os.getenv("ARK_VISION_MODEL", "")), image_path, prompt)

def doubao_answer_from_text(extracted_text: str, prompt: str, model: str) -> str:
    return _chat_text(ark_client(), model, f"用户要求：{prompt}\\n\\n截图 OCR 内容：\\n{extracted_text}\\n\\n请根据这些内容解题。\\n\\n{FORMAT_INSTRUCTIONS}")

def custom_vision_answer(image_path: str | Path, prompt: str) -> str:
    return _chat_vision(OpenAI(api_key=_env("CUSTOM_API_KEY"), base_url=_env("CUSTOM_BASE_URL")), _env("CUSTOM_VISION_MODEL"), image_path, prompt)

def make_redacted(full_text: str, max_chars: int = 260) -> str:
    text = (full_text or "").strip().replace("\\r", " ")
    if not text:
        return "已完成，但结果为空。"
    return f"已完成。摘要：{text[:max_chars]}{'……' if len(text) > max_chars else ''}\\n\\n完整内容仅在主设备可见。"
