import re
from collections import defaultdict

import zhconv

import unicodedata
from spellchecker import SpellChecker

from my_log import log_print

VALID_TAG_PAIRS = {
    '{i}': '{/i}',
    '{b}': '{/b}',
    '{u}': '{/u}',
    '{s}': '{/s}',
    '{size=': '{/size}',
    '{color=': '{/color}',
    '{sc=': '{/sc}',
    '{font=': '{/font}',
    '{cps=': '{/cps}',
    '{a=': '{/a}',
    '{bt=': '{/bt}'
}

UNCLOSED_TAG_PATTERNS = ['{color=', '{size=', '{i}']

BRACKET_PATTERN = r'\[[^\[\]]*\]'  # 匹配中括号及内容
CURLY_BRACKET_PATTERN = r'\{[^{}]*\}'  # 匹配大括号及内容
COMBINED_BRACKET_PATTERN = f'{BRACKET_PATTERN}|{CURLY_BRACKET_PATTERN}'  # 合并匹配
ENGLISH_WORD_PATTERN = r'[a-zA-Z]+'  # 匹配英文单词
spell_checker = SpellChecker()
EXCESS_TEXT_LIST = [
    "翻译", "translate", "目标文本", "源文本",
    "berhubungan", "原文本", "hacerlo", "源文字"
]
BOTH_PATTERN = re.compile(r'\[(.*?)]|\{(.*?)}')
PAREN_PATTERN = re.compile(r'^(.+?)\s*\(\s*\1\s*\)$')
ONLY_SYMBOLS_NUMBERS_PATTERN = re.compile(r'^[\d\W\s]*$')


def extract_front_end_term(text: str, prefix: str = '', suffix: str = '') -> tuple[str, str, str]:
    """
    提取字符串前后固定术语
    :param text: 字符串
    :param prefix: 前缀
    :param suffix: 后缀
    :return: 字符串，前缀，后缀
    """

    def is_valid_pair(pre, suf):
        """检查是否为有效的标签对"""
        for tag_start, expected_end in VALID_TAG_PAIRS.items():
            if pre.startswith(tag_start) and suf == expected_end:
                return True
        return False

    def process_parentheses(s):
        """处理圆括号 () -> （）"""
        if len(s) >= 2 and s.startswith('(') and s.endswith(')'):
            return s[1:-1], '（', '）'
        return None

    def process_asterisk(s):
        """处理星号包裹 *text*"""
        if len(s) >= 2 and s.startswith('*') and s.endswith('*'):
            return s[1:-1], '*', '*'
        return None

    def process_tag_pair(s):
        """处理成对标签"""
        if len(s) < 2:
            return None

        # 查找第一个闭合标签
        first_close = s.find('}')
        if first_close == -1:
            return None

        prefix_part = s[:first_close + 1]

        # 查找最后一个开启标签
        last_open = s.rfind('{')
        if last_open <= first_close:  # 确保闭合标签在开启标签之后
            return None

        suffix_part = s[last_open:]

        if is_valid_pair(prefix_part, suffix_part):
            new_text = s[first_close + 1:last_open]
            return new_text, prefix_part, suffix_part
        return None

    def process_unclosed_tag(s):
        """处理未闭合标签"""
        for tag_start in UNCLOSED_TAG_PATTERNS:
            if s.startswith(tag_start):
                # 获取对应的闭合标签
                expected_end = VALID_TAG_PAIRS.get(tag_start)
                if expected_end and expected_end not in s:
                    first_close = s.find('}')
                    if first_close != -1:
                        prefix_part = s[:first_close + 1]
                        new_text = s[first_close + 1:]
                        return new_text, prefix_part, ''
        return None

    # 处理规则按优先级排序
    processors = [process_parentheses, process_asterisk, process_tag_pair, process_unclosed_tag]

    # 迭代处理直到无法匹配任何规则
    current_line = text
    current_prefix = prefix
    current_suffix = suffix
    while True:
        processed = False
        for processor in processors:
            result = processor(current_line)
            if result:
                new_line, new_prefix, new_suffix = result
                current_prefix += new_prefix
                current_suffix = new_suffix + current_suffix
                current_line = new_line
                processed = True
                break  # 每次只处理一个规则，然后重新开始
        if not processed:
            break  # 没有规则匹配时退出循环

    return current_line, current_prefix, current_suffix


def replace_character_name(text: str, character_dic: dict[str, str]) -> tuple[set[str], str]:
    """
    根据字典替换句子中的角色名称
    :param text: 句子
    :param character_dic: 角色名称字典
    :return: 替换后的角色名称，替换后的句子
    """
    replaced_values = set()
    if character_dic is None or len(character_dic) == 0:
        return replaced_values, text
    sorted_names = sorted(character_dic.keys(), key=lambda x: -len(x))
    pattern = re.compile(r'\b(' + '|'.join(map(re.escape, sorted_names)) + r')\b')

    def repl(match):
        original_word = match.group()
        # 精确匹配字典键（区分大小写）
        matched_key = next(
            (key for key in character_dic if key.lower() == original_word.lower()),
            None
        )
        if matched_key is not None:
            replaced_value = character_dic[matched_key]
            replaced_values.add(replaced_value)
            return replaced_value
        return original_word

    result = pattern.sub(repl, text)
    return replaced_values, result


def eval_str(original: str, translate: str, names: set) -> tuple[bool, str, str]:
    """
    对比前后翻译字符串，判断是否翻译达标
    :param original: 原文
    :param translate: 译文
    :param names: 替换的名字
    :return: 是否符合，信息，处理后的译文
    """
    # 单文本检查
    is_correct, message = eval_single_str(translate, names)
    if not is_correct:
        return is_correct, message, translate
    # 只有一个术语时替换
    repaired_translate = repair_double_str(original, translate)
    # 提前处理换行符
    repaired_translate.replace(r'\ n', r'\n').replace(r'\\n', r'\n')
    # 双文本检查
    is_correct, message = eval_double_str(original, repaired_translate)
    # 文本清理
    cleaned_translate = clean_str(repaired_translate)
    return is_correct, message, cleaned_translate


def eval_single_str(text: str, replaced_names: set[str]) -> tuple[bool, str]:
    """
    判断当前字符串是否正常翻译
    :param text: 字符串
    :param replaced_names: 替换后的名称
    :return: (是否正常, 提示信息)
    """
    # 检查多余文本
    for excess_text in EXCESS_TEXT_LIST:
        if excess_text in text:
            return False, "包含多余文本"
    # 检查角色名称匹配
    if replaced_names and not all(name in text for name in replaced_names):
        return False, "角色名称不匹配"
    # 预处理字符串
    processed_text = delete_term_from_str(text).replace('\\n', '').replace('\ n', '')
    # 检查是否有单独未翻译单词
    if contains_separate_words(processed_text):
        return False, "存在单独未翻译单词"
    return True, "正常"


def delete_term_from_str(text: str) -> str:
    """
    去除字符串中的所有[]和{}及其内容（处理可能的嵌套情况）
    :param text: 原始字符串
    :return: 去除括号后的字符串
    """
    while re.search(COMBINED_BRACKET_PATTERN, text):
        text = re.sub(BRACKET_PATTERN, '', text)
        text = re.sub(CURLY_BRACKET_PATTERN, '', text)
    return text


def contains_separate_words(text: str) -> bool:
    """
    判断字符串中是否包含单独未翻译的英语单词
    :param text: 待检查字符串
    :return: 存在未翻译单词返回True，否则返回False
    """
    words_list = re.findall(ENGLISH_WORD_PATTERN, text)
    return any(word in spell_checker for word in words_list)


def repair_double_str(original: str, translate: str) -> str:
    """
    修复译文中的括号内容，使其与原文保持一致（当原文括号内容唯一时）
    :param original: 原文
    :param translate: 译文
    :return: 修复后的译文
    """
    # 提取原文中唯一的括号内容
    s1_square = get_unique_content(original, '[')
    s1_curly = get_unique_content(original, '{')

    # 替换译文中的括号内容
    if s1_square is not None:
        translate = re.sub(BRACKET_PATTERN, f'{s1_square}', translate)
    if s1_curly is not None:
        translate = re.sub(CURLY_BRACKET_PATTERN, f'{s1_curly}', translate)

    return translate


def get_unique_content(text: str, bracket_type: str) -> str | None:
    """
    提取字符串中某类括号的唯一内容（若所有括号内容相同则返回，否则返回None）
    :param text: 原始字符串
    :param bracket_type: 括号类型，'['或'{'
    :return: 唯一内容或None
    """
    pattern = BRACKET_PATTERN if bracket_type == '[' else CURLY_BRACKET_PATTERN
    matches = re.findall(pattern, text)
    if not matches:
        return None
    first = matches[0]
    return first if all(m == first for m in matches) else None


def is_valid_char(c: str, original: str) -> bool:
    """
    判断单个字符是否为合法字符：
    - 常见中文字符（CJK 基本区：U+4E00 ~ U+9FFF）
    - 中文标点（范围：U+3000 ~ U+303F，或全角标点如 FF00~FFEF 中的标点符号）
    - 英文字母（A-Z, a-z）
    - 英文标点（ASCII 标点符号）
    """
    cp = ord(c)
    # 判断中文字符（CJK 基本区）
    if 0x4E00 <= cp <= 0x9FFF:
        return True
    # 判断中文标点（CJK 符号和标点）
    if 0x3000 <= cp <= 0x303F:
        return True
    # 判断全角标点（FF00~FFEF 中的标点符号）
    if 0xFF00 <= cp <= 0xFFEF:
        if unicodedata.category(c).startswith('P'):
            return True
    # 判断英文字母（A-Z, a-z）
    if 'a' <= c.lower() <= 'z' or c.isdigit():
        return True
    # 判断英文标点（ASCII 标点符号） 通用标点符号（如省略号 …）
    if (0x0020 <= cp <= 0x007E) or (0x2000 <= cp <= 0x206F):
        if unicodedata.category(c).startswith('P'):
            return True
    if c in ['=', ' ', '~', '·', '～', '+', '<', '>', '$']:
        return True
    if c in original:
        return True
    log_print(f'字符{c}不合法,ord:{ord(c)}')
    return False


def check_invalid_char(translate: str, original: str) -> bool:
    """
    判断译文内的字符是否合法，如果字符存在于原文内返回True
    :param translate: 译文
    :param original: 原文
    :return: 是否全部为True
    """
    return all(is_valid_char(c, original) for c in translate)


def eval_double_str(original: str, translate: str) -> tuple[bool, str]:
    """
    判断两个字符串中是否术语对应
    :param original: 原始字符串
    :param translate: 翻译字符串
    :return: (是否对应, 提示信息)
    """
    if '**' in translate and '**' not in original:
        return False, "包含不对应**"
    if not check_invalid_char(translate, original):
        return False, "包含不合法字符"
    if len(translate) > len(original) * 2:
        return False, "译文字符长度异常"
    if original.count('\n') != translate.count('\n'):
        return False, "换行符不匹配"
    # 获取两个字符串的统计结果
    original_b, original_br = count_terms(original)
    translate_b, translate_br = count_terms(translate)
    if not (original_b == translate_b and original_br == translate_br):
        return False, "术语不匹配"
    return True, "正常"


def count_terms(text: str) -> tuple[defaultdict[str, int], defaultdict[str, int]]:
    """
    统计字符串中[]和{}内的内容及其出现次数
    :param text: 原始字符串
    :return: (中括号内容统计, 大括号内容统计)
    """
    # 初始化计数器：key为内容，value为出现次数
    brackets = defaultdict(int)
    braces = defaultdict(int)
    for match in BOTH_PATTERN.finditer(text):
        # match.groups() 返回 (中括号内容, 大括号内容)，未匹配到的为 None
        bracket, brace = match.groups()
        if bracket is not None:
            brackets[bracket] += 1
        elif brace is not None:
            braces[brace] += 1
    return brackets, braces


def clean_str(text: str) -> str:
    """
    清理字符串：处理转义符、替换符号、繁转简、处理空格和重复括号
    :param text: 原始字符串
    :return: 清理后的字符串
    """
    text = (text.
            replace(r'\ n', r'\n').
            replace('\\"', '"').
            replace('%', '%%').
            replace(r'\\n', r'\n')
    )
    # 处理引号、繁转简、空格和重复括号
    text = convert_eng_double_question_mark(text)
    text = process_too_many_space(text)
    text = remove_duplicate_parentheses(text)
    text = zhconv.convert(text, 'zh-cn')
    return text


def convert_eng_double_question_mark(text: str) -> str:
    """
    将英文引号替换为中文引号，并确保成对出现
    :param text: 原始字符串
    :return: 处理后的字符串
    """
    ch_quotes = (chr(8220), chr(8221))  # 中文左右引号
    result = []
    quote_open = False  # 标记引号是否打开
    for char in text:
        if char == '"':
            result.append(ch_quotes[0] if not quote_open else ch_quotes[1])
            quote_open = not quote_open
        else:
            result.append(char)

    # 处理不成对的引号
    if quote_open:
        # 移除最后一个未闭合的引号
        last_quote_idx = ''.join(result).rfind(ch_quotes[0])
        if last_quote_idx != -1:
            result = result[:last_quote_idx] + result[last_quote_idx + 1:]

    return ''.join(result)


def process_too_many_space(text: str) -> str:
    """"
    处理异常空格：当空格分隔的子串平均长度小于3时，去除所有空格
    :param text: 原始字符串
    :return: 处理后的字符串
    """
    substrings = text.split(' ')
    if not substrings:
        return text
    total_length = sum(len(sub) for sub in substrings)
    avg = total_length / len(substrings)
    return text.replace(' ', '') if avg < 3 else text


def remove_duplicate_parentheses(text):
    """
    去除重复括号：当字符串格式为"A(A)"时，去除后面的"(A)"
    :param text: 原始字符串
    :return: 处理后的字符串
    """
    if not text or not text.endswith(')'):
        return text
    match = PAREN_PATTERN.match(text)
    return match.group(1).rstrip() if match else text


def time_float_to_str(time: float) -> str:
    """将时间浮点数转化为时分秒格式"""
    hours = int(time // 3600)
    minutes = int((time % 3600) // 60)
    seconds = int(time % 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def update_translation_dict(original_dict: dict, source_file: str, block_type: str,
                            old_text: str, new_text: str, is_err_translate: bool) -> dict:
    """
    更新或生成指定格式的翻译字典（调整后结构）
    :param original_dict: 要更新的原始字典
    :param source_file: 第一层键名（源文件名）
    :param block_type: 第二层键名（块类型）
    :param old_text: 原始文本
    :param new_text: 翻译文本
    :param is_err_translate: 是否为错误翻译
    :return: 更新后的字典
    """
    # 确保源文件键存在，值为字典（而非列表）
    if source_file not in original_dict:
        original_dict[source_file] = {}  # 第一层值为字典

    # 获取源文件对应的字典
    source_dict = original_dict[source_file]

    # 准备新的翻译条目
    translation_item = {
        "old_text": old_text,
        "new_text": new_text,
        "is_translated": True,  # 固定为True
        "is_err_translated": is_err_translate
    }

    # 检查block_type是否已存在于源文件字典中
    if block_type in source_dict:
        # 处理block_type已存在的情况
        if block_type != "strings":
            # 非strings类型，直接用新翻译项替换整个列表
            source_dict[block_type] = [translation_item]
        else:
            # strings类型，检查是否有相同old_text的条目
            found = False
            for i in range(len(source_dict[block_type])):
                if source_dict[block_type][i]["old_text"] == old_text:
                    # 找到相同old_text，替换条目
                    source_dict[block_type][i] = translation_item
                    found = True
                    break
            if not found:
                # 未找到相同old_text，添加新条目
                source_dict[block_type].append(translation_item)
    else:
        # 不存在则创建新列表并添加条目
        source_dict[block_type] = [translation_item]

    return original_dict


def eval_web_translation(old_text: str, new_text: str, key_to_value: dict[str, str],
                         combined_pattern: re.Pattern) -> tuple[bool, str]:
    """
    比较翻译质量，术语匹配，替换匹配
    :param combined_pattern: 正则表达式字典
    :param old_text: 原文
    :param new_text: 译文
    :param key_to_value: 替换字典
    :return: 元组（翻译是否达标，提示信息）
    """
    old_b, old_br = count_terms(old_text)
    new_b, new_br = count_terms(new_text)
    if not (old_b == new_b and old_br == new_br):
        return False, "术语不匹配"

    if key_to_value and combined_pattern:
        matches = combined_pattern.finditer(old_text)
        matched_keys = set()
        for match in matches:
            # 从匹配中提取关键词（命名分组的键）
            for group_name, value in match.groupdict().items():
                if value is not None:
                    matched_keys.add(group_name)
                    break  # 找到一个匹配的分组就退出

        if matched_keys:
            # 检查译文中是否包含所有对应的替换值
            missing_replacements = []
            for key in matched_keys:
                replacement = key_to_value[key]
                if replacement not in new_text:
                    missing_replacements.append(key)

            if missing_replacements:
                if len(missing_replacements) == 1:
                    return False, f"角色名称 '{missing_replacements[0]}' 替换不完整"
                else:
                    return False, f"多个角色名称替换不完整: {', '.join(missing_replacements)}"

    return True, "正常"


def json_text_match(text: str, keyword: str, regex: bool, sensitive: bool, pattern: re.Pattern) -> bool:
    """
    判断字符串是否匹配
    :param text: 字符串
    :param keyword: 关键词
    :param regex: 是否使用正则
    :param sensitive: 是否大小写敏感
    :param pattern: 正则表达式
    :return: 是否匹配
    """
    if not keyword:
        return True
    if regex:
        return pattern.search(text) is not None
    if sensitive:
        return keyword in text
    return keyword.lower() in text.lower()


def json_replace_text(keyword: str, replace: str, original_text: str, regex: bool, sensitive: bool) -> str:
    """
    处理文本替换
    :param keyword: 关键词
    :param replace: 替换词
    :param original_text: 原始文本
    :param regex: 是否使用正则
    :param sensitive: 是否大小写敏感
    :return: 替换后的字符串
    """
    if regex:
        flags = 0 if sensitive else re.IGNORECASE
        new_text = re.subn(keyword, replace, original_text, flags=flags)
    else:
        if sensitive:
            new_text = original_text.replace(keyword, replace)
        else:
            new_text = ""
            remaining = original_text
            keyword_lower = keyword.lower()
            while remaining:
                index = remaining.lower().find(keyword_lower)
                if index == -1:
                    new_text += remaining
                    break
                new_text += remaining[:index] + replace
                remaining = remaining[index + len(keyword):]
    return new_text

def is_valid_dialogue(s: str) -> bool:
    """判断字符串是不是有效对话"""
    # 清理字符串（移除[]和{}及其内容）
    cleaned: str = re.sub(BOTH_PATTERN, '', s)

    # 排除空内容或只含符号数字的字符串
    if not cleaned.strip():
        return False

    if ONLY_SYMBOLS_NUMBERS_PATTERN.match(cleaned):
        return False

    return True
