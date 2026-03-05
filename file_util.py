import json
import os
import re
import shutil
from pathlib import Path
from typing import List, Tuple, Optional

import str_util
from my_log import log_print
from rpy_translation import RpyTranslationFile, TranslationBlock, TranslationItem, TranslationType


def get_file_list(directory, recursion=False, prefix='', suffix='', exc_list=None, exc_prefix='', exc_suffix=''):
    """
    获取指定目录下 指定前缀后缀的文件路径
    :param exc_prefix: 排除文件名前缀
    :param exc_suffix: 排除文件名后缀
    :param exc_list: 排除文件名列表
    :param directory: 目录
    :param recursion: 是否递归文件夹
    :param prefix: 前缀
    :param suffix: 后缀
    :return: 文件路径列表
    """
    if exc_list is None:
        exc_list = []
    file_lists = []
    directory = directory + os.sep if not directory.endswith(os.sep) else directory
    for file_name in os.listdir(directory):
        file_full_path = directory + file_name
        if not os.path.isfile(file_full_path):
            if recursion:
                file_lists.extend(
                    get_file_list(file_full_path, recursion, prefix, suffix, exc_list, exc_prefix, exc_suffix))
            else:
                continue
        if file_name.endswith(suffix) and file_name.startswith(prefix):
            if file_name not in exc_list:
                if exc_prefix != '' and file_name.startswith(exc_prefix):
                    continue
                if exc_suffix != '' and file_name.endswith(exc_suffix):
                    continue
                file_lists.append(file_full_path)
    file_lists.sort()
    return file_lists


def get_file_and_dir_list(directory: str, suffix: str = '.rpy') -> tuple[list[str], list[str]]:
    """
    获取指定目录下文件夹列表和文件列表
    :param directory: 指定目录
    :param suffix: 文件的后缀
    :return: 两个列表，文件夹列表，文件列表
    """
    dir_list, file_list = [], []
    dir_path = Path(directory)
    for entry in dir_path.iterdir():
        entry_name = entry.name
        if entry.is_file() and entry_name.endswith(suffix):
            file_list.append(entry_name)
        elif entry.is_dir():
            dir_list.append(entry_name)
    return sorted(dir_list), sorted(file_list)


def read_general_rpy_file(path: str) -> dict[str, str]:
    """
    读取通用rpy文件，返回相应的字典
    :param path: 文件路径
    :return: 翻译字典
    """
    trans_dict = {}
    rpy_path = Path(path)
    rpy = RpyTranslationFile.deserialize(rpy_path.read_text(encoding='utf-8-sig'))
    for block in rpy.blocks:
        for item in block.items:
            trans_dict[item.old_text] = item.new_text
    return trans_dict


# todo 根据提取出的[]变量提取默认值，default xxx = xxx
def extract_character_name_from_original_rpy_files(game_tl_path: str) -> dict[str, dict[str, str]]:
    """
    读取game目录下（除tl目录）所有rpy文件，返回角色名称列表
    :param game_tl_path: 翻译路径
    :return: 角色名称集合
    """
    patterns = [
        # re.compile(r"(?:Character|DynamicCharacter)\s*\(\s*(?:_\s*\(\s*)?['\"](.*?)['\"]", re.IGNORECASE),
        re.compile(r'(?:Character|DynamicCharacter)\s*\(\s*(?:_\s*\(\s*)?"([^"]*)"', re.IGNORECASE),
        re.compile(r"(?:Character|DynamicCharacter)\s*\(\s*(?:_\s*\(\s*)?'([^']*)'", re.IGNORECASE),
        re.compile(r'^\s*["\']([^"\']+?)["\']\s+["\']', re.IGNORECASE)
        # re.compile(r"\bdefine\s+[\w.]+\s*=\s*\"((?:[^\"\\]|\\.)*)\"(?![\"'])", re.IGNORECASE)
    ]
    game_path = Path(game_tl_path).parents[1]
    all_rpy_files = game_path.rglob("*.rpy")
    valid_rpy_files = [file for file in all_rpy_files if "tl" not in file.relative_to(game_path).parts]
    valid_rpy_files = [file for file in valid_rpy_files if file.name not in ["gui.rpy", "options.rpy", "screens.rpy"]]
    character_dict = {}
    for rpy_file in valid_rpy_files:
        prev_count = len(character_dict)
        content = rpy_file.read_text(encoding='utf-8-sig', errors='ignore')
        lines = content.splitlines()
        for line_num, line in enumerate(lines, start=1):
            for pattern in patterns:
                matches = pattern.findall(line)
                for match in matches:
                    extract_str = match.strip()
                    if extract_str and extract_str not in character_dict:
                        relative_path = rpy_file.relative_to(game_path.parents[0])
                        location = f'# {"/".join(relative_path.parts)}:{line_num}'
                        character_dict[extract_str] = {"translation": extract_str, "comment": location}
        new_count = len(character_dict) - prev_count
        if new_count > 0:
            log_print(f"文件{rpy_file.relative_to(game_path)}中提取到{new_count}个角色名称")
    return character_dict


def read_character_name_from_translate_rpy_file(game_tl_path: str) -> dict[str, dict[str, str]]:
    """
    读取翻译路径下CharacterName.rpy文件夹，返回对应的数据
    :param game_tl_path: 翻译路径
    :return: 列表(元组(原文，译文，首个注释))
    """
    rpy_path = Path(game_tl_path) / "CharacterName.rpy"
    character_data = {}
    if rpy_path.exists():
        rpy = RpyTranslationFile.deserialize(rpy_path.read_text(encoding='utf-8-sig'))
        for block in rpy.blocks:
            if block.block_type != 'strings':
                continue
            for item in block.items:
                comments = item.metadata.get('comments', [])
                character_data[item.old_text] = {
                    "translation": item.new_text,
                    "comment": comments[0] if comments else None
                }
    return character_data


def read_character_name_rpy(game_tl_path):
    """
    读取翻译路径下CharacterName.rpy文件，根据标识返回两个字典
    :param game_tl_path: 翻译路径
    :return: 第一段不启用翻译的字典，第二段启用翻译的字典
    """
    rpy_path = Path(game_tl_path) / "CharacterName.rpy"
    enabled_dict, disabled_dict = {}, {}
    if rpy_path.exists():
        rpy = RpyTranslationFile.deserialize(rpy_path.read_text(encoding='utf-8-sig'))
        for block in rpy.blocks:
            for item in block.items:
                comments = item.metadata.get('comments')
                if comments and comments[0].endswith('TRUE'):
                    enabled_dict[item.old_text] = item.new_text
                else:
                    disabled_dict[item.old_text] = item.new_text
    return enabled_dict, disabled_dict


def get_character_view_data(game_tl_path: str) -> List[Tuple[str, str, bool, str]]:
    """
    根据翻译路径获取CharacterName.rpy中和game目录中rpy文件内的数据
    :param game_tl_path: 翻译路径
    :return: List[Tuple(原文，译文，是否替换，注释)]
    """
    original_data = extract_character_name_from_original_rpy_files(game_tl_path)
    translated_data = read_character_name_from_translate_rpy_file(game_tl_path)
    all_names = set(original_data) | set(translated_data)
    result = []
    for name in all_names:
        data = translated_data.get(name, original_data.get(name))
        comment = data.get('comment') or original_data.get(name, {}).get('comment')
        result.append((
            name,
            data['translation'],
            comment.endswith('TRUE') if comment else False,
            comment
        ))
    return result


def generate_character_name_rpy(tl_name: str, game_tl_path: str, data: list[tuple[int, str, str, bool, str]]) -> None:
    """
    在指定目录下根据数据生成CharacterName.rpy文件
    :param tl_name: 翻译名称
    :param game_tl_path: 翻译路径
    :param data: 列表（元组（行索引，原文，译文，是否替换，注释））
    :return: None
    """
    rpy_path = Path(game_tl_path) / "CharacterName.rpy"
    rpy = RpyTranslationFile()
    translation_block = TranslationBlock(language=tl_name, block_type='strings', items=[], comments=[])
    for row_idx, old_text, new_text, replace, comment in data:
        if replace and not comment.endswith('TRUE'):
            if comment:
                comment = comment + ' TRUE'
            else:
                comment = '# TRUE'
        translation_item = TranslationItem(
            type=TranslationType.STRINGS,
            old_text=old_text,
            new_text=new_text,
            metadata={'comments': [comment]}
        )
        translation_block.items.append(translation_item)
    rpy.blocks.append(translation_block)
    rpy_path.write_text(rpy.serialize(), encoding='utf-8')


def translate_rpy_file(rpy_path, translate_dict: dict[str, str]):
    """
    读取指定rpy文件，翻译成对应字典的值
    :param rpy_path: rpy文件路径
    :param translate_dict: 翻译字典{原文：译文}
    :return: None
    """
    rpy_path_obj = Path(rpy_path)
    rpy = RpyTranslationFile.deserialize(rpy_path_obj.read_text(encoding='utf-8-sig'))
    for block in rpy.blocks:
        for item in block.items:
            if translate_dict.get(item.old_text):
                item.new_text = translate_dict.get(item.old_text)
    rpy_path_obj.write_text(rpy.serialize(), encoding='utf-8')


def read_translate_dict(game_tl_path):
    """
    读取指定目录下已翻译的内容，去除翻译错误文件内的值
    :param game_tl_path: 指定目录
    :return: 翻译字典 键：原文 值：译文；标识符字典 键：block_type 值：译文
    """
    translate_dict = ordinary_dict()
    identifier_dict = {}
    json_paths = get_file_list(game_tl_path, True, suffix='.json', exc_list=['API.json'])
    game_tl_path_obj = Path(game_tl_path)
    for json_path in json_paths:
        count = len(translate_dict.keys())
        json_path_obj = Path(json_path)
        rpy = RpyTranslationFile.from_json(json_path_obj.read_text(encoding='utf-8'))
        for block in rpy.blocks:
            for item in block.items:
                if not item.is_translated or item.is_err_translated:
                    continue
                if block.block_type != 'strings':
                    identifier_dict[block.block_type] = item.new_text
                translate_dict[item.old_text] = item.new_text
        new_count = len(translate_dict.keys())
        if new_count != count:
            short_json_path = json_path_obj.relative_to(game_tl_path_obj)
            log_print(f"文件{str(short_json_path)}中读取到{new_count - count}条翻译")
    return translate_dict, identifier_dict


def ordinary_dict():
    translate_dict = {
        ' ': ' ',
        '.': '.',
        '..': '..',
        '...': '……',
        '....': '……',
        '.....': '.....',
        '......': '......',
        '.......': '.......',
        '........': '........',
    }
    return translate_dict


def remove_file_from_path(tl_path: str, suffix='.json') -> None:
    """
    移除目录下指定后缀的文件
    :param tl_path: 目录
    :param suffix: 后缀
    :return: None
    """
    file_list = Path(tl_path).rglob(f'*{suffix}')
    for file in file_list:
        file.unlink()


def copy_file_to_path(file_path: Path | str, destination: Path | str, preserve_metadata: bool = True) -> bool:
    """
    使用Path将文件复制到指定路径（简洁版）
    """
    try:
        source = Path(file_path)
        dest = Path(destination)
        if not dest.exists():
            dest.mkdir()
        # 基本验证
        if not source.is_file():
            log_print(f"错误：源文件无效 - {source}")
            return False
        # 确定目标路径
        target = dest / source.name if dest.is_dir() else dest
        # 避免自我复制
        if source.resolve() == target.resolve():
            log_print("警告：源文件与目标文件相同")
            return True
        # 创建目标目录（如果需要）
        target.parent.mkdir(parents=True, exist_ok=True)
        # 执行复制
        shutil.copy2(source, target) if preserve_metadata else shutil.copy(source, target)
        # 验证结果
        if target.exists():
            log_print(f"成功：文件已复制到 {target}")
            return True
        log_print(f"错误：复制后目标文件不存在")
        return False

    except Exception as e:
        log_print(f"复制失败：{str(e)}")
        return False


def generate_prev_translate_json(prev_tl_path: str, tl_path: str) -> None:
    """
    在tl_path目录下生成prev_tl_path目录下所有已翻译句子的csv文件
    :param prev_tl_path: 已翻译目录
    :param tl_path: 翻译目录
    :return: None
    """
    rpy_list = get_file_list(prev_tl_path, True, suffix='.rpy', exc_list=['gui.rpy'])
    out_file_path = Path(tl_path) / "PREV.json"
    blocks: List[TranslationBlock] = []
    for rpy_path in rpy_list:
        rpy_path_obj = Path(rpy_path)
        rpy_file = RpyTranslationFile.deserialize(rpy_path_obj.read_text(encoding='utf-8-sig'))
        blocks.extend(rpy_file.blocks)
    data = {"blocks": [block.to_dict() for block in blocks]}
    with out_file_path.open('w', encoding='utf-8') as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=2))


def extract_json_from_list(tl_path: str, rpy_list: list[str]) -> None:
    """
    通过翻译路径和rpy文件路径列表提取JSON文件
    :param tl_path: 翻译目录路径
    :param rpy_list: rpy文件路径列表
    :return: None
    """
    for rpy in rpy_list:
        rpy_file_to_json_file(str(Path(tl_path) / rpy))


def rpy_file_to_json_file(rpy_path: str) -> None:
    """根据传入的rpy文件路径提取到JSON文件"""
    rpy_path_obj = Path(rpy_path)
    out_json_path = rpy_path_obj.with_suffix(".json")
    short_json_parts = ("tl",) + rpy_path_obj.parts[rpy_path_obj.parts.index("tl") + 1:]
    short_json_path = str(Path(*short_json_parts).with_suffix('.json'))
    if out_json_path.exists():
        log_print(f'文件{short_json_path}已存在，跳过提取！')
        return
    rpy = RpyTranslationFile.deserialize(rpy_path_obj.read_text(encoding='utf-8-sig'))
    out_json_path.write_text(rpy.to_json(), encoding='utf-8')
    total, unique, translated, err_translated = rpy.get_translation_stats()
    log_print(f'提取到文件{short_json_path}，总翻译项{total}条，去重翻译项{unique}条，已翻译项{translated}条，'
              f'错误翻译{err_translated}条')


def fill_missing_trans(tl_path: str, rpy_list: list[str]) -> None:
    """补全缺失的翻译"""
    json_path = [(Path(tl_path) / rpy_path).with_suffix(".json") for rpy_path in rpy_list if
                 (Path(tl_path) / rpy_path).with_suffix(".json").exists()]
    print(json_path)
    trans_dict = {}
    for json_obj in json_path:
        rpy = RpyTranslationFile.from_json(json_obj.read_text(encoding='utf-8'))
        for block in rpy.blocks:
            for item in block.items:
                if item.is_translated and not item.is_err_translated:
                    trans_dict[item.old_text] = item.new_text

    for json_obj in json_path:
        rpy = RpyTranslationFile.from_json(json_obj.read_text(encoding='utf-8'))
        for block in rpy.blocks:
            for item in block.items:
                if not item.is_translated and item.old_text in trans_dict:
                    item.new_text = trans_dict[item.old_text]
                    item.is_translated = True
                    item.is_err_translated = False
        json_obj.write_text(rpy.to_json(), encoding='utf-8')


def get_json_stats(json_path: str) -> tuple[int, int, int, int]:
    """读取JSON文件，返回翻译的统计数据，总行数，去重行数，已翻译行数"""
    return RpyTranslationFile.from_json(Path(json_path).read_text(encoding='utf-8')).get_translation_stats()


def get_json_model_data(json_path: str) -> list[tuple[str, str, str, str, bool, bool]]:
    """
    读取json文件，返回模型所需的列表
    :param json_path: json路径
    :return: 列表[元组(原文，译文，块类型，来源，是否错误翻译，是否翻译)]
    """
    result_list = []
    json_path_obj = Path(json_path)
    short_json_path = str(Path(*(json_path_obj.parts[json_path_obj.parts.index('tl') + 2:])))
    rpy = RpyTranslationFile.from_json(json_path_obj.read_text(encoding='utf-8'))
    for block in rpy.blocks:
        for item in block.items:
            result_list.append((
                item.old_text,
                item.new_text,
                block.block_type,
                short_json_path,
                item.is_err_translated,
                item.is_translated))
    return result_list


def get_multi_json_model_data(tl_path: str, rpy_list: list[str]) -> list[tuple[str, str, str, str, bool, bool]]:
    """
    读取多个json文件，返回模型所需的列表
    :param tl_path: 翻译目录路径
    :param rpy_list: rpy文件列表
    :return: 列表[元组(原文，译文，块类型，来源，是否错误翻译，是否翻译)]
    """
    result_list = []
    for rpy_name in rpy_list:
        json_path = (Path(tl_path) / rpy_name).with_suffix('.json')
        if json_path.exists():
            result_list.extend(get_json_model_data(str(json_path)))
        else:
            log_print(f"文件{rpy_name}对应JSON文件不存在！")
    return result_list


def save_to_json_file(tl_path: str, data: dict) -> None:
    """根据传入的字典更新对应的JSON文件"""
    for file_name in data.keys():
        if data.get(file_name).get('strings'):
            string_list = data.get(file_name).get('strings')
        else:
            string_list = []
        json_path = Path(tl_path) / file_name
        rpy = RpyTranslationFile.from_json(json_path.read_text(encoding='utf-8'))
        for block in rpy.blocks:
            for item in block.items:
                if block.block_type != 'strings' and data.get(file_name).get(block.block_type):
                    item.new_text = data.get(file_name).get(block.block_type)[0]['new_text']
                    item.is_translated = True
                    item.is_err_translated = data.get(file_name).get(block.block_type)[0]['is_err_translated']
                if block.block_type == 'strings':
                    for string_item in string_list:
                        if item.old_text == string_item.get('old_text'):
                            item.new_text = string_item.get('new_text')
                            item.is_translated = True
                            item.is_err_translated = string_item.get('is_err_translated')
        json_path.write_text(rpy.to_json(), encoding='utf-8')
        log_print(f"文件{file_name}已修改保存！")


def json_file_to_rpy(json_list: list[Path]) -> None:
    """根据JSON文件列表序列化生成rpy文件"""
    for json_path in json_list:
        if not json_path.exists():
            log_print(f"序列化时文件{json_path}不存在，跳过")
            continue
        rpy = RpyTranslationFile.from_json(json_path.read_text(encoding='utf-8'))
        rpy_path = json_path.with_suffix('.rpy')
        rpy_path.write_text(rpy.serialize(), encoding='utf-8')
        log_print(f"序列化文件{json_path}已保存")


def remove_dup_item_in_rpy(tl_path: str) -> tuple[int, int]:
    """
    根据rpy列表去除文件中重复的翻译项
    :param tl_path: 翻译目录路径
    :return: tuple[发生冲突的文件数，总冲突翻译项数]
    """
    file_count, total_count = 0, 0
    tl_path_obj = Path(tl_path)
    all_unique_items = set()
    # file_name_list = ['CharacterName', 'common', 'screens']
    file_name_list = ['CharacterName']
    for file_name in file_name_list:
        file_path = tl_path_obj / f'{file_name}.rpy'
        if file_path.exists():
            count = len(all_unique_items)
            rpy = RpyTranslationFile.deserialize(file_path.read_text(encoding='utf-8-sig'))
            for block in rpy.blocks:
                if block.block_type == 'strings':
                    for item in block.items:
                        all_unique_items.add(item.old_text)
            log_print(f"从{file_name}.rpy文件中读取到{len(all_unique_items) - count}条优先保留的翻译项")
        else:
            log_print(f"翻译目录下不存在{file_name}.rpy，将仅处理其他文件间的重复项")

    for rpy_path_obj in tl_path_obj.rglob('*.rpy'):
        if rpy_path_obj.stem in file_name_list:
            continue
        if rpy_path_obj.stem == 'style':
            continue
        rpy = RpyTranslationFile.deserialize(rpy_path_obj.read_text(encoding='utf-8-sig'))
        has_duplicates = False
        new_blocks = []
        for block in rpy.blocks:
            if block.block_type == 'strings':
                temp_block_seen = set()
                filter_items = []
                # 过滤全局重复和当前block内重复
                for item in block.items:
                    # 既不在全局all_unique_items，也不在当前block的临时集合中
                    if item.old_text not in all_unique_items and item.old_text not in temp_block_seen:
                        filter_items.append(item)
                        temp_block_seen.add(item.old_text)  # 记录到临时集合，避免当前block内重复
                removed_count = len(block.items) - len(filter_items)
                if removed_count > 0:
                    file_count += 1
                    total_count += removed_count
                    log_print(f"文件{rpy_path_obj}移除了{removed_count}个冲突翻译项")
                    block.items = filter_items
                    has_duplicates = True

                if filter_items:
                    block.items = filter_items
                    new_blocks.append(block)
                    for item in filter_items:
                        all_unique_items.add(item.old_text)
                else:
                    log_print(f"文件{rpy_path_obj}中的block {block.block_type} 已空，将被删除")
            else:
                new_blocks.append(block)

        rpy.blocks = new_blocks

        if rpy.blocks:
            serialized_content = rpy.serialize()
            if serialized_content.strip():  # 确保内容非空
                if has_duplicates:
                    rpy_path_obj.write_text(serialized_content, encoding='utf-8')
                    log_print(f"文件{rpy_path_obj}已更新")
            else:
                rpy_path_obj.unlink()
                log_print(f"文件{rpy_path_obj}内容为空，已删除")
        else:
            rpy_path_obj.unlink()
            log_print(f"文件{rpy_path_obj}已无blocks，已删除")

    return file_count, total_count


def get_extract_by_regex_data(pattern: re.Pattern, file_list: list[Path]) -> list[list[str]]:
    """读取文件列表，返回匹配的字符串"""
    data = []
    added_strings = set()
    for file_path in file_list:
        relative_parts = file_path.parts[file_path.parts.index('game'):]
        short_file_path = '/'.join(relative_parts)
        data_count = len(data)
        with file_path.open('r', encoding='utf-8-sig') as f:
            for line_number, line in enumerate(f, start=1):
                match = pattern.search(line)
                if match and (group1 := match.group(1)) not in added_strings and str_util.is_valid_dialogue(group1):
                    data.append([group1, f'# {short_file_path}:{line_number}'])
                    added_strings.add(group1)
        if len(data) != data_count:
            log_print(f"从文件{short_file_path}中提取到{len(data) - data_count}条匹配项")
    return data


def save_to_custom_rpy(tl_name: str, tl_path: str, file_name: str, data: list[list[str]]) -> None:
    """
    根据数据生成或更新指定的RPY文件
    :param tl_name: 翻译名称
    :param tl_path: 翻译目录路径
    :param file_name: 保存的文件名
    :param data: 数据
    :return:
    """
    tl_path_obj = Path(tl_path)
    rpy_file_list = tl_path_obj.rglob('*.rpy')
    exist_strings = set()
    for rpy_path in rpy_file_list:
        if rpy_path.name == 'style.rpy':
            continue
        rpy = RpyTranslationFile.deserialize(rpy_path.read_text(encoding='utf-8-sig'))
        for block in rpy.blocks:
            if block.block_type != 'strings':
                continue
            for item in block.items:
                exist_strings.add(item.old_text)
    file_path = tl_path_obj / file_name
    if file_path.exists():
        rpy = RpyTranslationFile.deserialize(file_path.read_text(encoding='utf-8-sig'))
        for block in rpy.blocks:
            if block.block_type != 'strings':
                continue
            items = block.items
            for item in data:
                if item[0] in exist_strings:
                    continue
                items.append(TranslationItem(
                    type=TranslationType.STRINGS,
                    old_text=item[0],
                    new_text=item[0],
                    metadata={"comments": [item[1]]}
                ))
            break
        file_path.write_text(rpy.serialize(), encoding='utf-8')
    else:
        rpy = RpyTranslationFile.convert_strings_list_to_rpy_file(data, tl_name, "strings")
        file_path.write_text(rpy.serialize(), encoding='utf-8')


def save_to_each_rpy(tl_name: str, tl_path: str, data: list[list[str]]) -> None:
    """
    根据数据保存进各自的rpy文件
    :param tl_name: 翻译名称
    :param tl_path: 翻译目录路径
    :param data: 数据 [["Music", "# game/screens.rpy:658"], [...]]
    :return:
    """
    file_data: dict[str, list[list[str]]] = _split_file_data(data)

    tl_dir = Path(tl_path)
    tl_dir.mkdir(parents=True, exist_ok=True)

    for original_path, items in file_data.items():
        target_file = _get_target_file_path(tl_dir, original_path)

        try:
            if target_file.exists():
                _update_existing_file(target_file, tl_name, items)
            else:
                _create_new_file(target_file, tl_name, items)

        except Exception as e:
            log_print(f"处理文件 {target_file} 时出错: {str(e)}")
            continue


def _split_file_data(data: list[list[str]]) -> dict[str, list[list[str]]]:
    """将数据按照文件分组"""
    path_pattern = re.compile(r'#\s*([^:]+):\d+$')
    file_data = {}
    extracted_paths = set()
    for item_idx, item in enumerate(data):
        text, location = item[0], item[1]

        match = path_pattern.search(location)
        if not match:
            print(f"无法提取路径，跳过数据项（索引：{item_idx}）：location={location}")
            continue

        file_path = match.group(1).strip()
        extracted_paths.add(file_path)
        # 确保路径作为key存在于字典中
        if file_path not in file_data:
            file_data[file_path] = []
        # 只添加当前文件路径对应的项目
        file_data[file_path].append(item)
    log_print(f"分组 {len(file_data)} 个文件，提取的路径包括：{sorted(extracted_paths)}")

    return file_data


def _get_target_file_path(tl_dir: Path, original_path: str) -> Path:
    """计算目标文件的路径"""
    if original_path.startswith("game/"):
        relative_path = original_path[len("game/"):]
    else:
        relative_path = original_path
    return tl_dir / relative_path


def _update_existing_file(target_file: Path, tl_name: str, items: list[list[str]]) -> None:
    """更新已存在的RPY文件"""
    # 读取并解析现有文件
    try:
        rpy_file = RpyTranslationFile.deserialize(target_file.read_text(encoding='utf-8-sig'))
    except Exception as e:
        log_print(f"读取或解析文件失败: {str(e)}")
        return

    # 查找或创建目标翻译块
    target_block, existing_old_texts = _find_or_create_translation_block(rpy_file, tl_name)

    # 添加新的翻译项（不重复的）
    new_items_count = 0
    for item in items:
        old_text, comment = item[0], item[1]

        if old_text not in existing_old_texts:
            target_block.items.append(TranslationItem(
                type=TranslationType.STRINGS,
                old_text=old_text,
                new_text=old_text,
                metadata={"comments": [comment]},
                is_translated=False,
                is_err_translated=False
            ))
            new_items_count += 1
            # existing_old_texts.add(old_text)  # 防止重复添加

    if new_items_count > 0:
        # 保存更新后的内容
        target_file.write_text(rpy_file.serialize(), encoding='utf-8')
        log_print(f"已更新文件 {target_file}，添加了 {new_items_count} 个新翻译项")
    else:
        log_print(f"文件 {target_file} 没有需要添加的新翻译项")


def _create_new_file(target_file: Path, tl_name: str, items: list[list[str]]) -> None:
    """创建新的RPY文件"""
    # 确保目标目录存在
    target_file.parent.mkdir(parents=True, exist_ok=True)

    # 创建并保存新文件
    rpy = RpyTranslationFile.convert_strings_list_to_rpy_file(items, tl_name, "strings")
    target_file.write_text(rpy.serialize(), encoding='utf-8')
    log_print(f"已创建新文件 {target_file}，包含 {len(items)} 个翻译项")


def _find_or_create_translation_block(rpy_file, tl_name: str) -> tuple[TranslationBlock, set[str]]:
    """查找现有翻译块或创建新的，并返回现有文本集合"""
    target_block: Optional[TranslationBlock] = None
    existing_old_texts: set[str] = set()

    for block in rpy_file.blocks:
        # 收集所有已存在的旧文本，用于去重
        for item in block.items:
            existing_old_texts.add(item.old_text)

        # 查找目标翻译块
        if block.block_type == 'strings':
            target_block = block

    # 如果没有找到对应块，创建新块
    if not target_block:
        target_block = TranslationBlock(
            language=tl_name,
            block_type='strings',
            items=[],
            comments=[]
        )
        rpy_file.blocks.append(target_block)
        log_print(f"为语言 {tl_name} 创建了新的翻译块")

    return target_block, existing_old_texts


def extract_strings_from_dir(game_main_path: str, type_str: str, prefix_str: str, suffix_str: str,
                             include_single: bool) -> list[list[str]]:
    """
    从游戏目录中提取所有rpy文件的字符串，按照排除规则去除
    :param include_single: 是否提取单引号包裹
    :param game_main_path: 游戏exe目录，加上game目录后
    :param type_str: 类型，例如"style, style_prefix"
    :param prefix_str: 前缀，例如"#, *, +"
    :param suffix_str: 后缀，例如".mp3, .png, .jpg, .jpeg"
    :return: 模型数据 [["Music", "# game/screens.rpy:658"], [...]] 提取到的字符串，相对于game目录的文件路径加上行数
    """
    string_pattern_str = r'([\'"])(?:\\\1|.)*?\1' if include_single else r'"(?:\\"|.)*?"'
    string_pattern: re.Pattern[str] = re.compile(string_pattern_str)
    only_symbols_numbers_pattern: re.Pattern[str] = re.compile(r'^[\d\W\s]*$')

    # 解析过滤参数
    excluded_types = [t.strip() for t in type_str.split(',')] if type_str else []
    excluded_prefixes = [p.strip() for p in prefix_str.split(',')] if prefix_str else []
    excluded_suffixes = [s.strip().lower() for s in suffix_str.split(',')] if suffix_str else []

    type_pattern: re.Pattern[str] | None = None
    if excluded_types:
        escaped_types = [re.escape(t) for t in excluded_types]
        type_pattern_str = r'(?:%s)\s*(?:\()?\s*"([^"]*)"' % '|'.join(escaped_types)
        type_pattern = re.compile(type_pattern_str)

    added_strings = set()
    result = []

    game_dir = Path(game_main_path) / "game"
    for rpy_file in game_dir.rglob("*.rpy"):
        if "tl" in rpy_file.parts:
            continue

        if rpy_file.name == "gui.rpy":
            continue

        try:
            relative_path = rpy_file.relative_to(game_main_path).as_posix()
            extract_strings_from_file(rpy_file, relative_path, string_pattern, type_pattern,
                                      only_symbols_numbers_pattern, excluded_prefixes, excluded_suffixes, added_strings,
                                      result)
        except Exception as e:
            log_print(f"处理文件{str(rpy_file)}时出错：{str(e)}")

    return result


def extract_strings_from_file(rpy_file: Path, relative_path: str, string_pattern: re.Pattern[str],
                              type_pattern: re.Pattern[str] | None, only_symbols_numbers_pattern: re.Pattern[str],
                              excluded_prefixes: list[str], excluded_suffixes: list[str], added_strings: set[str],
                              result: list[list[str]]):
    """从单个文件中提取过滤字符串"""
    with open(rpy_file, 'r', encoding='utf-8', errors='ignore') as f:
        for line_num, line in enumerate(f, start=1):
            # 跳过注释行
            if line.startswith('#'):
                continue

            # 使用finditer获取匹配对象，再通过group(0)获取整个带引号的字符串
            all_matches = [m.group(0) for m in string_pattern.finditer(line)]

            if not all_matches:
                continue

            # 提取原始字符串（去除引号）
            raw_strings: List[str] = [match[1:-1] for match in all_matches]

            # 找出需要排除的类型相关字符串
            type_exclude_strings: set[str] = set()
            if type_pattern:
                type_matches = type_pattern.findall(line)
                type_exclude_strings.update(type_matches)

            # 处理每个提取到的字符串
            for s in raw_strings:
                # 应用过滤规则
                if _should_exclude_string(
                        s,
                        added_strings,
                        type_exclude_strings,
                        excluded_prefixes,
                        excluded_suffixes,
                        only_symbols_numbers_pattern
                ):
                    continue

                # 添加到结果
                added_strings.add(s)
                location: str = f"# {relative_path}:{line_num}"
                result.append([s, location])


def _should_exclude_string(s: str, added_strings: set[str], type_exclude_strings: set[str],
                           excluded_prefixes: list[str], excluded_suffixes: list[str],
                           only_symbols_numbers_pattern: re.Pattern[str]) -> bool:
    """检查字符串是否应该被排除"""
    # 已添加过的字符串
    if s in added_strings:
        return True

    # 排除指定类型后面的字符串
    if s in type_exclude_strings:
        return True

    # 排除指定前缀的字符串
    if any(s.startswith(p) for p in excluded_prefixes):
        return True

    # 排除指定后缀的字符串（不区分大小写）
    if any(s.lower().endswith(suf) for suf in excluded_suffixes):
        return True

    # 清理字符串（移除[]和{}及其内容）
    cleaned: str = re.sub(r'\[.*?]|\{.*?}', '', s)

    # 排除空内容或只含符号数字的字符串
    if not cleaned.strip():
        return True

    if only_symbols_numbers_pattern.match(cleaned):
        return True

    return False


def extract_font_strings_from_dir(game_main_path: str) -> set[str]:
    """
    从目录中遍历所有RPY文件提取font "XXXX.ttf|otf"的字符串
    :param game_main_path: 游戏exe目录
    :return:
    """
    fonts: set[str] = set()
    # font_pattern = re.compile(r'font\s+["\']([^"\']+\.(?:ttf|otf))["\']', re.IGNORECASE)
    font_pattern = re.compile(r'["\']([^"\']+\.(?:ttf|otf))["\']', re.IGNORECASE)
    game_dir = Path(game_main_path) / "game"
    for rpy_file in game_dir.rglob("*.rpy"):
        if "tl" in rpy_file.parts:
            continue
        try:
            content = rpy_file.read_text(encoding='utf-8', errors='ignore')
            # 查找所有匹配的字体字符串
            matches = font_pattern.findall(content)
            for font_path in matches:
                fonts.add(font_path)

        except Exception as e:
            log_print(f"处理文件 {rpy_file} 时出错: {str(e)}")
            continue

    return fonts


def re_eval_json_files():
    path = r"xxxx\game\tl\chinese"
    path_obj = Path(path)
    for json_obj in path_obj.rglob("*.json"):
        rpy = RpyTranslationFile.from_json(json_obj.read_text(encoding='utf-8'))
        for block in rpy.blocks:
            for item in block.items:
                is_correct, message, cleaned_translate = str_util.eval_str(item.old_text, item.new_text, set())
                if not is_correct:
                    item.is_err_translated = True
        json_obj.write_text(rpy.to_json(), encoding='utf-8')

def get_trans_dict_from_path(game_tl_path: str) -> tuple[dict[str, str], dict[str, str]]:
    """
    从指定目录下读取翻译字典
    :param game_tl_path: 指定目录
    :return: 标识符字典，翻译字典
    """
    identifier_dict, trans_dict = {}, {}
    tl_path = Path(game_tl_path)
    for rpy_path in tl_path.rglob("*.rpy"):
        rpy = RpyTranslationFile.deserialize(rpy_path.read_text(encoding='utf-8-sig'))
        for block in rpy.blocks:
            for item in block.items:
                trans_dict[item.old_text] = item.new_text
                if block.block_type != "strings":
                    identifier_dict[block.block_type] = item.new_text
                    break


    return identifier_dict, trans_dict


if __name__ == "__main__":
    pass