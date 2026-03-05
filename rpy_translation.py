import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Dict, Any, List


class TranslationType(Enum):
    """翻译类型"""
    STRINGS = "strings"  # old/new类型的字符串翻译
    DIALOGUE = "dialogue"  # 有角色名的对话类型
    SIMPLE = "simple"  # 无角色名的对话类型
    SKIPPING = "skipping"  # 跳过翻译类型


@dataclass
class TranslationItem:
    """单个翻译项"""
    type: TranslationType
    old_text: str  # 原始文本
    new_text: str  # 翻译文本
    character: Optional[str] = None  # 角色名，对话类型生效
    suffix: str = ""  # 文本的后缀，如with vpunch等
    metadata: Dict[str, Any] = field(default_factory=dict)  # 注释
    is_translated: bool = False
    is_err_translated: bool = False
    voice: Optional[str] = None  # 存储voice行内容

    def to_dict(self):
        """转换为字典，JSON序列化"""
        return {
            "type": self.type.value,
            "old_text": self.old_text,
            "new_text": self.new_text,
            "character": self.character,
            "suffix": self.suffix,
            "metadata": self.metadata,
            "is_translated": self.is_translated,
            "is_err_translated": self.is_err_translated,
            "voice": self.voice,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TranslationItem":
        """从字典创建翻译项，JSON反序列化"""
        return cls(
            type=TranslationType(data["type"]),
            old_text=data["old_text"],
            new_text=data["new_text"],
            character=data.get("character"),
            suffix=data.get("suffix", ""),
            metadata=data.get("metadata", {}),
            is_translated=data.get("is_translated"),
            is_err_translated=data.get("is_err_translated"),
            voice=data.get("voice"),
        )


@dataclass
class TranslationBlock:
    """翻译块，如strings类型包含多个翻译项"""
    language: str  # 目标语言
    block_type: str  # 块类型
    items: List[TranslationItem]  # 翻译项列表
    comments: List[str] = field(default_factory=list)  # 翻译块的注释
    inline_comments: List[str] = field(default_factory=list)  # 块内独立的注释

    def to_dict(self):
        """转换为字典，JSON序列化"""
        return {
            "language": self.language,
            "block_type": self.block_type,
            "items": [item.to_dict() for item in self.items],
            "comments": self.comments,
            "inline_comments": self.inline_comments
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TranslationBlock":
        """从字典创建翻译项，JSON反序列化"""
        return cls(
            language=data["language"],
            block_type=data["block_type"],
            items=[TranslationItem.from_dict(item_data) for item_data in data["items"]],
            comments=data.get("comments", []),
            inline_comments=data.get("inline_comments", [])
        )


class RpyTranslationFile:
    """RPY文件解析器"""

    def __init__(self):
        self.blocks: List[TranslationBlock] = []  # 翻译块列表

    def serialize(self) -> str:
        """将解析后的翻译数据结构转换为RPY格式的字符串"""
        lines = []

        # 处理每个翻译块
        for block_idx, block in enumerate(self.blocks):
            # 添加块前置注释
            for comment in block.comments:
                lines.append(comment)

            # 添加块定义行（如"translate chinese block_name:"）
            lines.append(f"translate {block.language} {block.block_type}:")
            lines.append("")  # 块定义后添加空行

            # 添加块内独立注释
            for inline_comment in block.inline_comments:
                lines.append(f"    {inline_comment}")

            # 处理块内每个翻译项
            for item_idx, item in enumerate(block.items):
                # 翻译项之间添加空行（第一个项前不添加）
                if item_idx > 0:
                    lines.append("")

                # 添加翻译项专属注释
                if "comments" in item.metadata and item.metadata["comments"]:
                    for item_comment in item.metadata["comments"]:
                        lines.append(f"    {item_comment}")

                # 如果有voice属性，先输出voice行
                if item.voice:
                    lines.append(f"    {item.voice}")

                # 根据翻译类型添加对应的内容行
                if item.type == TranslationType.STRINGS:
                    lines.append(f'    old "{item.old_text}"')
                    lines.append(f'    new "{item.new_text}"')
                elif item.type == TranslationType.SKIPPING:
                    lines.append(f'    {item.new_text}')
                elif item.type == TranslationType.SIMPLE:
                    suffix = f' {item.suffix}' if item.suffix.strip() else ""
                    lines.append(f'    "{item.new_text}"{suffix}')
                elif item.type == TranslationType.DIALOGUE:
                    suffix = f' {item.suffix}' if item.suffix.strip() else ""
                    lines.append(f'    {item.character} "{item.new_text}"{suffix}')

            # 块之间添加空行（最后一个块后不添加）
            if block_idx != len(self.blocks) - 1:
                lines.append("")

        # 清理连续空行，保留必要的结构空行
        cleaned_lines = []
        prev_empty = False
        for line in lines:
            stripped_line = line.rstrip()
            current_empty = not stripped_line
            # 只过滤连续的空行
            if not (prev_empty and current_empty):
                cleaned_lines.append(stripped_line)
            prev_empty = current_empty

        # 移除末尾可能的空行
        while cleaned_lines and not cleaned_lines[-1].strip():
            cleaned_lines.pop()

        return "\n".join(cleaned_lines) + "\n\n"

    @classmethod
    def deserialize(cls, content: str) -> 'RpyTranslationFile':
        """将读取的RPY文件的字符串反序列化"""
        file = cls()
        lines = [line.rstrip('\n') for line in content.split('\n')]  # 按行分隔数据
        line_idx = 0

        cur_block: Optional[TranslationBlock] = None  # 当前翻译块
        pending_block_comments: List[str] = []  # 翻译块的前置注释
        cur_item_comments: List[str] = []  # 当前翻译项的注释
        pending_old_text: Optional[str] = None  # strings类型的old文本
        pending_voice: Optional[str] = None  # 暂存voice行内容

        while line_idx < len(lines):
            raw_line = lines[line_idx]
            stripped_line = raw_line.strip()
            line_idx += 1

            # '#'开头，注释项，分前置注释和翻译项注释
            if stripped_line.startswith('#'):
                if cur_block is not None:
                    # 场景1：已有当前翻译块，所有注释都属于块内内容
                    if stripped_line.startswith(('# game', '# TODO')):
                        if cur_block.block_type != 'strings':
                            # 非strings块，遇到特殊注释则终止当前块
                            file.blocks.append(cur_block)
                            cur_block = None
                            pending_block_comments.append(stripped_line)  # 作为新块的前置注释
                        else:
                            # strings块，特殊注释属于当前翻译项的注释
                            cur_item_comments.append(stripped_line)
                    else:
                        # 非特殊注释，直接作为当前翻译项的注释
                        cur_item_comments.append(stripped_line)
                else:
                    # 场景2：无当前翻译块，仅收集特殊注释作为新块的前置注释
                    if stripped_line.startswith(('# game', '# TODO')):
                        pending_block_comments.append(stripped_line)
                continue
            # 'translate '开头，一定是翻译块
            if stripped_line.startswith('translate '):
                if cur_block:
                    file.blocks.append(cur_block)
                parts = stripped_line.split()
                lang = parts[1]
                block_type = parts[2][:-1]
                cur_block = TranslationBlock(
                    language=lang,
                    block_type=block_type,
                    items=[],
                    comments=pending_block_comments.copy(),
                    inline_comments=[]
                )
                # 清空暂存项
                pending_block_comments.clear()
                cur_item_comments.clear()
                pending_old_text = None
                pending_voice = None
                continue

            # 后续处理翻译块内容，需要当前块存在
            if not cur_block:
                continue
            # 块内内容，开头必须有缩进（跳过无缩进的非翻译内容）
            if len(raw_line) - len(raw_line.lstrip()) == 0:
                continue

            # 处理voice行，暂存内容（如"voice xxx"）
            if stripped_line.startswith('voice ') and len(cur_item_comments) > 1:
                pending_voice = stripped_line
                continue

            # 1. 先处理非strings块的内容（避免character为old/new时误触发strings逻辑）
            if cur_block.block_type != 'strings':
                # 获取该行的双引号索引
                quotes_positions = cls._get_double_quotes_positions(stripped_line)
                t_type = TranslationType.SIMPLE
                old_text = ""
                suffix = ""
                character = None
                comments_copy = cur_item_comments.copy()

                # 没有双引号说明是类似于pass的代码块
                if len(quotes_positions) < 2:
                    t_type = TranslationType.SKIPPING
                    new_text = stripped_line
                else:
                    # 双引号多于两个或者该行开头不是双引号，说明是对话类型（含character）
                    if len(quotes_positions) > 2 or not stripped_line.startswith('"'):
                        t_type = TranslationType.DIALOGUE
                        # 确定character的结束位置（第一个双引号前或第三个双引号前）
                        character_end_idx = quotes_positions[0] if len(quotes_positions) == 2 else quotes_positions[2]
                        character = stripped_line[0: character_end_idx].strip()
                    # 提取旧文本（从注释中）
                    start_idx = 0 if len(quotes_positions) == 2 else 2
                    if cur_item_comments:
                        old_line = cur_item_comments[-1]
                        old_quotes_positions = cls._get_double_quotes_positions(old_line)
                        if len(old_quotes_positions) >= 2:
                            old_text = old_line[old_quotes_positions[start_idx] + 1: old_quotes_positions[-1]]
                    # 提取新文本和后缀
                    new_text = stripped_line[quotes_positions[start_idx] + 1: quotes_positions[-1]]
                    suffix = stripped_line[quotes_positions[-1] + 1:].strip()

                # 添加对话类型翻译项
                cur_block.items.append(TranslationItem(
                    type=t_type,
                    old_text=old_text,
                    new_text=new_text,
                    suffix=suffix,
                    character=character,
                    metadata={"comments": comments_copy},
                    is_translated=old_text != new_text,
                    is_err_translated=not cls._term_match(old_text, new_text),
                    voice=pending_voice,
                ))
                cur_item_comments.clear()
                pending_voice = None
                continue

            # 2. 仅strings块才处理old/new关键字（避免与对话的character冲突）
            if cur_block.block_type == 'strings':
                if stripped_line.startswith('old '):
                    # 提取strings类型的old文本（支持引号内包含空格）
                    if '"' in stripped_line:
                        first_quote = stripped_line.find('"')
                        last_quote = stripped_line.rfind('"')
                        pending_old_text = stripped_line[first_quote + 1: last_quote] if first_quote < last_quote else ""
                    else:
                        pending_old_text = ""
                    continue
                if stripped_line.startswith('new '):
                    # 提取strings类型的new文本
                    if '"' in stripped_line:
                        first_quote = stripped_line.find('"')
                        last_quote = stripped_line.rfind('"')
                        new_text = stripped_line[first_quote + 1: last_quote] if first_quote < last_quote else ""
                    else:
                        new_text = ""
                    cur_block.items.append(TranslationItem(
                        type=TranslationType.STRINGS,
                        old_text=pending_old_text,
                        new_text=new_text,
                        metadata={"comments": cur_item_comments.copy()},
                        is_translated=pending_old_text != new_text,
                        is_err_translated=not cls._term_match(pending_old_text, new_text),
                        voice=pending_voice,
                    ))
                    # 重置变量
                    pending_old_text = None
                    cur_item_comments.clear()
                    pending_voice = None
                continue

        # 处理最后一个未添加的块
        if cur_block:
            file.blocks.append(cur_block)

        return file

    def to_json(self, indent: int = 2) -> str:
        """导出为JSON字符串"""
        data = {
            "blocks": [block.to_dict() for block in self.blocks]
        }
        return json.dumps(data, ensure_ascii=False, indent=indent)

    @classmethod
    def from_json(cls, json_content: str) -> "RpyTranslationFile":
        """从JSON字符串导入"""
        data = json.loads(json_content)
        file = cls()
        for block_data in data.get("blocks", []):
            file.blocks.append(TranslationBlock.from_dict(block_data))
        return file

    @staticmethod
    def convert_strings_list_to_rpy_file(
            data_list: List[List[str]], language: str = "chinese", block_type: str = "strings") -> "RpyTranslationFile":
        rpy = RpyTranslationFile()
        translation_block = TranslationBlock(
            language=language,
            block_type=block_type,
            items=[],
            comments=[],
            inline_comments=[]
        )
        for item in data_list:
            old_text, comment = item[0], item[1]
            translation_item = TranslationItem(
                type=TranslationType.STRINGS,
                old_text=old_text,
                new_text=old_text,
                metadata={"comments": [comment]},
                is_translated=False,
                is_err_translated=False,
                voice=None,
            )
            translation_block.items.append(translation_item)
        rpy.blocks.append(translation_block)
        return rpy

    @staticmethod
    def _get_double_quotes_positions(line: str) -> List[int]:
        """获取字符串内未转义的双引号的索引"""
        if not line:
            return []
        positions = [i for i, c in enumerate(line) if c == '"']
        if len(positions) > 2:
            slash_positions = []
            for i in range(len(positions)):
                if positions[i] != 0:
                    if line[positions[i] - 1] == "\\":
                        slash_positions.append(i)
            slash_positions.reverse()
            for i in slash_positions:
                positions.pop(i)
        return positions

    @staticmethod
    def _extract_terms(s: str) -> List[str]:
        """提取字符串中的术语"""
        stack = []
        terms = []
        for i, char in enumerate(s):
            if char in ['{', '[']:
                stack.append((char, i))
            elif char in ['}', ']']:
                if not stack:
                    continue
                last_char, start_index = stack.pop()
                if (last_char == '{' and char == '}') or (last_char == '[' and char == ']'):
                    if not stack:
                        term = s[start_index:i + 1]
                        terms.append(term)
                else:
                    stack.append((last_char, start_index))
        return terms

    @classmethod
    def _term_match(cls, s1: str, s2: str) -> bool:
        """比较两个字符串中术语是否匹配"""
        terms1, terms2 = cls._extract_terms(s1), cls._extract_terms(s2)
        return sorted(terms1) == sorted(terms2)

    def get_translation_stats(self) -> tuple[int, int, int, int]:
        """
        统计翻译项相关指标
        返回包含以下统计结果的元组：
        - 第1个元素：翻译项总数
        - 第2个元素：去重后的翻译项数量
        - 第3个元素：已翻译的翻译项数量 不含错误翻译项
        - 第4个元素：术语翻译错误的翻译项数量
        """
        total_count = 0
        unique_old_texts = set()
        translated_count = 0
        err_translated_count = 0
        for block in self.blocks:
            for item in block.items:
                total_count += 1
                if item.old_text:
                    unique_old_texts.add(item.old_text)
                if (item.is_translated and not item.is_err_translated) or item.type == TranslationType.SKIPPING:
                    translated_count += 1
                if item.is_err_translated:
                    err_translated_count += 1
        return total_count, len(unique_old_texts), translated_count, err_translated_count


if __name__ == "__main__":
    with open('0000.rpy', 'r', encoding='utf-8-sig') as f:
        test_content = f.read()

        # 从RPY解析
        rpy_file = RpyTranslationFile.deserialize(test_content)
        print("原始RPY解析结果:")
        print(rpy_file.serialize())

        # 导出为JSON
        json_data = rpy_file.to_json()
        print("\n导出的JSON数据:")
        print(json_data)
