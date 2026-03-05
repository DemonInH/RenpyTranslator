# RenpyTranslator

一个翻译Renpy引擎游戏的小项目

# 一、核心特性

- 解包与提取：对游戏进行解包和提取翻译，可自定义正则或提取全部字符串


- 术语处理：提取人名，保存读取翻译到预设


- 通用文件处理：通用翻译可以保存读取预设，支持导出到网页翻译


- 翻译：自动去除重复项，支持翻译内容查找替换，API翻译价格预估，对照翻译


- 字体：支持字体预设和源文件字体替换



# 二、翻译方式

主要翻译功能有三种方式

## 2.1 各种大模型API（推荐）

- 在设置页面填入对应的URL、Key、模型名称，即可在翻译界面选择API翻译

## 2.2 本地Ollama模型 (次选)

- 需要安装Ollama和相关的模型，目前只测试过gemma3:12b和gemma2:9b，如需切换模型自行修改main.py中93行llm_models列表

## 2.2 手动导出到网页大模型对话 (次次选)

- 网页大模型有各种河蟹，只推荐非敏感内容或对翻译结果纠错使用


# 三、安装步骤

1. 克隆项目到本地（或下载压缩包解压）


2. 安装依赖（根据项目依赖管理工具调整）：`pip install -r requirements.txt`


3. 启动项目：`python main.py`



# 四、使用说明

1. 首先填写游戏路径，手动选择exe或者快捷键Ctrl+Shift+C复制文件路径再粘贴


2. 解包游戏再提取翻译，官方提取失败可尝试全范围提取或自行使用Renpy官方sdk提取，一键提取是根据保存的正则自动提取
<img width="2559" height="1361" alt="解包提取" src="https://github.com/user-attachments/assets/fecdd6f5-0a82-467d-83fa-440884a03fd7" />


3. 术语处理，自动提取角色名称，并可以从预设中读取和保存
<img width="2559" height="1362" alt="术语" src="https://github.com/user-attachments/assets/d8221675-7641-49c7-80dd-c4eb9822e03d" />


4. 通用翻译处理，同理可以从预设中读取和保存
<img width="2559" height="1357" alt="通用翻译处理" src="https://github.com/user-attachments/assets/e2ba0e83-7645-48e0-895c-c6b16b24a4d7" />


5. 翻译功能，先去除冲突项，再提取句子，根据选择使用本地模型翻译或API翻译，或者读取选中文件手动导出导入翻译。最后再序列化翻译文件
<img width="2559" height="1362" alt="翻译" src="https://github.com/user-attachments/assets/534c65d8-a9ed-47d0-9d1b-530928172c13" />


6. 字体部分，选择对应的字体，可保存读取预设，再点击设置字体，如遇到更复杂的字体设置可直接替换源文件字体定义
<img width="2559" height="1363" alt="字体" src="https://github.com/user-attachments/assets/229184ca-5a15-4afe-a7c3-5ce5f14271ce" />


7. 打包，选择相应的文件打包并清理


其他说明：


- 菜单栏有相应的窗口可以打开，查看日志，编辑预设数据，设置翻译界面样式等，设置有快捷键

- 对照翻译需要在已翻译路径填入对应的翻译目录，如D:\XXX\xxx-0.1-pc\game\tl\english，然后使用快捷键。这个功能用在不懂原文语言但有其他语言翻译时

- 部分常用按钮设置有快捷键，自行将鼠标移动到上方查看



# 补充说明

个人开发的小项目，请忽略代码水平和UI设计。
目前已知的问题有：
1. 翻译界面读取的翻译项数超过2万左右时，导入非常卡顿
2. 替换时不能选中正则，否则会崩溃

- 致谢：反编译rpyc，https://github.com/CensoredUsername/unrpyc

