# src/utils/embedding_manager.py
from datetime import time

import dashscope
import os
from typing import Optional
import requests

class EmbeddingManager:
    """向量嵌入管理器"""

    def __init__(self, api_key: str):
        """
        初始化嵌入管理器

        Args:
            api_key: DashScope API密钥
        """
        os.environ["DASHSCOPE_API_KEY"] = api_key
        dashscope.api_key = api_key

    def generate_embedding(self, text: str) -> Optional[list]:
        """
        生成文本的嵌入向量

        Args:
            text: 输入文本

        Returns:
            向量列表，失败返回None
        """
        if not text or not text.strip():
            print("警告: 文本为空，无法生成embedding")
            return None

        try:
            resp = dashscope.TextEmbedding.call(
                model=dashscope.TextEmbedding.Models.text_embedding_v3,
                input=text,
                dimension=1024,
                output_type="dense"
            )

            if resp.status_code == 200:
                return resp.output["embeddings"][0]["embedding"]
            else:
                print(f"Embedding生成失败: {resp.message}")
                return None

        except Exception as e:
            print(f"生成嵌入时出错: {e}")
            return None

    def generate_batch_embedding(self, texts: list) -> Optional[list]:
        """
        批量生成文本的嵌入向量

        Args:
            texts: 输入文本列表

        Returns:
            向量列表，失败返回None
        """
        if not texts:
            return None

        # 过滤空文本
        valid_texts = [text for text in texts if text and text.strip()]
        if not valid_texts:
            print("警告: 所有文本都为空，无法生成embedding")
            return None

        try:
            resp = dashscope.TextEmbedding.call(
                model=dashscope.TextEmbedding.Models.text_embedding_v3,
                input=valid_texts,
                dimension=1024,
                output_type="dense"
            )

            if resp.status_code == 200:
                # 返回所有embedding
                return [item["embedding"] for item in resp.output["embeddings"]]
            else:
                print(f"批量Embedding生成失败: {resp.message}")
                return None

        except Exception as e:
            print(f"批量生成嵌入时出错: {e}")
            return None

    import requests
    import time

    def generate_batch_embedding_with_retry(self, texts: list, max_retries: int = 3) -> Optional[list]:
        """
        批量生成embedding，带重试和超时机制
        """
        if not texts:
            return None

        valid_texts = [text for text in texts if text and text.strip()]
        if not valid_texts:
            print("警告: 所有文本都为空，无法生成embedding")
            return None

        for retry in range(max_retries):
            try:
                # 设置超时（连接超时5秒，读取超时30秒）
                resp = dashscope.TextEmbedding.call(
                    model=dashscope.TextEmbedding.Models.text_embedding_v3,
                    input=valid_texts,
                    dimension=1024,
                    output_type="dense",
                    # 添加超时参数
                    timeout=(5, 30)
                )

                if resp.status_code == 200:
                    return [item["embedding"] for item in resp.output["embeddings"]]
                else:
                    print(f"批量Embedding生成失败 (尝试 {retry + 1}/{max_retries}): {resp.message}")

            except requests.exceptions.Timeout:
                print(f"API请求超时 (尝试 {retry + 1}/{max_retries})")
            except Exception as e:
                print(f"批量生成嵌入时出错 (尝试 {retry + 1}/{max_retries}): {e}")

            if retry < max_retries - 1:
                wait_time = 2 ** retry
                print(f"        等待{wait_time}秒后重试...")
                time.sleep(wait_time)

        print(f"        ✗ 当前批次embedding生成失败，已重试{max_retries}次")
        return None

    def is_chinese(self, text: str) -> bool:
        """
        判断文本是否主要为中文

        Args:
            text: 待判断文本

        Returns:
            True if 主要为中文, False if 主要为英文/其他
        """
        if not text:
            return False

        chinese_chars = 0
        total_chars = 0

        for char in text:
            if '\u4e00' <= char <= '\u9fff':  # 中文字符范围
                chinese_chars += 1
            if char.strip():  # 非空白字符
                total_chars += 1

        if total_chars == 0:
            return False

        # 如果中文字符占比超过30%，认为是中文
        return (chinese_chars / total_chars) > 0.3

    def translate_text(self, text: str, target_lang: str = 'en') -> Optional[str]:
        """
        翻译文本（使用DashScope的通义千问LLM）

        Args:
            text: 待翻译文本
            target_lang: 目标语言 ('en' 或 'zh')

        Returns:
            翻译后的文本，失败返回None
        """
        if not text or not text.strip():
            print("警告: 文本为空，无法翻译")
            return None

        try:
            # 构建翻译提示词
            if target_lang == 'en':
                prompt = f"请将以下中文翻译成英文，只返回翻译结果，不要有任何额外说明：\n{text}"
            else:
                prompt = f"请将以下英文翻译成中文，只返回翻译结果，不要有任何额外说明：\n{text}"

            # 调用DashScope Generation API（通义千问）
            from dashscope import Generation

            resp = Generation.call(
                model='qwen-turbo',  # 使用快速模型
                prompt=prompt,
                max_tokens=100,
                temperature=0.1  # 低温度保证翻译稳定性
            )

            if resp.status_code == 200:
                translated = resp.output.text.strip()
                # 清理可能的引号或多余内容
                translated = translated.strip('"\'""''「」『』')
                return translated
            else:
                print(f"翻译失败: {resp.message}")
                return None

        except Exception as e:
            print(f"翻译时出错: {e}")
            return None
