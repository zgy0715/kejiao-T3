"""Suggest an order for existing evidence. Labels are reading cues, never votes."""

import re


_CUES = {
    "定义": (
        r"定义为|是指|称为|意思是|是一[种个类]|形成的(?:存储)?结构|"
        r"由[^。\n]{1,40}(?:组成|构成)|[：:]\s*或是[^\n]+\s+或|"
        r"形成[^。！？\n]{1,50}(?:或者叫|也叫|称为)|"
        r"^[\w ]{1,60}[(（][A-Za-z][A-Za-z -]{1,60}[)）]\s*[：:]\s*\S"
    ),
    "过程": r"逐个|逐一|依次|每次|重复|直到|步骤|基本思想",
    "条件": r"前提|条件|若|如果|只有|必须|才能|只(?:能|适)用于|只能对|不超过",
    "性质": r"优点|缺点|性质|特点|效率|代价|复杂度",
    "示例": r"例如|比如|举例|示例|例题",
    "实现": (
        r"(?i)\b(?:select\s[^;]{1,512}?\sfrom\b|insert\s+into\b|delete\s+from\b|create\s+table\b|"
        r"update\s+\w+\s+set\b|typedef\b|return\s[^;]{1,256};)|\)\s*\{"
    ),
    "名称": r"别名|又称|也称|也叫|又叫|或者叫|简称|命名",
}


def recommend_reading(card: dict, blocks: dict) -> list[dict]:
    """Group by the first matching role, retaining published order for ties."""
    result = []
    for key in dict.fromkeys(card["blocks"]):
        block = blocks.get(key)
        if (not block or block["block_id"] != key or block["status"] != "verified"
                or block["course_id"] != card["course_id"] or block["concept_id"] != card["concept_id"]):
            raise ValueError("reading requires a verified block for this card")
        text = block["text"]
        roles = [role for role, pattern in _CUES.items() if re.search(pattern, text)]
        if "实现" in roles:
            # A code string or comment can itself contain a definition cue.
            roles = [role for role in roles if role in {"示例", "实现"}]
        result.append({"block_id": key, "roles": roles or ["其他"]})
    order = [*_CUES, "其他"]
    return sorted(result, key=lambda item: order.index(item["roles"][0]))
